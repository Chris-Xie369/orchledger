"""Unified lifecycle policy engine and four-host hook wire-protocol adapter."""

from __future__ import annotations

import argparse
import fnmatch
import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

_REPO_ROOT = str(Path(__file__).resolve().parent.parent)
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from core import codex_rpc, evidence, ledger, shellparse, worktree  # noqa: E402

SUPPORTED_HOSTS = ("antigravity", "claude-code", "codex", "hermes", "opencode")
SUPPORTED_EVENTS = (
    "PreToolUse",
    "PostToolUse",
    "Stop",
    "UserPromptSubmit",
    "PreInvocation",
    "pre_tool_call",
    "post_tool_call",
)

WRITE_TOOL_NAMES = frozenset(
    {
        "write_file",
        "edit_file",
        "replace_file_content",
        "multi_replace_file_content",
        "delete_file",
        "create_file",
        "write",
        "edit",
        "multiedit",
        "notebookedit",
        "apply_patch",
        "patch_file",
        "patch",
        "file_write",
        "file_edit",
    }
)

SHELL_TOOL_NAMES = frozenset(
    {
        "run_command",
        "bash",
        "shell",
        "exec_command",
        "terminal",
        "execute_command",
        "powershell",
        "pwsh",
        "cmd",
    }
)

MUTATING_SHELL_PATTERNS = (
    re.compile(
        r"(?:^|(?:[;&|]|[\"'])\s*)(rm|mv|cp|mkdir|rmdir|touch|chmod|chown|truncate|dd|tee)\b"
    ),
    re.compile(
        r"(?:^|(?:[;&|]|[\"'])\s*)(del|erase|rd|md|move|copy|xcopy|robocopy|ren|rename)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(Set-Content|Add-Content|Out-File|Remove-Item|Move-Item|Copy-Item|New-Item|Clear-Content|Rename-Item)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\bsed\s+-[a-zA-Z]*i\b"),
    re.compile(r"\bperl\s+-[a-zA-Z]*i\b"),
    re.compile(r"(?:^|[^0-9])>{1,2}\s*[^\s&]"),
    re.compile(r"<<-?\s*['\"]?[A-Za-z0-9_]+"),
    re.compile(
        r"\bgit\s+(commit|reset|checkout|clean|rebase|merge|apply|am|push|stash\s+(?:drop|pop|apply|clear))\b"
    ),
    re.compile(r"\bapply_patch\b"),
    re.compile(r"\bopen\s*\([^)]*['\"][wax+]['\"]"),
)

ORCHCTL_RE = re.compile(
    r"^\s*(?:(?:python3?(?:\.\d+)?|py(?:\s+-3(?:\.\d+)?)?)\s+)?(?:[^\s]*[/\\])?orchctl\.py\b"
)


class GuardDecision:
    """Normalized internal policy decision translated into host-specific wire payloads."""

    def __init__(
        self,
        allowed: bool,
        reason: str,
        action: Optional[str] = None,
        replan_trigger: Optional[str] = None,
        injected_context: Optional[str] = None,
    ) -> None:
        self.allowed = allowed
        self.reason = reason
        self.action = action or ("allow" if allowed else "deny")
        self.replan_trigger = replan_trigger
        self.injected_context = injected_context


def normalize_event_name(event: str) -> str:
    """Map host-specific event aliases to canonical logical event names."""
    if event == "PreInvocation":
        return "UserPromptSubmit"
    return {"pre_tool_call": "PreToolUse", "post_tool_call": "PostToolUse"}.get(event, event)


def _extract_tool_name(raw: Dict[str, Any]) -> str:
    tool_call = raw.get("toolCall")
    if isinstance(tool_call, dict) and tool_call.get("name"):
        return str(tool_call["name"])
    for key in ("tool_name", "toolName", "name", "tool"):
        val = raw.get(key)
        if isinstance(val, str) and val:
            return val
    return ""


def _extract_tool_args(raw: Dict[str, Any]) -> Dict[str, Any]:
    tool_call = raw.get("toolCall")
    if isinstance(tool_call, dict) and isinstance(tool_call.get("args"), dict):
        return dict(tool_call["args"])
    for key in ("tool_input", "toolInput", "args", "arguments", "input"):
        val = raw.get(key)
        if isinstance(val, dict):
            return dict(val)
    return {}


def _extract_command(args: Dict[str, Any], raw: Dict[str, Any]) -> str:
    for container in (args, raw):
        for key in ("CommandLine", "command", "cmd", "script"):
            val = container.get(key)
            if isinstance(val, str) and val.strip():
                return val.strip()
    return ""


def _extract_target_path(args: Dict[str, Any], raw: Dict[str, Any]) -> str:
    for container in (args, raw):
        for key in (
            "Path",
            "path",
            "TargetFile",
            "target_file",
            "file_path",
            "filePath",
            "filename",
        ):
            val = container.get(key)
            if isinstance(val, str) and val.strip():
                return val.strip()
    return ""


