"""Run-local routing of Codex roles for orch-loop."""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import uuid
from pathlib import Path
from typing import List, Optional, Tuple, Union

from core import codex_rpc, config, ledger, role_context, role_edit, role_memory, role_notes, role_policy, usage

_PHASES = {"PLANNING": "planner", "REPLAN_REQUIRED": "planner", "REVIEWING": "planner",
           "EXECUTING": "executor"}


def _check_location(run: ledger.RunLedger) -> None:
    if (Path(run.run_id).name != run.run_id or run.run_id in (".", "..")
            or run.run_dir.resolve() != run.run_dir
            or any((run.run_dir / name).is_symlink() for name in ("state.json", "roles.json", "roles"))):
        raise ledger.LedgerError("Role data must stay inside the workspace run directory.")


def _snapshot(run: ledger.RunLedger, *, check_plan: bool = True) -> dict:
    state = run.load()
    active = ledger._read_json_strict(run.active_path, "active run")
    if (active.get("run_id") != run.run_id or state["run_id"] != run.run_id
            or Path(state["workspace_root"]).resolve() != run.workspace_root):
        raise ledger.LedgerError("Active run or workspace changed.")
    if state["active_mode"] != "orch-loop" or state["phase"] not in _PHASES or state["circuit_breaker"]["tripped"]:
        raise ledger.LedgerError("Role calls require an active planning, execution or review phase of orch-loop.")
    if check_plan and state["phase"] in ("EXECUTING", "REVIEWING"):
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


def _brief(state: dict, role: str, targets: List[str]) -> Tuple[str, str]:
    """Keep volatile evidence, execution and phase fields out of the opening prefix."""
    scope: dict = {"run": state["run_id"], "role": role,
                   "plan": state.get("plan_path"), "plan_sha256": state.get("planned_sha256")}
    info = {"phase": state["phase"]}
    if state["phase"] in ("EXECUTING", "REVIEWING"):
        info["execution"] = state["execution"]["id"]
        info["latest_evidence"] = (state.get("latest_verification") or {}).get("evidence_id")
    if state["phase"] == "REPLAN_REQUIRED" and state.get("escalation_history"):
        info["trigger"] = state["escalation_history"][-1]["trigger"]
    instruction = "Read-only consultation. No tools or edits. Return advice or proposed code as text."
    if targets:
        scope["staged_files"] = targets
        instruction = ("Use apply_patch to edit only the listed staged files in the current directory. "
                       "No shell or other tools. Finish with a short text report.")
    prefix = instruction + " Current state supersedes earlier instructions.\n"
    return (prefix + json.dumps(scope, ensure_ascii=False, separators=(",", ":")),
            "\nCurrent ledger state:\n" + json.dumps(info, ensure_ascii=False, separators=(",", ":")))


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


def _delta(counters: dict, previous: Optional[dict], *, single_request: bool = False) -> dict:
    # Total covers all model requests within the turn, including intermediate
    # requests. The host's 'last' alone can undercount a multi-request turn.
    total = counters.get("total") or {}
    if not previous and not total and single_request:
        return usage.normalize_usage(counters.get("last") or {})
    before = (previous or {}).get("total") or {}
    changes = total if not previous else {
        k: v - before[k] for k, v in total.items()
        if type(v) is int and type(before.get(k)) is int
    }
    # After a reset or compaction the delta can be smaller than the last
    # request alone. Never present such data as measured savings.
    last = counters.get("last") or {}
    if any(value < 0 or (type(last.get(k)) is int and value < last[k])
           for k, value in changes.items() if type(value) is int):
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


def _history(previous: Optional[dict], key: dict, rows: List[dict]) -> List[dict]:
    if previous and previous.get("pending"):
        raise ledger.LedgerError("Prior turn outcome unknown. Inspect the run before using --fresh.")
    if not previous:
        return []
    if previous.get("key") != key:
        raise ledger.LedgerError("Role settings changed. Inspect them before requesting --fresh.")
    last = next((r for r in reversed(rows) if r["role"] == key["role"]), None)
    if not last or any(last[k] != previous[k] for k in ("thread_id", "turn_id")):
        raise ledger.LedgerError("Role binding does not match its last recorded thread.")
    return [r for r in rows if r["thread_id"] == previous["thread_id"]]


