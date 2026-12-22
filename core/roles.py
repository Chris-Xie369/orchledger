"""Run-local routing of read-only Codex consultations for orch-loop."""
from __future__ import annotations

import json
import os
import uuid
from pathlib import Path
from typing import List, Optional

from core import codex_rpc, config, ledger, usage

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


def _brief(state: dict, role: str) -> str:
    """Reconstruct current context without echoing plan text or verification logs."""
    info = {"run": state["run_id"], "phase": state["phase"], "role": role,
            "plan": state.get("plan_path"), "plan_sha256": state.get("planned_sha256")}
    if state["phase"] in ("EXECUTING", "REVIEWING"):
        info["execution"] = state["execution"]["id"]
        info["latest_evidence"] = (state.get("latest_verification") or {}).get("evidence_id")
    if state["phase"] == "REPLAN_REQUIRED" and state.get("escalation_history"):
        info["trigger"] = state["escalation_history"][-1]["trigger"]
    return ("OrchLedger read-only consultation. No tools or edits. Return advice or proposed code as text. "
            "Current state supersedes earlier instructions.\n" + json.dumps(info, ensure_ascii=False))


def _context(root: Path, paths: List[str]) -> str:
    parts = []
    remaining = 256 * 1024
    for name in paths:
        path = (root / name).resolve()
        if (not path.is_relative_to(root) or not path.is_file()
                or {".git", ".orch"}.intersection(path.relative_to(root).parts)):
            raise ledger.LedgerError("Context must be a regular workspace file outside .git and .orch.")
        with path.open("rb") as handle:
            content = handle.read(remaining + 1)
        remaining -= len(content)
        if remaining < 0:
            raise ledger.LedgerError("Combined role context exceeds 256 KiB.")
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


def dispatch(run: ledger.RunLedger, prompt: str, context_files: List[str], fresh: bool, timeout: int) -> dict:
    _check_location(run)
    if not prompt.strip() or not 1 <= timeout <= 1800:
        raise ledger.LedgerError("Provide a nonempty prompt and timeout between 1 and 1800 seconds.")
    # Serialize role calls only. Host hooks must be able to take the ledger lock.
    with ledger._orch_lock(run.run_dir / "roles"):
        with ledger._orch_lock(run.orch_dir):
            state = _snapshot(run)
            data = _read(run, state)
            if not state.get("role_instance"):
                state["role_instance"] = uuid.uuid4().hex
                data.update(instance=state["role_instance"], run_id=run.run_id, workspace=str(run.workspace_root))
                ledger._atomic_write_json(run.run_dir / "roles.json", data)
                run._save(state)
        role = _PHASES[state["phase"]]
        settings = (state.get("model_config") or config.DEFAULT_ROLE_CONFIG)[role]
        model, effort = settings["model"], settings["effort"]
        home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").resolve()
        key = {"host": "codex", "home": str(home), "role": role, "model": model, "effort": effort}
        previous = data["bindings"].get(role)
        mode = "start"
        if previous:
            if fresh:
                previous, mode = None, "fresh"
            elif previous.get("pending"):
                raise ledger.LedgerError("Prior turn outcome unknown. Inspect the run before using --fresh.")
            elif previous.get("key") != key:
                raise ledger.LedgerError("Role settings changed. Inspect them before requesting --fresh.")
            else:
                last = next((row for row in reversed(data["turns"]) if row["role"] == role), None)
                if not last or any(last[k] != previous[k] for k in ("thread_id", "turn_id")):
                    raise ledger.LedgerError("Role binding does not match its last recorded thread.")
                mode = "resume"
        with codex_rpc.connect(run.workspace_root, timeout) as client:
            try:
                identity = client.open_thread(run.workspace_root, model, effort, previous)
            except codex_rpc.MissingThread:
                previous, mode = None, "rebuild"
                identity = client.open_thread(run.workspace_root, model, effort, None)
            tid = identity["thread_id"]
            if not previous and any(row["thread_id"] == tid for row in data["turns"]):
                raise ledger.LedgerError("Codex returned a previously used thread for a new role session.")
            message = _brief(state, role)
            if not previous and context_files:
                message += "\nInitial reference files:\n" + _context(run.workspace_root, context_files)
            with ledger._orch_lock(run.orch_dir):
                if state != _snapshot(run):
                    raise ledger.LedgerError("Run changed before sending the request.")
                # Persist before submission. A crash or interrupted turn must
                # not leak unconfirmed usage into a later cumulative delta.
                data["bindings"][role] = dict(identity, key=key, pending=True)
                ledger._atomic_write_json(run.run_dir / "roles.json", data)
            reply = client.turn(identity, message + "\nCurrent request:\n" + prompt)
        row = dict(identity, role=role, mode=mode, phase=state["phase"], timestamp=ledger.utc_now_iso(),
                   turn_id=reply["turn_id"], usage=_delta(reply["counters"], previous))
        with ledger._orch_lock(run.orch_dir):
            if state != _snapshot(run):
                raise ledger.LedgerError("Run changed during consultation. Discarding stale response.")
            data["bindings"][role] = dict(identity, key=key, turn_id=row["turn_id"],
                                          total=reply["counters"].get("total"))
            data["turns"].append(row)
            ledger._atomic_write_json(run.run_dir / "roles.json", data)
        return dict(row, answer=reply["answer"], run_id=run.run_id)