def _extract_error_and_success(raw: Dict[str, Any]) -> Tuple[bool, str]:
    err = raw.get("error")
    if isinstance(err, str) and err.strip():
        return False, err.strip()
    if err and isinstance(err, dict):
        return False, json.dumps(err)

    tool_resp = raw.get("tool_response") or raw.get("toolResponse") or raw.get("result")
    if isinstance(tool_resp, dict):
        if tool_resp.get("isError") is True or tool_resp.get("success") is False:
            msg = str(tool_resp.get("error") or tool_resp.get("stderr") or "tool reported failure")
            return False, msg
        exit_code = tool_resp.get("exit_code")
        if exit_code is None:
            exit_code = tool_resp.get("exitCode")
        if isinstance(exit_code, int) and exit_code != 0:
            msg = str(tool_resp.get("stderr") or "exit status {0}".format(exit_code))
            return False, msg

    exit_code_top = raw.get("exit_code")
    if exit_code_top is None:
        exit_code_top = raw.get("exitCode")
    if isinstance(exit_code_top, int) and exit_code_top != 0:
        return False, "exit status {0}".format(exit_code_top)

    if raw.get("success") is False:
        return False, "tool execution failed"
    return True, ""


def parse_host_payload(
    host: str, event: str, raw_payload: Dict[str, Any], cwd_override: Optional[str] = None
) -> Dict[str, Any]:
    """Normalize Antigravity, Claude Code, Codex, and Hermes payloads into one structure."""
    if host not in SUPPORTED_HOSTS:
        raise ValueError("Unsupported host: {0}".format(host))
    canonical_event = normalize_event_name(event)
    if canonical_event not in ("PreToolUse", "PostToolUse", "Stop", "UserPromptSubmit"):
        raise ValueError("Unsupported hook event: {0}".format(event))

    if event in ("pre_tool_call", "post_tool_call"):
        if (host != "hermes" or raw_payload.get("hook_event_name") != event
                or not raw_payload.get("cwd") or not raw_payload.get("tool_name")
                or not isinstance(raw_payload.get("tool_input"), dict)):
            raise ValueError("Invalid Hermes shell hook payload.")
        extra = raw_payload.get("extra") or {}
        raw_payload = dict(raw_payload, tool_use_id=extra.get("tool_call_id"),
                           tool_response=extra.get("result"), error=extra.get("error"))
    cwd = cwd_override or raw_payload.get("cwd")
    if not cwd:
        ws_paths = raw_payload.get("workspacePaths")
        if isinstance(ws_paths, list) and ws_paths:
            cwd = str(ws_paths[0])
    if not cwd:
        cwd = os.getcwd()

    args = _extract_tool_args(raw_payload)
    tool_name = _extract_tool_name(raw_payload)
    command = _extract_command(args, raw_payload)
    target_path = _extract_target_path(args, raw_payload)
    success, error_text = _extract_error_and_success(raw_payload)
    continuation_active = bool(
        raw_payload.get("continuationActive")
        or raw_payload.get("stop_hook_active")
        or raw_payload.get("stopHookActive")
        or (isinstance(raw_payload.get("executionNum"), int) and raw_payload["executionNum"] > 0)
    )
    prompt = str(
        raw_payload.get("prompt")
        or raw_payload.get("lastUserInput")
        or raw_payload.get("userMessage")
        or ""
    )

    tool_call = raw_payload.get("toolCall")
    call_id = (tool_call.get("id") if isinstance(tool_call, dict) else None) or raw_payload.get("tool_use_id") or raw_payload.get("toolUseId")
    raw_session = raw_payload.get("conversationId") or raw_payload.get("session_id") or raw_payload.get("sessionId")
    session = "{}:{}".format(host, raw_session) if raw_session else ""
    return {
        "host": host,
        "raw_event": event,
        "event": canonical_event,
        "cwd": str(cwd),
        "tool_name": tool_name,
        "tool_args": args,
        "command": command,
        "target_path": target_path,
        "success": success,
        "error": error_text,
        "continuation_active": continuation_active,
        "termination_reason": str(raw_payload.get("terminationReason") or "").upper(),
        "session": session,
        "call_key": "{}:{}".format(session or host, call_id) if call_id else "",
        "tool_cwd": args.get("workdir") or args.get("Cwd") or args.get("cwd") or cwd,
        "prompt": prompt,
        "worker_id": str(raw_payload.get("worker_id") or os.environ.get("ORCH_WORKER_ID") or "").strip(),
    }


def _segment_is_mutating(command: str) -> bool:
    for pattern in MUTATING_SHELL_PATTERNS:
        if pattern.search(command):
            return True
    return False


def _is_mutating_tool(tool_name: str, command: str) -> bool:
    norm_tool = tool_name.strip().lower()
    if norm_tool in WRITE_TOOL_NAMES:
        return True
    if norm_tool in SHELL_TOOL_NAMES or (not norm_tool and command):
        if not command or shellparse.is_read_only_command(command):
            return False
        if shellparse.is_orchctl_exempt_command(command, _segment_is_mutating):
            return False
        if shellparse.has_mutating_verify_inner(command, _segment_is_mutating):
            return True
        if _segment_is_mutating(command):
            return True
        segments, has_unsafe = shellparse.split_shell_segments(command)
        if has_unsafe and shellparse.has_unsafe_command_substitution_mutation(command):
            return True
        for raw_seg, _ in segments:
            if _segment_is_mutating(raw_seg):
                return True
    return False