def dispatch(run: ledger.RunLedger, prompt: str, context_files: List[str], fresh: bool, timeout: int,
             compact_after: Optional[int] = None, handoff_file: Optional[str] = None,
             write_file: Optional[Union[str, List[str]]] = None, smart: bool = False,
             budget: Optional[int] = None, memory_file: Optional[str] = None, *,
             auto_memory: bool = False, sync_files: Optional[List[str]] = None,
             delta_sync: bool = False, on_demand: bool = False, candidate_files: Optional[List[str]] = None,
             notes_file: Optional[str] = None, approve_notes: Optional[str] = None, resync: bool = False) -> dict:
    _check_location(run)
    if not prompt.strip() or not 1 <= timeout <= 1800:
        raise ledger.LedgerError("Provide a nonempty prompt and timeout between 1 and 1800 seconds.")
    if ((compact_after is not None and (compact_after < 1 or smart))
            or (handoff_file and not (compact_after or smart))):
        raise ledger.LedgerError("Use --smart-compact or a positive --compact-after threshold for handoff.")
    if budget is not None and (not smart or budget < 1):
        raise ledger.LedgerError("A positive --context-budget requires --smart-compact.")
    if candidate_files and not on_demand:
        raise ledger.LedgerError("--candidate-file requires --on-demand.")
    if delta_sync and not (sync_files or candidate_files):
        raise ledger.LedgerError("--delta-sync requires --sync-file or an on-demand --candidate-file.")
    if on_demand and not (sync_files or candidate_files):
        raise ledger.LedgerError("--on-demand requires --sync-file or --candidate-file.")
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
        if resync:
            last: dict = next((r for r in reversed(rows) if r.get("role") == role), {})
            if (fresh or not previous or not previous.get("pending") or not previous.get("resync")
                    or not last.get("host_compacted") or not last.get("rejected") or last.get("changed")
                    or not last.get("resync_allowed") or last.get("phase") != state["phase"]
                    or not (sync_files or candidate_files) or not (delta_sync or on_demand)):
                raise ledger.LedgerError("--resync needs a completed, unapplied host compaction and its references.")
            previous = dict(previous, pending=False)
        pinned = (previous or {}).get("memory")
        reference, facts = role_memory.load(run.workspace_root, memory_file,
                                            None if fresh and memory_file else pinned)
        auto: dict = {}
        if auto_memory:
            auto, extracted = role_memory.extract(run, state)
            facts = role_memory.merge(facts, extracted)
        elif previous and previous.get("auto_memory") and not fresh:
            raise ledger.LedgerError("Repeat --auto-memory for this role or inspect before --fresh.")
        notes, facts = role_notes.bind(run.workspace_root, notes_file, approve_notes, (previous or {}).get("notes"),
                                       fresh, facts, prompt)
        if edit:
            protected = [reference, notes] + [b[k] for r, b in data["bindings"].items() if r != role
                                              for k in ("memory", "notes") if b.get(k)]
            for ref in protected:
                if ref and any((run.workspace_root / ref["path"]).samefile(run.workspace_root / name)
                               for name in targets):
                    raise ledger.LedgerError("A staged edit cannot modify pinned role memory.")

        def retry_identity() -> str:
            # A rejected turn may be retried only under the same instructions,
            # approved facts, execution and original staged files.
            parts = [_brief(state, role, targets), reference, auto, notes, delta_sync, on_demand,
                     edit.original_digests() if edit else {}]
            return hashlib.sha256(json.dumps(parts, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

        def prepare(kind: str) -> tuple:
            """Build the exact input for one possible thread, with no model calls."""
            message, live = _brief(state, role, targets)
            resumed = previous if kind == "resume" and previous else {}
            refresh = bool(resumed.get("host_compacted"))
            revised = bool(resumed and auto and auto != resumed.get("auto_memory"))
            notes_changed = bool(notes and notes != resumed.get("notes"))
            summary = ""
            if kind == "compact" or (kind == "rebuild" and (smart or facts)):
                summary = role_memory.checkpoint(run, state, rows, detailed=bool(smart or facts), facts=facts)
                live += summary
                if handoff_file:
                    live += "\nApproved handoff:\n" + _context(run.workspace_root, [handoff_file], 8192)
            if kind not in ("compact", "resume") and context_files:
                live += "\nInitial reference files:\n" + _context(run.workspace_root, context_files)
            reset = refresh or on_demand != bool(resumed.get("on_demand"))
            prior_files = {} if reset else resumed.get("synced", {})
            query = prompt if on_demand else None
            checkpoint = bool(resync or (kind in ("compact", "rebuild") and (smart or facts))
                              or ((refresh or revised) and facts) or notes_changed)
            indexes: dict = {}
            if delta_sync:
                prior_indexes = {} if reset else resumed.get("line_indexes", {})
                overhead = 0 if checkpoint else sum(len(part.encode()) for part in role_memory.receipt("", facts))
                context, synced, sync_stats, indexes = role_context.incremental(
                    run.workspace_root, sync_files or [], prior_files, prior_indexes,
                    receipt_bytes=overhead, query=query, candidates=candidate_files)
            else:
                context, synced, sync_stats = role_context.sync(run.workspace_root, sync_files or [], prior_files,
                                                                query=query, candidates=candidate_files)
            if delta_sync or on_demand:
                sync_stats["message_sha256"] = hashlib.sha256(context.encode("utf-8")).hexdigest()
            if facts and (kind != "resume" or refresh or revised or notes_changed or (reference and not pinned)):
                if revised:
                    message += "\nThe following facts replace the previous plan facts."
                if notes_changed and resumed:
                    message += "\nReplace previous handoff facts with this complete current set."
                message += "\nPinned facts:\n" + json.dumps(facts, ensure_ascii=False, sort_keys=True,
                                                             separators=(",", ":"))
            message += context
            prefix_length = len(message)
            message += live
            instruction = expected = ""
            if sync_stats.get("delta_files") or checkpoint:
                instruction, expected = role_memory.receipt(message, facts)
            wire = message + "\nCurrent request:\n" + prompt + instruction
            if resync and (sync_stats.get("source_sha256", synced) != previous["resync"]["sources"]
                           or synced != previous["resync"]["views"]
                           or retry_identity() != previous["resync"].get("identity_sha256")
                           or hashlib.sha256(prompt.encode()).hexdigest() != previous["resync"]["prompt_sha256"]):
                raise ledger.LedgerError("Use the same request, facts, execution, targets and references with --resync.")
            return wire, expected, synced, sync_stats, indexes, prefix_length, len(summary.encode("utf-8"))

        policy: dict = {}
        history: List[dict] = []
        if previous and fresh:
            previous, mode = None, "fresh"
        else:
            history = _history(previous, key, rows)
            mode = "resume" if history else "start"
            if not resync and compact_after and len(history) >= compact_after:
                mode = "compact"
        # Decide using the actual candidate after file reuse and fact selection.
        # Rebuild from full references whenever the selected thread changes.
        prepared = prepare(mode)
        if mode == "resume" and smart and not resync:
            replacement = prepare("compact")
            policy = role_policy.decide(history, budget, request_bytes=len(prepared[0].encode("utf-8")),
                                        compact_bytes=len(replacement[0].encode("utf-8")),
                                        writing=bool(edit), rebuilds=role_policy.openings(rows, history[-1]))
            if policy["compact"]:
                mode = "compact"
                prepared = replacement
        with codex_rpc.connect(cwd, timeout) as client:
            try:
                identity = _open(client, cwd, key, previous, mode, targets or None)
            except codex_rpc.MissingThread:
                if resync:
                    raise ledger.LedgerError("Cannot resync a missing thread. Inspect before --fresh.")
                mode = "rebuild"
                prepared = prepare(mode)
                identity = _open(client, cwd, key, previous, mode, targets or None)
            tid = identity["thread_id"]
            if mode != "resume" and any(row["thread_id"] == tid for row in rows):
                raise ledger.LedgerError("Codex returned a previously used thread for a new role session.")
            wire, expected, synced, sync_stats, indexes, prefix_length, summary_bytes = prepared
            binding = dict(identity, key=key)
            opening: dict = {}
            prior = (previous or {}).get("opening", {})
            if mode != "resume":
                opening, binding["opening"] = role_memory.opening(wire[:prefix_length], prior)
                opening["checkpoint_bytes"] = summary_bytes
            elif prior:
                binding["opening"] = prior
            if reference:
                binding["memory"] = reference
            if notes:
                binding["notes"] = notes
            if auto:
                binding["auto_memory"] = auto
            with ledger._orch_lock(run.orch_dir):
                if state != _snapshot(run) or data != _read(run, state):
                    raise ledger.LedgerError("Run changed before sending the request.")
                data["bindings"][role] = dict(binding, pending=True)
                ledger._atomic_write_json(run.run_dir / "roles.json", data)
            reply = client.turn(identity, wire)

        counters = reply["counters"]
        last_request = usage.normalize_usage(counters.get("last") or {})
        row = dict(identity, role=role, mode=mode, phase=state["phase"], timestamp=ledger.utc_now_iso(),
                   access="write" if edit else "read", patch_events=reply["patch_events"],
                   usage_updates=reply["usage_updates"], turn_id=reply["turn_id"],
                   request_bytes=len(wire.encode("utf-8")),
                   context_window=reply.get("context_window"), context_tokens=last_request["total_tokens"],
                   usage=_delta(counters, previous if mode == "resume" else None,
                                single_request=reply["usage_updates"] == 1 and not reply["patch_events"]
                                and not reply.get("host_compacted")))
        if policy:
            row["policy"] = policy
        if opening:
            row["opening"] = opening
        if reference:
            row["memory_sha256"] = reference["sha256"]
        if notes:
            row["notes"] = {k: v for k, v in notes.items() if k != "path"}
        if auto:
            row["auto_memory"] = auto
        if synced:
            row["sync"] = sync_stats
        if reply.get("host_compacted"):
            row["host_compacted"] = binding["host_compacted"] = True
        if resync:
            row["resynced"] = True
        if edit:
            row.update(write_files=targets, changed=False)
            if len(targets) == 1:
                row["write_file"] = targets[0]
        with ledger._orch_lock(run.orch_dir):
            # Confirm ownership before recording any outcome, including a rejected edit.
            if state != _snapshot(run, check_plan=False) or _read(run, state) != data:
                raise ledger.LedgerError("Run changed during consultation. Discarding stale response.")
            try:
                if state["phase"] in ("EXECUTING", "REVIEWING"):
                    run._frozen_execution(state)
                if reference:
                    role_memory.load(run.workspace_root, None, reference)
                if notes and role_notes.review(run.workspace_root, notes["path"])[0] != notes:
                    raise ledger.LedgerError("Handoff notes changed during consultation. Discarding response.")
                if auto and role_memory.extract(run, state)[0] != auto:
                    raise ledger.LedgerError("Plan facts changed during consultation. Discarding response.")
                originals = sync_stats.get("source_sha256", synced)
                paths = (sync_files or []) + (candidate_files or [])
                if synced and role_context.sync(run.workspace_root, paths, originals)[1] != originals:
                    raise ledger.LedgerError("Reference changed during consultation. Discarding response.")
                if expected:
                    body, _, ack = reply["answer"].rstrip().rpartition("\n")
                    row["checkpoint_verified"] = bool(body.strip() and ack.strip() == expected)
                    if not row["checkpoint_verified"]:
                        raise ledger.LedgerError("Checkpoint receipt mismatch. No edits applied. Inspect before --fresh.")
                    reply["answer"] = body.strip()
                if (row.get("host_compacted") and (delta_sync or on_demand)
                        and (sync_stats.get("delta_files") or sync_stats["reused_files"])):
                    # The host confirmed completion. No result or staged change
                    # has been accepted. Keep the counter baseline for an explicit,
                    # same-input retry only, never for a normal resume.
                    row["resync_allowed"] = True
                    data["bindings"][role] = dict(
                        binding, pending=True, turn_id=row["turn_id"], total=counters.get("total"),
                        resync={"sources": originals, "views": synced,
                                "identity_sha256": retry_identity(),
                                "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest()})
                    raise ledger.LedgerError("Host compacted during a delta update. "
                                             "Discarding response. Inspect before --resync or --fresh.")
                if edit:
                    if row.get("host_compacted") and (sync_stats["reused_files"] or (facts and not expected)):
                        raise ledger.LedgerError("Host compacted during a context-dependent write. "
                                                 "No edits applied. Inspect before --fresh.")
                    if not row["patch_events"] or not run.audit_locked_tests(state)["ok"]:
                        raise ledger.LedgerError("Unconfirmed file change or failed locked-test audit. No edit applied.")
                    row["changed_files"] = edit.apply(reply["patch_paths"])
                    row["changed"] = bool(row["changed_files"])
            except (ledger.LedgerError, OSError, ValueError):
                # A completed model call used quota even when its output cannot be applied.
                rows.append(dict(row, rejected=True))
                ledger._atomic_write_json(run.run_dir / "roles.json", data)
                raise
            if synced and not reply.get("host_compacted"):
                binding["synced"] = synced
                if on_demand:
                    binding["on_demand"] = True
                if indexes:
                    binding["line_indexes"] = indexes
            data["bindings"][role] = dict(binding, turn_id=row["turn_id"], total=counters.get("total"))
            rows.append(row)
            ledger._atomic_write_json(run.run_dir / "roles.json", data)
        if row.get("changed"):
            run.record_step("role", "Updated " + ", ".join(row["changed_files"]))
        return dict(row, answer=reply["answer"], run_id=run.run_id)
