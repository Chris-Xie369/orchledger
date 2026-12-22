"""Run-local routing of Codex roles for orch-loop."""
from __future__ import annotations

import contextlib
import json
import os
import uuid
from pathlib import Path
from typing import List, Optional

from core import codex_rpc, config, ledger, role_edit, usage

_PHASES = {"PLANNING": "planner", "REPLAN_REQUIRED": "planner", "REVIEWING": "planner",
           "EXECUTING": "executor"}


def _check_location(run: ledger.RunLedger) -> None:
    if (Path(run.run_id).name != run.run_id or run.run_id in (".", "..")
            or run.run_dir.resolve() != run.run_dir
            or any((run.run_dir / name).is_symlink() for name in ("state.json", "roles.json", "roles"))):
        raise ledger.LedgerError("Role data must stay inside the workspace run directory.")


def _snapshot(run: ledger.RunLedger) -> dict:
    state = run.load()
    active = ledger._read_json_strict(run.active_path, "active run")
    if (active.get("run_id") != run.run_id or state["run_id"] != run.run_id
            or Path(state["workspace_root"]).resolve() != run.workspace_root):
        raise ledger.LedgerError("Active run or workspace changed.")
    if state["active_mode"] != "orch-loop" or state["phase"] not in _PHASES or state["circuit_breaker"]["tripped"]:
        raise ledger.LedgerError("Role calls require an active planning, execution or review phase of orch-loop.")
    if state["phase"] in ("EXECUTING", "REVIEWING"):
        run._frozen_execution(state)
    return state


def _read(run: ledger.RunLedger, state: dict) -> dict:
    instance = state.get("role_instance")
    if not instance:
        return {"bindings": {}, "turns": []}
    data = ledger._read_json_strict(run.run_dir / "roles.json", "role history")
    if (data.get("instance") != instance or data.get("run_id") != run.run_id
            or data.get("workspace") != str(run.workspace_root)
            or not isinstance(data.get("bindings"), dict) or not isinstance(data.get("turns"), list)
            or any(not isinstance(b, dict) for b in data["bindings"].values())
            or any(not isinstance(row, dict) for row in data["turns"])):
        raise ledger.LedgerError("Role history does not match this run.")
    return data


def report(run: ledger.RunLedger, details: bool) -> dict:
    _check_location(run)
    with ledger._orch_lock(run.orch_dir):
        data = _read(run, run.load())
        rows = data["turns"]
    result = dict(usage.summarize(rows), run_id=run.run_id)
    result["unconfirmed_roles"] = [r for r, b in data["bindings"].items() if b.get("pending")]
    if details:
        result["turns"] = rows
    return result


def _brief(state: dict, role: str, target: Optional[str]) -> str:
    """Reconstruct current context without echoing plan text or verification logs."""
    info = {"run": state["run_id"], "phase": state["phase"], "role": role,
            "plan": state.get("plan_path"), "plan_sha256": state.get("planned_sha256")}
    if state["phase"] in ("EXECUTING", "REVIEWING"):
        info["execution"] = state["execution"]["id"]
        info["latest_evidence"] = (state.get("latest_verification") or {}).get("evidence_id")
    if state["phase"] == "REPLAN_REQUIRED" and state.get("escalation_history"):
        info["trigger"] = state["escalation_history"][-1]["trigger"]
    instruction = "Read-only consultation. No tools or edits. Return advice or proposed code as text."
    if target:
        info["staged_file"] = target
        instruction = ("Use apply_patch to edit only the staged file in the current directory. "
                       "No shell or other tools. Finish with a short text report.")
    return instruction + " Current state supersedes earlier instructions.\n" + json.dumps(info, ensure_ascii=False)


def _context(root: Path, paths: List[str], limit: int = 256 * 1024) -> str:
    parts = []
    remaining = limit
    for name in paths:
        path = (root / name).resolve()
        if (not path.is_relative_to(root) or not path.is_file()
                or any(part.lower() in (".git", ".orch") for part in path.relative_to(root).parts)):
            raise ledger.LedgerError("Context must be a regular workspace file outside .git and .orch.")
        with path.open("rb") as handle:
            content = handle.read(remaining + 1)
        remaining -= len(content)
        if remaining < 0:
            raise ledger.LedgerError("Role context exceeds its size limit.")
        parts.append(path.relative_to(root).as_posix() + "\n" + content.decode("utf-8"))
    return "\n".join(parts)