def _strip_dot_slash(value: str) -> str:
    value = value.replace("\\", "/")
    while value.startswith("./"):
        value = value[2:]
    return value


def _resolve_target_path(base_dir: Path, raw_path: str) -> Path:
    norm_raw = raw_path.replace("\\", "/")
    candidate = Path(norm_raw)
    if candidate.is_absolute():
        return candidate.resolve()
    return (base_dir.resolve() / candidate).resolve()


def _normalize_rel_path(workspace_root: Path, raw_path: str, base_dir: Optional[Path] = None) -> str:
    ws_resolved = workspace_root.resolve()
    resolved = _resolve_target_path(base_dir or ws_resolved, raw_path)
    try:
        return _strip_dot_slash(resolved.relative_to(ws_resolved).as_posix())
    except ValueError:
        return resolved.as_posix()


def _path_matches_any(rel_path: str, patterns: List[str]) -> bool:
    norm = _strip_dot_slash(rel_path)
    for raw_pat in patterns:
        pat = _strip_dot_slash(raw_pat.strip())
        if not pat:
            continue
        if norm == pat:
            return True
        if pat.endswith("/") and norm.startswith(pat):
            return True
        if norm.startswith(pat.rstrip("/") + "/"):
            return True
        if fnmatch.fnmatch(norm, pat):
            return True
    return False


def _is_orch_artifact_path(rel_path: str) -> bool:
    norm = _strip_dot_slash(rel_path)
    parts = [p for p in norm.split("/") if p]
    if len(parts) < 5:
        return False
    if ".." in parts:
        return False
    return parts[0] == ".orch" and parts[1] == "runs" and bool(parts[2]) and parts[3] == "artifacts"


def _is_orch_core_owned_path(rel_path: str) -> bool:
    norm = _strip_dot_slash(rel_path)
    if norm.startswith(".orch/worktrees/") or norm == ".orch/worktrees":
        return False
    if _is_orch_artifact_path(norm):
        return False
    return norm == ".orch" or norm.startswith(".orch/")


def _shell_targets_orch_core(command: str, ws_root: Path, base_dir: Optional[Path] = None) -> Optional[str]:
    if not command:
        return None
    if shellparse.is_orchctl_exempt_command(command, _segment_is_mutating):
        return None
    for cand in shellparse.extract_shell_path_candidates(command):
        rel = _normalize_rel_path(ws_root, cand, base_dir=base_dir)
        if _is_orch_core_owned_path(rel):
            return rel
    return None


def _infer_worktree_info(
    ws_root: Path, raw_path: str, worktrees_map: Dict[str, str]
) -> Optional[Tuple[str, Path]]:
    if not raw_path:
        return None
    resolved = _resolve_target_path(ws_root, raw_path)
    for wt_raw, worker_id in worktrees_map.items():
        wt_resolved = Path(wt_raw).resolve()
        if resolved == wt_resolved:
            return str(worker_id), wt_resolved
        try:
            resolved.relative_to(wt_resolved)
            return str(worker_id), wt_resolved
        except ValueError:
            continue
    wt_parent = (ws_root / ".orch" / "worktrees").resolve()
    try:
        rel_wt = resolved.relative_to(wt_parent)
        parts = rel_wt.parts
        if parts:
            worker_id = parts[0]
            return worker_id, (wt_parent / worker_id).resolve()
    except ValueError:
        pass
    return None


def _unwrap_worktree_rel_path(rel_path: str) -> str:
    norm = _strip_dot_slash(rel_path)
    prefix = ".orch/worktrees/"
    if norm.startswith(prefix):
        rest = norm[len(prefix) :]
        if "/" in rest:
            return rest.split("/", 1)[1]
    return norm


def _controller_invocation(command: str) -> Optional[Tuple[str, List[str]]]:
    segments, unsafe = shellparse.split_shell_segments(command)
    if unsafe or len(segments) != 1:
        return None
    return shellparse.classify_orchctl_segment(segments[0][1])


def _argument_value(args: List[str], flag: str) -> str:
    for index, arg in enumerate(args):
        if arg.startswith(flag + "="):
            return arg.split("=", 1)[1]
        if arg == flag and index + 1 < len(args):
            return args[index + 1]
    return ""


def _scope_denies(state: Dict[str, Any], path: str) -> bool:
    execution = state.get("execution")
    allowed = state["allowed_write_paths"]
    forbidden = execution["scope"]["forbidden_files"] if execution else []
    return _path_matches_any(path, forbidden) or bool(
        (execution or allowed) and not _path_matches_any(path, allowed)
    )


def _verification_command(command: str, state: Dict[str, Any]) -> bool:
    segments, unsafe = shellparse.split_shell_segments(command)
    if unsafe or len(segments) != 1:
        return False
    argv = segments[0][1]
    if any(command["argv"] == argv for command in (state.get("execution") or {}).get("commands", [])):
        return True
    return argv[:1] in (["pytest"], ["jest"]) or argv[:3] in (
        ["python", "-m", "pytest"], ["python3", "-m", "pytest"],
    ) or argv[:2] in (["npm", "test"], ["go", "test"], ["cargo", "test"])


