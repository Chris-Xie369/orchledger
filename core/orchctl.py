"""Deterministic CLI controller for OrchLedger runs, ledger, evidence, and hooks."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

_REPO_ROOT = str(Path(__file__).resolve().parent.parent)
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from core import build_info, board, config, guard, ledger, role_notes, roles, router, teamwork, worktree  # noqa: E402


def _build_role_overrides(
    planner_spec: Optional[str],
    executor_spec: Optional[str],
    planner_effort: Optional[str],
    executor_effort: Optional[str],
) -> Dict[str, Dict[str, Optional[str]]]:
    overrides: Dict[str, Dict[str, Optional[str]]] = {}
    specs = {
        "planner": (planner_spec, planner_effort),
        "executor": (executor_spec, executor_effort),
    }
    for role, (spec, explicit_effort) in specs.items():
        if spec is None and explicit_effort is None:
            continue
        model_val: Optional[str] = None
        effort_val: Optional[str] = None
        if spec is not None:
            model_val, effort_val = config.parse_role_spec(spec)
        if explicit_effort is not None:
            effort_val = config.validate_effort(explicit_effort)
        overrides[role] = {"model": model_val, "effort": effort_val}
    return overrides


def _print_json(data: Dict[str, Any], *, compact: bool = False) -> None:
    sys.stdout.write(json.dumps(data, indent=None if compact else 2, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _brief_evidence(record: Dict[str, Any]) -> Dict[str, Any]:
    keys = (
        "evidence_id", "passed", "adhoc", "exit_code", "expected_exit_code",
        "fingerprint_version", "error",
    )
    return {key: record[key] for key in keys if key in record}


def _brief_audit(audit: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "ok": audit["ok"],
        "integrity_mode": audit["integrity_mode"],
        "checked_count": len(audit["checked_files"]),
    }


def _print_run(args: argparse.Namespace, state: Dict[str, Any]) -> None:
    """Project the response only. The ledger and its verification records stay intact."""
    if not args.brief or state["phase"] == "HALTED" or state["circuit_breaker"].get("tripped"):
        _print_json(state)
        return
    keys = [
        "run_id", "active_mode", "phase", "plan_path", "planned_sha256",
        "resume_phase", "milestone_id", "evidence_scope",
    ]
    if args.command in ("init", "status"):
        keys.extend(("model_config", "integrity_mode"))
    if args.command in ("replan", "status"):
        keys.extend(("counters", "limits"))
    summary = {key: state[key] for key in keys if state.get(key) is not None}
    if args.command == "scope":
        summary["allowed_count"] = len(state["allowed_write_paths"])
        summary["locked_count"] = len(state["locked_tests"])
    if args.command == "delegate":
        summary["delegate_count"] = len(state.get("delegate_sessions", []))
    if state["phase"] == "REPLAN_REQUIRED" and state["escalation_history"]:
        summary["last_escalation"] = state["escalation_history"][-1]
    # Replanning can leave the old execution in the ledger until the next freeze.
    if state["phase"] not in ("PLANNING", "REPLAN_REQUIRED"):
        if (state.get("execution") or {}).get("id"):
            summary["execution_id"] = state["execution"]["id"]
        if state.get("latest_verification"):
            summary["latest_verification"] = _brief_evidence(state["latest_verification"])
        if state.get("integration_review"):
            summary["integration_review"] = state["integration_review"]
    _print_json(summary, compact=True)


def _require_ledger(workspace: str, run_id: Optional[str] = None) -> ledger.RunLedger:
    if run_id:
        return ledger.RunLedger(Path(workspace), run_id)
    active = ledger.load_active_run(workspace)
    if active is None:
        raise ledger.RunNotFoundError("No active OrchLedger run in workspace: {0}".format(workspace))
    return active


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="orchctl", description="OrchLedger CLI")
    parser.add_argument("--workspace", default=".", help="Workspace root directory")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("version", help="Identify the installed controller and build")

    p_init = sub.add_parser("init", help="Initialize a new active run with mode mutex lock")
    p_init.add_argument("--mode", required=True, choices=list(ledger.VALID_MODES))
    p_init.add_argument("--run-id", default=None)
    p_init.add_argument(
        "--integrity", default="development", choices=list(ledger.VALID_INTEGRITY_MODES)
    )
    p_init.add_argument("--lock-test", action="append", default=[], dest="locked_tests")
    p_init.add_argument("--allow-write", action="append", default=[], dest="allowed_write_paths")
    p_init.add_argument("--constraint", action="append", default=[], dest="negative_constraints")
    p_init.add_argument("--planner", default=None, help="Planner model[:effort] override")
    p_init.add_argument("--executor", default=None, help="Executor model[:effort] override")
    p_init.add_argument("--planner-effort", default=None, help="Planner thinking effort override")
    p_init.add_argument("--executor-effort", default=None, help="Executor thinking effort override")

    p_cfg = sub.add_parser("config", help="Show, set, reset, or run interactive UI for role settings")
    p_cfg.add_argument("action", nargs="?", default="show", choices=["show", "set", "reset", "ui"])
    p_cfg.add_argument("--scope", default="global", choices=["global", "project", "all"])
    p_cfg.add_argument("--host", default="auto", choices=list(config.SUPPORTED_DISCOVERY_HOSTS), help="Active agent host for model discovery")
    p_cfg.add_argument("--mode", default=None, help="Optional mode key (e.g. orch-loop)")
    p_cfg.add_argument("--planner", default=None, help="Planner model[:effort]")
    p_cfg.add_argument("--executor", default=None, help="Executor model[:effort]")
    p_cfg.add_argument("--planner-effort", default=None, help="Planner effort")
    p_cfg.add_argument("--executor-effort", default=None, help="Executor effort")

    p_role = sub.add_parser("role", help="Consult the current orch-loop role via Codex (uses model quota)")
    p_role.add_argument("--prompt", help="Task or handoff text (default: stdin)")
    p_role.add_argument("--context-file", action="append", default=[],
                        help="UTF-8 workspace file for new threads only, repeatable")
    p_role.add_argument("--sync-file", action="append", default=[],
                        help="Send an approved workspace file on first use or change, repeatable")
    p_role.add_argument("--delta-sync", action="store_true",
                        help="Send smaller verified changes for eligible references")
    p_role.add_argument("--on-demand", action="store_true",
                        help="Load Python definitions and static dependencies from approved files")
    p_role.add_argument("--candidate-file", action="append", default=[],
                        help="With --on-demand, allow selection by path, symbol or import from selected code")
    p_role.add_argument("--auto-memory", action="store_true",
                        help="Extract facts locally from the registered plan for this role")
    p_role.add_argument("--fresh", action="store_true", help="Replace this role's binding with a new thread")
    p_role.add_argument("--resync", action="store_true",
                        help="Retry a completed turn rejected for host compaction with full selected references")
    pressure = p_role.add_mutually_exclusive_group()
    pressure.add_argument("--smart-compact", action="store_true",
                          help="Rotate under context pressure using growth and recent cache coverage")
    pressure.add_argument("--compact-after", type=int, metavar="N",
                          help="After N calls per thread, replace history with a short ledger summary")
    p_role.add_argument("--handoff-file", help="Optional UTF-8 notes for compacted threads only (8 KiB)")
    p_role.add_argument("--context-budget", type=int, help="Optional soft token limit for --smart-compact")
    p_role.add_argument("--memory-file", help="Pin a JSON file with approved requirements, decisions, pending and anchors")
    p_role.add_argument("--notes-file", help="Bind reviewed handoff notes and check marked prompt lines")
    p_role.add_argument("--approve-notes", help="Approve this role's first or updated notes by SHA-256")
    p_notes = sub.add_parser("notes", help="Preview active handoff facts locally without a model call")
    p_notes.add_argument("--file", required=True, help="Workspace file of marked handoff notes")
    p_notes.add_argument("--prompt", default="", help="Check marked lines against this file, use - for stdin")
    p_role.add_argument("--write-file", action="append", help="Existing in-scope text file to update, repeat up to 8 times")
    p_role.add_argument("--timeout", type=int, default=180)
    p_usage = sub.add_parser("usage", help="Summarize recorded Codex role usage")
    p_usage.add_argument("--run-id")
    p_usage.add_argument("--details", action="store_true", help="Include per-turn counters")

    p_status = sub.add_parser("status", help="Show active run diagnostic status")
    p_status.add_argument("--run-id", default=None)

    p_scope = sub.add_parser("scope", help="Update plan path, write scope, and locked tests")
    p_scope.add_argument("--run-id", default=None)
    p_scope.add_argument("--plan-path", default=None)
    p_scope.add_argument("--lock-test", action="append", default=None, dest="locked_tests")
    p_scope.add_argument("--allow-write", action="append", default=None, dest="allowed_write_paths")
    p_scope.add_argument("--constraint", action="append", default=None, dest="negative_constraints")

    p_delegate = sub.add_parser("delegate", help="Register a child agent session for the active run")
    p_delegate.add_argument("--host", required=True, choices=guard.SUPPORTED_HOSTS)
    p_delegate.add_argument("--session", required=True)

    p_phase = sub.add_parser("phase", help="Transition active run phase")
    p_phase.add_argument("--to", required=True, choices=list(ledger.VALID_PHASES))
    p_phase.add_argument("--reason", default="")
    p_phase.add_argument("--run-id", default=None)

    p_replan = sub.add_parser("replan", help="Trigger an automatic/manual replan escalation")
    p_replan.add_argument("--trigger", required=True, choices=list(ledger.VALID_TRIGGERS))
    p_replan.add_argument("--reason", required=True)
    p_replan.add_argument("--run-id", default=None)

    p_res = sub.add_parser("record-result", help="Record tool execution success or failure")
    p_res.add_argument("--success", action="store_true")
    p_res.add_argument("--failure", action="store_true")
    p_res.add_argument("--cmd", default="")
    p_res.add_argument("--error", default="")
    p_res.add_argument("--run-id", default=None)

    p_ver = sub.add_parser("verify", help="Run verification command, capture evidence, and audit tests")
    p_ver.add_argument("--run-id", default=None)
    p_ver.add_argument("--adhoc", action="store_true", help="Record diagnostics without satisfying a plan check")
    p_ver.add_argument("--timeout", type=int, default=120)
    p_ver.add_argument("verify_cmd", nargs=argparse.REMAINDER)

    p_audit = sub.add_parser("audit-tests", help="Audit locked tests for tampering")
    p_audit.add_argument("--run-id", default=None)

    p_close = sub.add_parser("close", help="Close active run as COMPLETED or HALTED")
    p_close.add_argument("--status", default="COMPLETED", choices=["COMPLETED", "HALTED"])
    p_close.add_argument("--reason", default="")
    p_close.add_argument("--keep-active", action="store_true")
    p_close.add_argument("--run-id", default=None)

    p_unhalt = sub.add_parser(
        "unhalt", help="Human-only recovery of a HALTED run back to PLANNING"
    )
    p_unhalt.add_argument("--run-id", required=True)
    p_unhalt.add_argument("--confirm", required=True, help="Repeat run-id to confirm unhalt")
    p_unhalt.add_argument("--note", default="")

    p_guard = sub.add_parser("guard", help="Run hook guard wire adapter")
    p_guard.add_argument("--host", required=True, choices=list(guard.SUPPORTED_HOSTS))
    p_guard.add_argument("--event", required=True, choices=list(guard.SUPPORTED_EVENTS))
    p_guard.add_argument("--fail-closed-exit", action="store_true")

    p_challenge = sub.add_parser(
        "challenge", help="Record an adversarial challenge round (trips HALTED at 3)"
    )
    p_challenge.add_argument("--reason", required=True)
    p_challenge.add_argument("--run-id", default=None)

    p_vrej = sub.add_parser(
        "verifier-reject", help="Record a verifier rejection (trips HALTED at 2)"
    )
    p_vrej.add_argument("--reason", required=True)
    p_vrej.add_argument("--run-id", default=None)

    p_route = sub.add_parser("route", help="Classify prompt intent into an orchestration mode")
    p_route.add_argument("--prompt", required=True)

    p_board = sub.add_parser("board", help="Operate SQLite WAL shared message board")
    p_board.add_argument(
        "--action",
        required=True,
        choices=["register", "set-state", "post", "read", "list-workers", "check-stall"],
    )
    p_board.add_argument("--db", default=None, help="Path to board.sqlite (defaults to active run)")
    p_board.add_argument("--run-id", default=None)
    p_board.add_argument("--name", default="")
    p_board.add_argument("--group", default="workers")
    p_board.add_argument("--state", default="waiting")
    p_board.add_argument("--detail", default="")
    p_board.add_argument("--sender", default="coordinator")
    p_board.add_argument("--recipient", default=None)
    p_board.add_argument("--body", default="")
    p_board.add_argument("--since-id", type=int, default=0)
    p_board.add_argument("--timeout", type=float, default=300.0)

    p_wt = sub.add_parser("worktree", help="Analyze dependencies, manage .parallel-lock.json and git worktrees")
    p_wt.add_argument(
        "--action",
        required=True,
        choices=["analyze", "lock", "create", "list", "remove", "merge"],
    )
    p_wt.add_argument("--files", nargs="*", default=[])
    p_wt.add_argument("--fan-in", type=int, default=2)
    p_wt.add_argument("--assignments-json", default="{}")
    p_wt.add_argument("--shared-base", nargs="*", default=[])
    p_wt.add_argument("--worker", default="")
    p_wt.add_argument("--base-ref", default="HEAD")
    p_wt.add_argument("--force", action="store_true")

    p_tw = sub.add_parser("teamwork", help="Manage milestone scope lock, four gates, and rotation")
    p_tw.add_argument(
        "--action",
        required=True,
        choices=["lock-scope", "gate", "check-gates", "rotate", "reopen-review"],
    )
    p_tw.add_argument("--run-id", default=None)
    p_tw.add_argument("--scope-json", default="{}")
    p_tw.add_argument("--allow-amend", action="store_true")
    p_tw.add_argument("--confirm-run-id", default="")
    p_tw.add_argument("--milestone", default="M1")
    p_tw.add_argument("--gate", default="", choices=[""] + list(teamwork.FOUR_GATES))
    p_tw.add_argument("--passed", action="store_true")
    p_tw.add_argument("--failed", action="store_true")
    p_tw.add_argument("--reviewer", default="gate-auditor")
    p_tw.add_argument("--evidence-ref", default="")
    p_tw.add_argument("--notes", default="")
    p_tw.add_argument("--summary", default="Milestone completed and verified.")
    p_tw.add_argument("--completed-step", action="append", default=[], dest="completed_steps")
    p_tw.add_argument("--remaining-step", action="append", default=[], dest="remaining_steps")
    p_tw.add_argument("--modified-file", action="append", default=[], dest="modified_files")
    p_tw.add_argument("--next-milestone", default=None)

    for command in (p_init, p_status, p_scope, p_delegate, p_phase, p_replan, p_ver, p_audit, p_close):
        command.add_argument("--brief", action="store_true", help="Summarize successful JSON output")

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    ws = str(Path(args.workspace).resolve())

    try:
        if args.command == "version":
            _print_json(build_info())
            return 0

        if args.command == "init":
            overrides = _build_role_overrides(
                args.planner,
                args.executor,
                args.planner_effort,
                args.executor_effort,
            )
            resolved_cfg = config.resolve_config(ws, mode=args.mode, overrides=overrides or None)
            run_ledger = ledger.init_run(
                workspace=ws,
                mode=args.mode,
                run_id=args.run_id,
                integrity_mode=args.integrity,
                locked_tests=args.locked_tests,
                allowed_write_paths=args.allowed_write_paths,
                negative_constraints=args.negative_constraints,
                model_config={
                    "planner": resolved_cfg["planner"],
                    "executor": resolved_cfg["executor"],
                },
            )
            _print_run(args, run_ledger.load())
            return 0

        if args.command == "config":
            if args.mode is not None and args.mode not in ledger.VALID_MODES:
                raise config.ConfigError(
                    "Invalid mode '{0}'. Expected one of: {1}".format(
                        args.mode, ", ".join(ledger.VALID_MODES)
                    )
                )
            if args.action == "show":
                overrides = _build_role_overrides(
                    args.planner,
                    args.executor,
                    args.planner_effort,
                    args.executor_effort,
                )
                _print_json(
                    config.resolve_config(
                        ws,
                        mode=args.mode or "orch-loop",
                        overrides=overrides or None,
                        host=args.host,
                    )
                )
                return 0
            if args.action == "set":
                if args.scope == "all":
                    raise config.ConfigError("Config 'set' requires --scope global or --scope project (not 'all').")
                updates = _build_role_overrides(
                    args.planner,
                    args.executor,
                    args.planner_effort,
                    args.executor_effort,
                )
                _print_json(config.update_config(args.scope, ws, updates, mode=args.mode))
                return 0
            if args.action == "reset":
                _print_json(config.reset_config(args.scope, ws, mode=args.mode))
                return 0
            if args.action == "ui":
                config.run_config_wizard(ws, mode=args.mode, host=args.host)
                return 0

        if args.command in ("role", "usage", "notes"):
            try:
                if args.command == "notes":
                    ref, facts = role_notes.review(Path(ws), args.file)
                    text = sys.stdin.read() if args.prompt == "-" else args.prompt
                    _print_json(dict(ref, facts=facts, missing_lines=role_notes.missing(text, facts)))
                    return 0
                run = _require_ledger(ws, getattr(args, "run_id", None))
                if args.command == "usage":
                    _print_json(roles.report(run, args.details))
                else:
                    if run.workspace_root != Path(ws):
                        raise ledger.LedgerError("Run role from the active project's root.")
                    prompt = args.prompt if args.prompt is not None else sys.stdin.read()
                    _print_json(roles.dispatch(run, prompt, args.context_file, args.fresh, args.timeout,
                                               args.compact_after, args.handoff_file, args.write_file,
                                               args.smart_compact, args.context_budget, args.memory_file,
                                               auto_memory=args.auto_memory, sync_files=args.sync_file,
                                               delta_sync=args.delta_sync, on_demand=args.on_demand,
                                               candidate_files=args.candidate_file,
                                               notes_file=args.notes_file, approve_notes=args.approve_notes,
                                               resync=args.resync))
            except (OSError, ValueError, KeyError, TypeError) as exc:
                raise ledger.LedgerError("Unable to read role context or session state.") from exc
            return 0

        if args.command == "status":
            run_ledger = _require_ledger(ws, args.run_id)
            if args.brief:
                state = run_ledger.load()
                if state["phase"] not in ledger.TERMINAL_PHASES:
                    _print_run(args, state)
                    return 0
            # Preserve historical evidence scope and the full halted-run diagnosis.
            _print_run(args, dict(run_ledger.get_diagnostic_report(), build=build_info()))
            return 0

        if args.command == "scope":
            run_ledger = _require_ledger(ws, args.run_id)
            state = run_ledger.update_scope(
                plan_path=args.plan_path,
                allowed_write_paths=args.allowed_write_paths,
                locked_tests=args.locked_tests,
                negative_constraints=args.negative_constraints,
            )
            _print_run(args, state)
            return 0

        if args.command == "delegate":
            run_ledger = _require_ledger(ws)
            _print_run(args, run_ledger.set_session("{}:{}".format(args.host, args.session), delegate=True))
            return 0

        if args.command == "phase":
            run_ledger = _require_ledger(ws, args.run_id)
            state = run_ledger.transition_phase(args.to, reason=args.reason)
            _print_run(args, state)
            return 0

        if args.command == "replan":
            run_ledger = _require_ledger(ws, args.run_id)
            state = run_ledger.trigger_replan(args.trigger, reason=args.reason)
            _print_run(args, state)
            return 2 if state["phase"] == "HALTED" else 0

        if args.command == "record-result":
            if args.success == args.failure:
                raise ledger.LedgerError("Specify exactly one of --success or --failure.")
            run_ledger = _require_ledger(ws, args.run_id)
            state = run_ledger.record_tool_result(
                success=bool(args.success), command=args.cmd, error=args.error
            )
            _print_json(state)
            return 2 if state["phase"] == "HALTED" else 0

        if args.command == "verify":
            cmd_parts = list(args.verify_cmd or [])
            if cmd_parts and cmd_parts[0] == "--":
                cmd_parts = cmd_parts[1:]
            if not cmd_parts:
                raise ledger.LedgerError("Missing verification command after 'verify --'.")
            run_ledger = _require_ledger(ws, args.run_id)
            code, report = run_ledger.verify(cmd_parts, timeout=args.timeout, adhoc=args.adhoc)
            if args.brief and code == 0:
                evidence = _brief_evidence(report["evidence"])
                if report["evidence"].get("integration_review"):
                    evidence["integration_review"] = report["evidence"]["integration_review"]
                _print_json({
                    "ok": report["ok"], "phase": report["phase"], "run_id": run_ledger.run_id,
                    "audit": _brief_audit(report["audit"]), "evidence": evidence,
                }, compact=True)
            else:
                _print_json(report)
            return code

        if args.command == "audit-tests":
            run_ledger = _require_ledger(ws, args.run_id)
            audit = run_ledger.audit_locked_tests()
            brief = args.brief and audit["ok"]
            _print_json(_brief_audit(audit) if brief else audit, compact=brief)
            return 0 if audit["ok"] else 3

        if args.command == "close":
            run_ledger = _require_ledger(ws, args.run_id)
            clear_active = not args.keep_active and args.status == "COMPLETED"
            if args.status == "COMPLETED" and args.keep_active:
                clear_active = False
            elif not args.keep_active:
                clear_active = True
            state = run_ledger.close_run(
                status=args.status, reason=args.reason, clear_active=clear_active
            )
            _print_run(args, state)
            return 0

        if args.command == "unhalt":
            run_ledger = ledger.RunLedger(Path(ws), args.run_id)
            state = run_ledger.unhalt(confirm_run_id=args.confirm, note=args.note)
            _print_json(state)
            return 0

        if args.command == "guard":
            guard_argv = ["--host", args.host, "--event", args.event, "--cwd", ws]
            if args.fail_closed_exit:
                guard_argv.append("--fail-closed-exit")
            return guard.main(guard_argv)

        if args.command == "challenge":
            run_ledger = _require_ledger(ws, args.run_id)
            state = run_ledger.record_challenge_round(reason=args.reason)
            _print_json(state)
            return 2 if state["phase"] == "HALTED" else 0

        if args.command == "verifier-reject":
            run_ledger = _require_ledger(ws, args.run_id)
            state = run_ledger.record_verifier_rejection(reason=args.reason)
            _print_json(state)
            return 2 if state["phase"] == "HALTED" else 0

        if args.command == "route":
            _print_json(router.classify_intent(args.prompt))
            return 0

        if args.command == "board":
            if args.db:
                db_path = Path(args.db)
            else:
                run_ledger = _require_ledger(ws, args.run_id)
                db_path = run_ledger.run_dir / "board.sqlite"
            mb = board.MessageBoard(db_path)
            if args.action == "register":
                _print_json(
                    mb.register_worker(args.name, group_name=args.group, state=args.state, detail=args.detail)
                )
            elif args.action == "set-state":
                _print_json(mb.set_worker_state(args.name, args.state, detail=args.detail))
            elif args.action == "post":
                _print_json(mb.post(args.sender, args.body, recipient=args.recipient))
            elif args.action == "read":
                msgs = mb.read(
                    recipient=args.recipient or (args.name or None),
                    group_name=args.group if args.group != "workers" else None,
                    since_id=args.since_id,
                )
                _print_json({"messages": msgs})
            elif args.action == "list-workers":
                _print_json({"workers": mb.list_workers()})
            elif args.action == "check-stall":
                _print_json({"stalled": mb.detect_stalls(timeout_seconds=args.timeout)})
            return 0

        if args.command == "worktree":
            ws_path = Path(ws)
            if args.action == "analyze":
                _print_json(
                    worktree.analyze_dependencies(ws_path, args.files, fan_in_threshold=args.fan_in)
                )
            elif args.action == "lock":
                assignments = json.loads(args.assignments_json)
                active_run = ledger.load_active_run(ws)
                if active_run:
                    _print_json(active_run.set_worker_assignments(assignments, args.shared_base))
                else:
                    _print_json(worktree.write_parallel_lock(ws_path, assignments, shared_base=args.shared_base))
            elif args.action == "create":
                active_run = ledger.load_active_run(ws)
                res = worktree.create_worktree(
                    active_run.workspace_root if active_run else ws_path, args.worker,
                    base_ref=args.base_ref,
                    branch_prefix="orch/" + active_run.run_id if active_run else "orch",
                )
                if active_run is not None:
                    active_run.register_worktree(res["worker_id"], res["path"], res["base_commit"])
                _print_json(res)
            elif args.action == "merge":
                _print_json(_require_ledger(ws).integrate_worker(args.worker))
            elif args.action == "list":
                _print_json({"worktrees": worktree.list_worktrees(ws_path)})
            elif args.action == "remove":
                res = worktree.remove_worktree(ws_path, args.worker, force=args.force)
                active_run = ledger.load_active_run(ws)
                if active_run is not None:
                    active_run.unregister_worktree(res["worker_id"])
                _print_json(res)
            return 0

        if args.command == "teamwork":
            run_ledger = _require_ledger(ws, args.run_id)
            if args.action == "lock-scope":
                _print_json(run_ledger.lock_milestones(json.loads(args.scope_json), args.allow_amend, args.confirm_run_id))
            elif args.action == "gate":
                if args.passed == args.failed:
                    raise teamwork.TeamworkError("Specify exactly one of --passed or --failed.")
                if not args.gate:
                    raise teamwork.TeamworkError("Specify --gate for gate verdict.")
                _print_json(run_ledger.record_milestone_gate(
                    args.milestone, args.gate, bool(args.passed), args.reviewer, args.evidence_ref, args.notes
                ))
            elif args.action == "check-gates":
                _print_json(run_ledger.check_milestone(args.milestone))
            elif args.action == "reopen-review":
                _print_json(run_ledger.reopen_milestone_review(args.milestone))
            elif args.action == "rotate":
                _print_json(run_ledger.rotate_milestone(
                    args.milestone, args.summary, args.completed_steps or [args.milestone],
                    args.remaining_steps, args.modified_files, args.next_milestone,
                ))
            return 0

    except (
        config.ConfigError,
        ledger.LedgerError,
        board.BoardError,
        worktree.WorktreeError,
        teamwork.TeamworkError,
    ) as exc:
        _print_json({"error": type(exc).__name__, "message": str(exc)})
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