def _delta(counters: dict, previous: Optional[dict]) -> dict:
    # Total covers all model requests within the turn, including intermediate
    # requests. The host's 'last' alone can undercount a multi-request turn.
    total = counters.get("total") or {}
    if not previous:
        return usage.normalize_usage(total or counters.get("last") or {})
    before = previous.get("total") or {}
    changes = {
        k: v - before[k] for k, v in total.items()
        if type(v) is int and type(before.get(k)) is int
    }
    # After a reset or compaction the delta can be smaller than the last
    # request alone. Never present such data as measured savings.
    last = counters.get("last") or {}
    if any(value < 0 or (type(last.get(k)) is int and value < last[k]) for k, value in changes.items()):
        return usage.normalize_usage({})
    return usage.normalize_usage(changes)


def _compact(run: ledger.RunLedger, state: dict, rows: List[dict], handoff: Optional[str]) -> str:
    """Build a bounded checkpoint from verified state. Never copy old prompts or answers."""
    changed = [r["write_file"] for r in rows if r.get("changed")]
    last = state.get("latest_verification") or {}
    summary = {
        "prior_turns": len(rows), "recent_edits": changed[-5:],
        "locked_tests": len(state["locked_tests"]), "constraints": state["negative_constraints"],
        "historical_evidence_id": last.get("evidence_id"), "historical_passed": last.get("passed"),
        "evidence_current": bool(last and state["phase"] in ("EXECUTING", "REVIEWING")
                                 and last.get("execution_id") == state["execution"]["id"]
                                 and last.get("fingerprint") == run._workspace_fingerprint(state)),
        "recent_phases": [r["phase"] for r in rows[-4:]],
    }
    if state.get("plan_path") and state.get("planned_sha256"):
        plan = run._read_plan(state)
        if plan["sha256"] != state["planned_sha256"]:
            raise ledger.LedgerError("Register the changed plan before compacting.")
        summary["plan_id"] = plan["plan_id"]
        summary["allowed_files"] = plan["scope"]["allowed_files"]
        summary["forbidden_files"] = plan["scope"]["forbidden_files"]
    body = json.dumps(summary, ensure_ascii=False, separators=(",", ":"))
    if len(body.encode("utf-8")) > 8192:
        raise ledger.LedgerError("Ledger summary exceeds 8 KiB. Continue without compaction.")
    if handoff:
        body += "\nApproved handoff:\n" + _context(run.workspace_root, [handoff], 8192)
    return "\nCompacted ledger summary (prior history omitted):\n" + body


def _open(client: codex_rpc.Codex, cwd: Path, key: dict, previous: Optional[dict],
          mode: str, target: Optional[str]) -> dict:
    def open_one(binding: Optional[dict]) -> dict:
        return client.open_thread(cwd, key["model"], key["effort"], binding, target)

    if mode == "compact":
        # Validate the original session, including its latest turn, before replacing it.
        open_one(previous)
    identity = open_one(previous if mode == "resume" else None)
    if previous and any(previous[k] != identity[k] for k in ("provider", "model", "effort")):
        raise ledger.LedgerError("Replacement thread settings changed.")
    return identity