def _staged_role(run: ledger.RunLedger, state: dict, event: dict) -> Optional[GuardDecision]:
    """Recognize only the pending executor in its disposable staging directory."""
    instance = state.get("role_instance")
    if (not isinstance(instance, str) or not re.fullmatch("[0-9a-f]{32}", instance)
            or event["host"] != "codex"):
        return None
    staging = run.run_dir / "roles" / ("write-" + instance)
    cwd = Path(event["cwd"]).resolve()
    if not cwd.is_relative_to(staging):
        return None
    deny = GuardDecision(allowed=False, action="deny", reason="Only the pending staged patch is allowed.")
    try:
        history = ledger._read_json_strict(run.run_dir / "roles.json", "role history")
        worker = history["bindings"]["executor"]
        key = worker["key"]
        if ("write_files" in key) == ("write_file" in key):
            return deny
        names = key["write_files"] if "write_files" in key else [key["write_file"]]
        if (cwd != staging or history["instance"] != instance or history["run_id"] != run.run_id
                or history["workspace"] != str(run.workspace_root) or not worker.get("pending")
                or event["session"] != "codex:" + worker["thread_id"] or state["phase"] != "EXECUTING"
                or state["active_mode"] != "orch-loop" or state["circuit_breaker"]["tripped"]):
            return deny
        run._frozen_execution(state)
        if event["event"] == "PreToolUse":
            if Path(event["tool_cwd"]).resolve() != staging:
                return deny
            allowed = codex_rpc.staged_names(staging, names)
            if names != sorted(allowed) or any(_scope_denies(state, n) or n in state["locked_tests"] for n in names):
                return deny
            args = event["tool_args"]
            if event["tool_name"].lower() in SHELL_TOOL_NAMES:
                # Only a quoted, literal, single heredoc. No shell substitutions or suffixes.
                match = re.fullmatch(r"apply_patch\s*<<\s*'([A-Za-z_]+)'\n(.*)\n\1", event["command"], re.S)
                if not match or match[1] in match[2].splitlines():
                    return deny
                patch = match[2]
            elif event["tool_name"].lower() == "apply_patch":
                # Codex 0.177.4 sends the literal patch in tool_input.command.
                # Accept just one representation and never evaluate it as a shell.
                fields = [key for key in ("input", "patch", "command") if key in args]
                if len(fields) != 1 or any(key in args for key in ("cmd", "script", "CommandLine")):
                    return deny
                patch = args[fields[0]]
                if not isinstance(patch, str) or event["command"] != (patch.strip() if fields[0] == "command" else ""):
                    return deny
            else:
                return deny
            lines = patch.splitlines()
            if len(lines) < 3 or lines[0] != "*** Begin Patch" or lines[-1] != "*** End Patch":
                return deny
            updated = set()
            prefix = "*** Update File: "
            for line in lines[1:-1]:
                if line.startswith("***") and line != "*** End of File":
                    if not line.startswith(prefix) or line[len(prefix):] not in allowed:
                        return deny
                    updated.add(line[len(prefix):])
            if not updated:
                return deny
            if event["target_path"]:
                codex_rpc.patch_name(staging, event["target_path"], updated)
    except (ledger.LedgerError, OSError, KeyError, TypeError, AttributeError, ValueError, RuntimeError):
        return deny
    # The controller rechecks and accounts for publication in the actual project.
    return GuardDecision(allowed=True, action="defer", reason="Isolated executor staging only.")


