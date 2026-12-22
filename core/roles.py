"""Run-local routing of Codex roles for orch-loop."""
from __future__ import annotations

import contextlib
import json
import os
import uuid
from pathlib import Path
from typing import List, Optional, Union

from core import codex_rpc, config, ledger, role_edit, role_memory, role_policy, usage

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


def _brief(state: dict, role: str, targets: List[str]) -> str:
    """Reconstruct current context without echoing plan text or verification logs."""
    info = {"run": state["run_id"], "phase": state["phase"], "role": role,
            "plan": state.get("plan_path"), "plan_sha256": state.get("planned_sha256")}
    if state["phase"] in ("EXECUTING", "REVIEWING"):
        info["execution"] = state["execution"]["id"]
        info["latest_evidence"] = (state.get("latest_verification") or {}).get("evidence_id")
    if state["phase"] == "REPLAN_REQUIRED" and state.get("escalation_history"):
        info["trigger"] = state["escalation_history"][-1]["trigger"]
    instruction = "Read-only consultation. No tools or edits. Return advice or proposed code as text."
    if targets:
        info["staged_files"] = targets
        instruction = ("Use apply_patch to edit only the listed staged files in the current directory. "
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


def _open(client: codex_rpc.Codex, cwd: Path, key: dict, previous: Optional[dict],
          mode: str, target: Optional[Union[str, List[str]]]) -> dict:
    def open_one(binding: Optional[dict]) -> dict:
        return client.open_thread(cwd, key["model"], key["effort"], binding, target)

    if mode == "compact":
        # Validate the original session, including its latest turn, before replacing it.
        open_one(previous)
    identity = open_one(previous if mode == "resume" else None)
    if previous and any(previous[k] != identity[k] for k in ("provider", "model", "effort")):
        raise ledger.LedgerError("Replacement thread settings changed.")
    return identity


def _binding(previous: Optional[dict], key: dict, rows: List[dict], compact_after: Optional[int],
             smart: bool, budget: Optional[int]) -> tuple:
    if previous and previous.get("pending"):
        raise ledger.LedgerError("Prior turn outcome unknown. Inspect the run before using --fresh.")
    if not previous:
        return "start", {}
    if previous.get("key") != key:
        raise ledger.LedgerError("Role settings changed. Inspect them before requesting --fresh.")
    last = next((r for r in reversed(rows) if r["role"] == key["role"]), None)
    if not last or any(last[k] != previous[k] for k in ("thread_id", "turn_id")):
        raise ledger.LedgerError("Role binding does not match its last recorded thread.")
    history = [r for r in rows if r["thread_id"] == previous["thread_id"]]
    if smart:
        policy = role_policy.decide(history, budget)
        return ("compact" if policy["compact"] else "resume"), policy
    return ("compact" if compact_after and len(history) >= compact_after else "resume"), {}


def dispatch(run: ledger.RunLedger, prompt: str, context_files: List[str], fresh: bool, timeout: int,
             compact_after: Optional[int] = None, handoff_file: Optional[str] = None,
             write_file: Optional[Union[str, List[str]]] = None, smart: bool = False,
             budget: Optional[int] = None, memory_file: Optional[str] = None) -> dict:
    _check_location(run)
    if not prompt.strip() or not 1 <= timeout <= 1800:
        raise ledger.LedgerError("Provide a nonempty prompt and timeout between 1 and 1800 seconds.")
    if ((compact_after is not None and (compact_after < 1 or smart))
            or (handoff_file and not (compact_after or smart))):
        raise ledger.LedgerError("Use --smart-compact or a positive --compact-after threshold for handoff.")
    if budget is not None and (not smart or budget < 1):
        raise ledger.LedgerError("A positive --context-budget requires --smart-compact.")
    files = [write_file] if isinstance(write_file, str) else write_file or []
    if any(not f.strip() for f in files):
        raise ledger.LedgerError("Specify the existing workspace files to edit.")
    # Serialize role calls only. Host hooks must be able to take the ledger lock.
    with ledger._orch_lock(run.run_dir / "roles"), contextlib.ExitStack() as stack:
        with ledger._orch_lock(run.orch_dir):
            state = _snapshot(run)
            if files and state["phase"] != "EXECUTING":
                raise ledger.LedgerError("Only an executing role can write.")
            data = _read(run, state)
            if not state.get("role_instance"):
                state["role_instance"] = uuid.uuid4().hex
                data.update(instance=state["role_instance"], run_id=run.run_id, workspace=str(run.workspace_root))
                ledger._atomic_write_json(run.run_dir / "roles.json", data)
                run._save(state)
        edit = stack.enter_context(role_edit.stage_many(run, state, files)) if files else None
        cwd = edit.root if edit else run.workspace_root
        targets = edit.names if edit else []
        role = _PHASES[state["phase"]]
        settings = (state.get("model_config") or config.DEFAULT_ROLE_CONFIG)[role]
        home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").resolve()
        key = {"host": "codex", "home": str(home), "role": role,
               "model": settings["model"], "effort": settings["effort"]}
        if len(targets) == 1:
            key["write_file"] = targets[0]
        elif targets:
            key["write_files"] = targets
        previous = data["bindings"].get(role)
        rows = data["turns"]
        pinned = (previous or {}).get("memory")
        reference, facts = role_memory.load(run.workspace_root, memory_file,
                                            None if fresh and memory_file else pinned)
        if edit:
            protected = [reference] + [b["memory"] for r, b in data["bindings"].items()
                                       if r != role and b.get("memory")]
            for ref in protected:
                if ref and any((run.workspace_root / ref["path"]).samefile(run.workspace_root / name)
                               for name in targets):
                    raise ledger.LedgerError("A staged edit cannot modify pinned role memory.")
        if previous and fresh:
            previous, mode, policy = None, "fresh", {}
        else:
            mode, policy = _binding(previous, key, rows, compact_after, smart, budget)
        with codex_rpc.connect(cwd, timeout) as client:
            try:
                identity = _open(client, cwd, key, previous, mode, targets or None)
            except codex_rpc.MissingThread:
                mode = "rebuild"
                identity = _open(client, cwd, key, previous, mode, targets or None)
            tid = identity["thread_id"]
            if mode != "resume" and any(row["thread_id"] == tid for row in rows):
                raise ledger.LedgerError("Codex returned a previously used thread for a new role session.")
            message = _brief(state, role, targets)
            if mode == "compact" or (mode == "rebuild" and (smart or facts)):
                message += role_memory.checkpoint(run, state, rows, detailed=bool(smart or facts))
                if handoff_file:
                    message += "\nApproved handoff:\n" + _context(run.workspace_root, [handoff_file], 8192)
            if mode not in ("compact", "resume") and context_files:
                message += "\nInitial reference files:\n" + _context(run.workspace_root, context_files)
            if facts and (mode != "resume" or not pinned):
                message += "\nPinned facts:\n" + json.dumps(facts, ensure_ascii=False, sort_keys=True)
            instruction = expected = ""
            if mode in ("compact", "rebuild") and (smart or facts):
                instruction, expected = role_memory.receipt(message, facts)
            binding = dict(identity, key=key)
            if reference:
                binding["memory"] = reference
            with ledger._orch_lock(run.orch_dir):
                if state != _snapshot(run) or data != _read(run, state):
                    raise ledger.LedgerError("Run changed before sending the request.")
                data["bindings"][role] = dict(binding, pending=True)
                ledger._atomic_write_json(run.run_dir / "roles.json", data)
            reply = client.turn(identity, message + "\nCurrent request:\n" + prompt + instruction)

        counters = reply["counters"]
        last_request = usage.normalize_usage(counters.get("last") or {})
        row = dict(identity, role=role, mode=mode, phase=state["phase"], timestamp=ledger.utc_now_iso(),
                   access="write" if edit else "read", patch_events=reply["patch_events"],
                   usage_updates=reply["usage_updates"], turn_id=reply["turn_id"],
                   context_window=reply.get("context_window"), context_tokens=last_request["total_tokens"],
                   usage=_delta(counters, previous if mode == "resume" else None))
        if policy:
            row["policy"] = policy
        if reference:
            row["memory_sha256"] = reference["sha256"]
        if edit:
            row.update(write_files=targets, changed=False)
            if len(targets) == 1:
                row["write_file"] = targets[0]
        with ledger._orch_lock(run.orch_dir):
            if state != _snapshot(run) or _read(run, state) != data:
                raise ledger.LedgerError("Run changed during consultation. Discarding stale response.")
            try:
                if reference:
                    role_memory.load(run.workspace_root, None, reference)
                if expected:
                    body, _, ack = reply["answer"].rstrip().rpartition("\n")
                    row["checkpoint_verified"] = bool(body.strip() and ack.strip() == expected)
                    if not row["checkpoint_verified"]:
                        raise ledger.LedgerError("Checkpoint receipt mismatch. No edits applied. Inspect before --fresh.")
                    reply["answer"] = body.strip()
                if edit:
                    if not row["patch_events"] or not run.audit_locked_tests(state)["ok"]:
                        raise ledger.LedgerError("Unconfirmed file change or failed locked-test audit. No edit applied.")
                    row["changed_files"] = edit.apply(reply["patch_paths"])
                    row["changed"] = bool(row["changed_files"])
            except (ledger.LedgerError, OSError, ValueError):
                # A completed model call used quota even when its output cannot be applied.
                rows.append(dict(row, rejected=True))
                ledger._atomic_write_json(run.run_dir / "roles.json", data)
                raise
            data["bindings"][role] = dict(binding, turn_id=row["turn_id"], total=counters.get("total"))
            rows.append(row)
            ledger._atomic_write_json(run.run_dir / "roles.json", data)
        if row.get("changed"):
            run.record_step("role", "Updated " + ", ".join(row["changed_files"]))
        return dict(row, answer=reply["answer"], run_id=run.run_id)