def dispatch(run: ledger.RunLedger, prompt: str, context_files: List[str], fresh: bool, timeout: int,
             compact_after: Optional[int] = None, handoff_file: Optional[str] = None,
             write_file: Optional[str] = None) -> dict:
    _check_location(run)
    if not prompt.strip() or not 1 <= timeout <= 1800:
        raise ledger.LedgerError("Provide a nonempty prompt and timeout between 1 and 1800 seconds.")
    if (compact_after is not None and compact_after < 1) or (handoff_file and not compact_after):
        raise ledger.LedgerError("Use a positive --compact-after threshold for compaction and handoff.")
    if write_file is not None and not write_file.strip():
        raise ledger.LedgerError("Specify the existing workspace file to edit.")
    # Serialize role calls only. Host hooks must be able to take the ledger lock.
    with ledger._orch_lock(run.run_dir / "roles"), contextlib.ExitStack() as stack:
        with ledger._orch_lock(run.orch_dir):
            state = _snapshot(run)
            if write_file and state["phase"] != "EXECUTING":
                raise ledger.LedgerError("Only an executing role can write.")
            data = _read(run, state)
            if not state.get("role_instance"):
                state["role_instance"] = uuid.uuid4().hex
                data.update(instance=state["role_instance"], run_id=run.run_id, workspace=str(run.workspace_root))
                ledger._atomic_write_json(run.run_dir / "roles.json", data)
                run._save(state)
        edit = stack.enter_context(role_edit.stage(run, state, write_file)) if write_file else None
        cwd = edit.root if edit else run.workspace_root
        target = edit.name if edit else None
        role = _PHASES[state["phase"]]
        settings = (state.get("model_config") or config.DEFAULT_ROLE_CONFIG)[role]
        home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").resolve()
        key = {"host": "codex", "home": str(home), "role": role,
               "model": settings["model"], "effort": settings["effort"]}
        if target:
            key["write_file"] = target
        previous = data["bindings"].get(role)
        rows = data["turns"]
        mode = "start"
        if previous:
            if fresh:
                previous, mode = None, "fresh"
            elif previous.get("pending"):
                raise ledger.LedgerError("Prior turn outcome unknown. Inspect the run before using --fresh.")
            elif previous.get("key") != key:
                raise ledger.LedgerError("Role settings changed. Inspect them before requesting --fresh.")
            else:
                last = next((row for row in reversed(rows) if row["role"] == role), None)
                if not last or any(last[k] != previous[k] for k in ("thread_id", "turn_id")):
                    raise ledger.LedgerError("Role binding does not match its last recorded thread.")
                count = sum(row["thread_id"] == previous["thread_id"] for row in rows)
                mode = "compact" if compact_after and count >= compact_after else "resume"
        with codex_rpc.connect(cwd, timeout) as client:
            try:
                identity = _open(client, cwd, key, previous, mode, target)
            except codex_rpc.MissingThread:
                mode = "rebuild"
                identity = _open(client, cwd, key, previous, mode, target)
            tid = identity["thread_id"]
            if mode != "resume" and any(row["thread_id"] == tid for row in rows):
                raise ledger.LedgerError("Codex returned a previously used thread for a new role session.")
            message = _brief(state, role, target)
            if mode == "compact":
                message += _compact(run, state, rows, handoff_file)
            elif mode != "resume" and context_files:
                message += "\nInitial reference files:\n" + _context(run.workspace_root, context_files)
            with ledger._orch_lock(run.orch_dir):
                if state != _snapshot(run):
                    raise ledger.LedgerError("Run changed before sending the request.")
                # A pending binding authorizes only the staged copy for this request.
                data["bindings"][role] = dict(identity, key=key, pending=True)
                ledger._atomic_write_json(run.run_dir / "roles.json", data)
            reply = client.turn(identity, message + "\nCurrent request:\n" + prompt)
        row = dict(identity, role=role, mode=mode, phase=state["phase"], timestamp=ledger.utc_now_iso(),
                   access="write" if edit else "read", patch_events=reply["patch_events"],
                   usage_updates=reply["usage_updates"], turn_id=reply["turn_id"],
                   usage=_delta(reply["counters"], previous if mode == "resume" else None))
        with ledger._orch_lock(run.orch_dir):
            if state != _snapshot(run) or _read(run, state) != data:
                raise ledger.LedgerError("Run changed during consultation. Discarding stale response.")
            if edit:
                row.update(write_file=edit.name, changed=False)
                try:
                    if not row["patch_events"] or not run.audit_locked_tests(state)["ok"]:
                        raise ledger.LedgerError("Unconfirmed file change or failed locked-test audit. No edit applied.")
                    row["changed"] = edit.apply()
                except (ledger.LedgerError, OSError, ValueError):
                    # The model completed and reported usage, even though publication failed.
                    # Keep the pending marker so a retry is always an explicit decision.
                    rows.append(dict(row, rejected=True))
                    ledger._atomic_write_json(run.run_dir / "roles.json", data)
                    raise
            data["bindings"][role] = dict(identity, key=key, turn_id=row["turn_id"],
                                          total=reply["counters"].get("total"))
            rows.append(row)
            ledger._atomic_write_json(run.run_dir / "roles.json", data)
        if row.get("changed"):
            run.record_step("role", "Updated " + str(target))
        return dict(row, answer=reply["answer"], run_id=run.run_id)