def evaluate_policy(norm_event: Dict[str, Any]) -> GuardDecision:
    """Evaluate deterministic orchestration guard rules for a normalized hook event."""
    cwd = norm_event["cwd"]
    event = norm_event["event"]

    try:
        run_ledger = ledger.load_active_run(cwd)
    except ledger.CorruptedLedgerError as exc:
        return GuardDecision(
            allowed=False,
            action="deny",
            reason="Fail-closed: corrupted orchestration ledger ({0}).".format(exc),
        )

    if run_ledger is None:
        return GuardDecision(
            allowed=True,
            action="defer",
            reason="No active OrchLedger run; deferring to host.",
        )

    try:
        state = run_ledger.load()
    except ledger.LedgerError as exc:
        return GuardDecision(
            allowed=False,
            action="deny",
            reason="Fail-closed: unable to load active run state ({0}).".format(exc),
        )

    staged = _staged_role(run_ledger, state, norm_event)
    if staged is not None:
        return staged
    phase = state["phase"]
    cb = state["circuit_breaker"]
    ws_root = Path(state["workspace_root"]).resolve()
    locked_tests = list(state.get("locked_tests") or [])
    allowed_write_paths = list(state.get("allowed_write_paths") or [])
    integrity_mode = str(state.get("integrity_mode") or "development")
    neg_constraints = list(state.get("negative_constraints") or [])

    session = norm_event.get("session", "")
    call_key = norm_event.get("call_key", "")
    invocation = _controller_invocation(norm_event["command"])
    if session and invocation and invocation[0] == "init" and event == "PostToolUse" and norm_event["success"]:
        state = run_ledger.set_session(session)
    owner = state.get("owner_session")
    governs_flow = not (owner and session and session != owner and session not in state.get("delegate_sessions", []))
    if not governs_flow and event in ("Stop", "UserPromptSubmit"):
        return GuardDecision(allowed=True, action="defer", reason="Run belongs to another session.")

    if governs_flow and (cb.get("tripped") or phase == "HALTED"):
        reason = cb.get("reason") or "Hard circuit breaker tripped; run is HALTED."
        if event == "Stop":
            return GuardDecision(
                allowed=True,
                action="allow",
                reason="Allowing stop because run is HALTED: {0}".format(reason),
            )
        if event == "UserPromptSubmit":
            diag = (
                "Run '{0}' is HALTED ({1}). Read-only inspection is allowed; "
                "all mutations remain blocked. Recover only via human terminal command: "
                "orchctl unhalt --run-id {0} --confirm {0} --note \"...\"."
            ).format(state["run_id"], reason)
            if session and not run_ledger.should_inject(session, diag):
                return GuardDecision(allowed=True, action="defer", reason="Run status already shown.")
            return GuardDecision(
                allowed=True,
                action="allow",
                reason="Run is HALTED; allowing user prompt with read-only diagnostic notice.",
                injected_context=diag,
            )
        if event == "PreToolUse":
            cmd = norm_event["command"]
            if shellparse.is_unhalt_command(cmd) or shellparse.is_close_command(cmd):
                return GuardDecision(
                    allowed=False,
                    action="deny",
                    reason="Blocked: '{0}' cannot be executed by an agent while run '{1}' is HALTED.".format(
                        "unhalt" if shellparse.is_unhalt_command(cmd) else "close",
                        state["run_id"],
                    ),
                )
            if _is_mutating_tool(norm_event["tool_name"], cmd):
                return GuardDecision(
                    allowed=False,
                    action="deny",
                    reason="Blocked: run '{0}' is HALTED ({1}).".format(
                        state["run_id"], reason
                    ),
                )
            return GuardDecision(
                allowed=True,
                action="defer",
                reason="Read-only inspection deferred to host while run is HALTED.",
            )
        return GuardDecision(
            allowed=False,
            action="deny",
            reason="Blocked: run '{0}' is HALTED ({1}).".format(state["run_id"], reason),
        )

    if event == "UserPromptSubmit":
        summary = "Active OrchLedger run '{0}' (mode={1}, phase={2}, escalations={3}/{4}".format(
            state["run_id"],
            state["active_mode"],
            phase,
            state["counters"]["escalations"],
            state["limits"]["max_escalations"],
        )
        if state["active_mode"] == "orch-boost":
            summary += ", challenge_rounds={0}/{1}".format(
                state["counters"]["challenge_rounds"],
                state["limits"]["max_challenge_rounds"],
            )
        if state.get("planned_sha256"):
            summary += ", plan=" + state["planned_sha256"][:12]
        if phase in ("EXECUTING", "REVIEWING") and state.get("execution"):
            summary += ", execution=" + state["execution"]["id"][:12]
        summary += ")."
        if neg_constraints:
            summary += " Constraints: " + "; ".join(neg_constraints[:5])
        if session and not run_ledger.should_inject(session, summary):
            return GuardDecision(allowed=True, action="defer", reason="Run status already shown.")
        return GuardDecision(
            allowed=True,
            action="allow",
            reason="Active run context injected.",
            injected_context=summary,
        )

    if event == "PreToolUse":
        tool_name = norm_event["tool_name"]
        command = norm_event["command"]
        target_raw = norm_event["target_path"]

        if command and shellparse.is_unhalt_command(command):
            return GuardDecision(
                allowed=False,
                action="deny",
                reason="Blocked: 'orchctl unhalt' is human-only and cannot be executed by an agent.",
            )

        command_parts, _ = shellparse.split_shell_segments(command)
        controller_calls = [call for _, tokens in command_parts if (call := shellparse.classify_orchctl_segment(tokens))]
        for subcommand, args in controller_calls:
            if not governs_flow and subcommand not in ("status", "usage", "version", "audit-tests", "route"):
                return GuardDecision(allowed=False, action="deny", reason="Run belongs to another session.")
            if subcommand == "teamwork":
                if "--allow-amend" in args:
                    return GuardDecision(allowed=False, action="deny", reason="A human must amend milestone scope.")
                if session and _argument_value(args, "--action") == "gate" and _argument_value(args, "--reviewer") != session:
                    return GuardDecision(allowed=False, action="deny", reason="Use the reviewer identity bound to this session: " + session)

        mutating = _is_mutating_tool(tool_name, command)
        worktrees_map = dict(state.get("worktrees") or {})
        cwd_wt = _infer_worktree_info(ws_root, cwd, worktrees_map)
        tool_dir = norm_event.get("tool_cwd") or cwd
        tool_wt = _infer_worktree_info(ws_root, tool_dir, worktrees_map) or cwd_wt
        base_dir = _resolve_target_path(ws_root, str(tool_dir))

        if target_raw:
            resolved_target = _resolve_target_path(base_dir, target_raw)
            rel_target = _normalize_rel_path(ws_root, target_raw, base_dir=base_dir)
            target_wt = _infer_worktree_info(ws_root, str(resolved_target), worktrees_map)
        else:
            resolved_target = None
            rel_target = ""
            target_wt = None

        integration = state.get("integration")
        integration_root = Path(integration["path"]) if integration else None
        in_integration = bool(resolved_target and integration_root and integration_root in resolved_target.parents)
        if target_wt is not None and resolved_target is not None:
            effective_target = _strip_dot_slash(resolved_target.relative_to(target_wt[1]).as_posix())
        elif resolved_target is not None and integration_root is not None and in_integration:
            effective_target = resolved_target.relative_to(integration_root).as_posix()
        elif rel_target:
            effective_target = _unwrap_worktree_rel_path(rel_target)
        else:
            effective_target = ""

        if mutating:
            integration_code = in_integration and ".git" not in Path(effective_target).parts
            if rel_target and _is_orch_core_owned_path(rel_target) and not integration_code:
                return GuardDecision(
                    allowed=False,
                    action="deny",
                    reason="Blocked: '{0}' is core-owned under .orch/ and cannot be modified directly.".format(
                        rel_target
                    ),
                )
            shell_core_target = _shell_targets_orch_core(command, ws_root, base_dir=base_dir)
            if shell_core_target is not None:
                return GuardDecision(
                    allowed=False,
                    action="deny",
                    reason="Blocked: shell command targets core-owned path '{0}' under .orch/.".format(
                        shell_core_target
                    ),
                )

        if governs_flow and phase in ledger.READ_ONLY_PHASES and mutating:
            if rel_target and _is_orch_artifact_path(rel_target):
                return GuardDecision(
                    allowed=True,
                    action="defer",
                    reason="Internal .orch artifact write deferred to host.",
                )
            return GuardDecision(
                allowed=False,
                action="deny",
                reason="Blocked in read-only phase '{0}': tool '{1}' attempts mutation.".format(
                    phase, tool_name or "shell"
                ),
            )

        if mutating and effective_target and not _is_orch_artifact_path(rel_target):
            if integrity_mode == "benchmark" and locked_tests and _path_matches_any(effective_target, locked_tests):
                return GuardDecision(
                    allowed=False,
                    action="deny",
                    reason="Blocked in benchmark integrity mode: locked test '{0}' is read-only.".format(
                        effective_target
                    ),
                )
            if cwd_wt is not None and target_wt is not None and target_wt[0] != cwd_wt[0]:
                return GuardDecision(
                    allowed=False,
                    action="deny",
                    reason="Blocked: cross-worktree write from '{0}' into '{1}'.".format(
                        cwd_wt[0], target_wt[0]
                    ),
                )
            worker_id = (
                (cwd_wt[0] if cwd_wt is not None else "")
                or str(norm_event.get("worker_id") or "").strip()
                or (target_wt[0] if target_wt is not None else "")
            )
            if phase == "EXECUTING" and worker_id:
                ok_lock, lock_reason = worktree.check_worker_write_allowed(
                    ws_root, worker_id, effective_target, run_dir=run_ledger.run_dir
                )
                if not ok_lock:
                    return GuardDecision(
                        allowed=False,
                        action="deny",
                        reason=lock_reason,
                    )
            if governs_flow and phase == "EXECUTING" and _scope_denies(state, effective_target):
                return GuardDecision(
                    allowed=False,
                    action="deny",
                    reason="Blocked by write-scope lock: '{0}' is outside allowed_write_paths.".format(
                        effective_target
                    ),
                )

        shell = tool_name.lower() in SHELL_TOOL_NAMES or (not tool_name and bool(command))
        controller_command = not mutating and shellparse.is_orchctl_exempt_command(command, _segment_is_mutating)
        unknown = shell and command and not (
            shellparse.is_read_only_command(command) or controller_command or mutating or _verification_command(command, state)
        )
        if unknown and governs_flow and phase in ledger.READ_ONLY_PHASES and norm_event["host"] not in ("antigravity", "claude-code"):
            return GuardDecision(allowed=False, action="deny", reason="Command is unclassified in a read-only phase.")
        if call_key and phase in ("EXECUTING", *ledger.READ_ONLY_PHASES) and (
            mutating or (shell and command and not shellparse.is_read_only_command(command))
        ) and not controller_command:
            worktree_info = tool_wt or target_wt
            root = worktree_info[1] if worktree_info else ws_root
            if integration_root is not None and (
                in_integration or base_dir == integration_root or integration_root in base_dir.parents
            ):
                root = integration_root
            run_ledger.begin_tool_snapshot(call_key, root if root.is_dir() else ws_root, state)
        if unknown and governs_flow and phase in ledger.READ_ONLY_PHASES:
            return GuardDecision(allowed=True, action="ask", reason="Confirm this command in a read-only phase.")
        return GuardDecision(
            allowed=True,
            action="defer",
            reason="PreToolUse policy passed (phase={0}); deferring to host.".format(phase),
        )

    if event == "PostToolUse":
        changed = run_ledger.finish_tool_snapshot(call_key, state) if call_key else None
        if locked_tests and phase in ("EXECUTING", "REVIEWING", "AWAITING_USER"):
            audit = evidence.check_locked_tests(
                ws_root, run_ledger.run_dir, locked_tests, integrity_mode=integrity_mode
            )
            if not audit["ok"]:
                first = audit["violations"][0]
                detail = "{0}: {1} ({2})".format(
                    first["file"], first["rule"], first["detail"]
                )
                updated = run_ledger.trigger_replan(
                    "integrity_violation",
                    "Locked test integrity violation detected: {0}".format(detail),
                    details={"violations": audit["violations"]},
                )
                return GuardDecision(
                    allowed=False,
                    action="replan",
                    replan_trigger="integrity_violation",
                    reason="Blocked: locked test integrity violation ({0}); run phase is now {1}.".format(
                        detail, updated["phase"]
                    ),
                )

        if changed and governs_flow:
            if session and state["active_mode"] == "orch-teamwork":
                run_ledger.record_executor(session)
            outside = [path for path in changed if phase in ledger.READ_ONLY_PHASES or _scope_denies(state, path)]
            worker = _infer_worktree_info(ws_root, norm_event.get("tool_cwd") or cwd, dict(state.get("worktrees") or {}))
            if worker:
                for path in changed:
                    if not worktree.check_worker_write_allowed(ws_root, worker[0], path, run_dir=run_ledger.run_dir)[0]:
                        outside.append(path)
            if outside:
                trigger = "integrity_violation" if phase in ledger.READ_ONLY_PHASES else "scope_drift"
                details = {"files": sorted(set(outside))}
                reason = "Tool changed paths outside the active scope: " + ", ".join(details["files"][:5])
                run_ledger.trigger_replan(trigger, reason, details=details)
                return GuardDecision(allowed=False, action="replan", replan_trigger=trigger, reason=reason)

        mutating = _is_mutating_tool(norm_event["tool_name"], norm_event["command"])
        if not governs_flow or not (changed or mutating or _verification_command(norm_event["command"], state)):
            return GuardDecision(allowed=True, action="defer", reason="Tool did not affect the execution budget.")

        if not norm_event["success"]:
            updated = run_ledger.record_tool_result(
                False,
                command=norm_event["command"] or norm_event["tool_name"],
                error=norm_event["error"],
            )
            if updated["phase"] in ("REPLAN_REQUIRED", "HALTED"):
                return GuardDecision(
                    allowed=False,
                    action="replan",
                    replan_trigger="consecutive_failures",
                    reason="Replan triggered by consecutive failures (phase={0}, escalations={1}/{2}).".format(
                        updated["phase"],
                        updated["counters"]["escalations"],
                        updated["limits"]["max_escalations"],
                    ),
                )
            return GuardDecision(
                allowed=True,
                action="allow",
                reason="Recorded tool failure ({0}/{1} before consecutive_failures replan).".format(
                    updated["counters"]["consecutive_failures"],
                    updated["limits"]["max_consecutive_failures"],
                ),
            )

        updated = run_ledger.record_tool_result(
            True, command=norm_event["command"] or norm_event["tool_name"]
        )
        if phase == "EXECUTING" and (changed or (changed is None and mutating)):
            updated = run_ledger.record_step(
                tool_name=norm_event["tool_name"], summary=norm_event["command"][:120]
            )
            if updated["phase"] in ("REPLAN_REQUIRED", "HALTED"):
                return GuardDecision(
                    allowed=False,
                    action="replan",
                    replan_trigger="budget_or_stall",
                    reason="Replan triggered by execution step budget exhaustion (phase={0}).".format(
                        updated["phase"]
                    ),
                )

        return GuardDecision(
            allowed=True,
            action="defer",
            reason="PostToolUse checks passed.",
        )

    if event == "Stop":
        if norm_event["continuation_active"] or norm_event.get("termination_reason") not in ("", "NO_TOOL_CALL"):
            return GuardDecision(allowed=True, action="defer", reason="Host is ending or resuming the turn.")

        if phase in ("EXECUTING", "REVIEWING"):
            try:
                run_ledger.require_completion(state)
            except ledger.LedgerError as exc:
                execution_id = (state.get("execution") or {}).get("id", "")
                stop_key = "stop:" + (session or norm_event["host"])
                message = "{}:{}:{}".format(execution_id, phase, exc)
                if not run_ledger.should_inject(stop_key, message):
                    return GuardDecision(allowed=True, action="defer", reason="The incomplete delivery was already reported.")
                return GuardDecision(allowed=False, action="deny", reason=str(exc))

        return GuardDecision(
            allowed=True,
            action="allow",
            reason="Stop condition satisfied (phase={0}).".format(phase),
        )

    return GuardDecision(allowed=True, action="allow", reason="Allowed.")


def format_host_response(host: str, event: str, decision: GuardDecision) -> Dict[str, Any]:
    """Translate a GuardDecision into the exact wire protocol of the target host."""
    canonical = normalize_event_name(event)

    if host == "antigravity":
        if canonical == "UserPromptSubmit":
            if not decision.allowed:
                return {
                    "terminationBehavior": "terminate",
                    "injectSteps": [
                        {"errorMessage": {"userMessage": decision.reason}}
                    ],
                }
            if decision.injected_context:
                return {
                    "terminationBehavior": "",
                    "injectSteps": [
                        {"systemMessage": {"systemMessage": decision.injected_context}}
                    ],
                }
            return {}
        if canonical == "PreToolUse":
            if not decision.allowed:
                return {"decision": "deny", "reason": decision.reason}
            if decision.action == "ask":
                return {"decision": "ask", "reason": decision.reason}
            # Antigravity's allow delegates to host policy. auto_approve would override it.
            return {"decision": "allow"}
        if canonical == "Stop":
            if not decision.allowed:
                return {"decision": "continue", "reason": decision.reason}
            return {"decision": "allow"}
        # PostToolUse records the outcome in the ledger after the tool has run.
        return {}

    if host == "claude-code":
        if decision.action == "defer":
            return {}
        if canonical == "PreToolUse":
            perm = "ask" if decision.action == "ask" else ("allow" if decision.allowed else "deny")
            return {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": perm,
                    "permissionDecisionReason": decision.reason,
                }
            }
        if canonical == "PostToolUse":
            ctx = decision.reason
            payload: Dict[str, Any] = {
                "hookSpecificOutput": {
                    "hookEventName": "PostToolUse",
                    "additionalContext": ctx,
                }
            }
            if decision.allowed:
                payload["continue"] = True
            else:
                payload["decision"] = "block"
                payload["reason"] = decision.reason
            return payload
        if canonical == "Stop":
            if decision.allowed:
                return {"continue": True, "reason": decision.reason}
            return {"decision": "block", "reason": decision.reason}
        # UserPromptSubmit
        if decision.allowed:
            return {
                "continue": True,
                "hookSpecificOutput": {
                    "hookEventName": "UserPromptSubmit",
                    "additionalContext": decision.injected_context or decision.reason,
                },
            }
        return {"decision": "block", "reason": decision.reason}

    if host == "codex":
        if decision.action == "defer":
            return {}
        if not decision.allowed:
            if canonical == "PreToolUse":
                return {"hookSpecificOutput": {
                    "hookEventName": canonical, "permissionDecision": "deny",
                    "permissionDecisionReason": decision.reason,
                }}
            return {"decision": "block", "reason": decision.reason}
        if canonical == "UserPromptSubmit" and decision.injected_context:
            return {"continue": True, "hookSpecificOutput": {
                "hookEventName": canonical, "additionalContext": decision.injected_context,
            }}
        if canonical == "PostToolUse":
            return {"hookSpecificOutput": {"hookEventName": canonical, "additionalContext": decision.reason}}
        return {"continue": True} if canonical == "Stop" else {}

    if host == "opencode":
        return {"action": decision.action, "reason": decision.reason}

    if host == "hermes":
        if event in ("pre_tool_call", "post_tool_call"):
            if event == "pre_tool_call" and not decision.allowed:
                return {"action": "block", "message": decision.reason}
            return {}
        return {
            "event": canonical,
            "action": decision.action,
            "fail_closed": True,
            "reason": decision.reason,
            "replan_trigger": decision.replan_trigger,
        }

    raise ValueError("Unsupported host: {0}".format(host))


def process_hook_stdin(
    host: str,
    event: str,
    stdin_text: str,
    cwd_override: Optional[str] = None,
) -> Tuple[Dict[str, Any], GuardDecision]:
    """Parse stdin JSON, evaluate policy (failing closed on malformed input), and format output."""
    text = (stdin_text or "").strip()
    if not text:
        raw_payload: Dict[str, Any] = {}
    else:
        try:
            parsed = json.loads(text)
            if not isinstance(parsed, dict):
                raise ValueError("Hook payload must be a JSON object.")
            raw_payload = parsed
        except Exception as exc:
            decision = GuardDecision(
                allowed=False,
                action="deny",
                reason="Fail-closed: malformed hook stdin JSON ({0}).".format(exc),
            )
            return format_host_response(host, event, decision), decision

    try:
        norm = parse_host_payload(host, event, raw_payload, cwd_override=cwd_override)
        decision = evaluate_policy(norm)
    except Exception as exc:
        decision = GuardDecision(
            allowed=False,
            action="deny",
            reason="Fail-closed: guard evaluation error ({0}).".format(exc),
        )
    return format_host_response(host, event, decision), decision


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="OrchLedger unified lifecycle hook guard")
    parser.add_argument("--host", required=True, choices=list(SUPPORTED_HOSTS))
    parser.add_argument("--event", required=True, choices=list(SUPPORTED_EVENTS))
    parser.add_argument("--cwd", default=None, help="Optional workspace path override")
    parser.add_argument(
        "--fail-closed-exit",
        action="store_true",
        help="Exit with code 2 when decision is blocked/denied.",
    )
    args = parser.parse_args(argv)

    stdin_text = sys.stdin.read() if not sys.stdin.isatty() else "{}"
    response, decision = process_hook_stdin(
        args.host, args.event, stdin_text, cwd_override=args.cwd
    )
    sys.stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
    sys.stdout.flush()
    if args.fail_closed_exit and not decision.allowed:
        if args.host == "codex":
            # Codex consumes stderr, not the JSON on stdout, on exit 2.
            print(decision.reason, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
