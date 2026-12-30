"""Wire-protocol and policy tests across Antigravity, Claude Code, Codex, and Hermes."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict

import pytest

from conftest import stage_plan
from core import evidence, guard, ledger

REPO_ROOT = Path(__file__).resolve().parent.parent.parent


def _build_raw_payload(host: str, event: str, cwd: Path, **extra: Any) -> Dict[str, Any]:
    tool_name = extra.get("tool_name", "read_file")
    tool_args = extra.get("tool_args", {"Path": "src/app.py"})
    if host == "antigravity":
        payload: Dict[str, Any] = {
            "conversationId": "conv-1",
            "cwd": str(cwd),
            "hookEventName": event,
        }
        if event in ("PreToolUse", "PostToolUse"):
            payload["toolCall"] = {"id": "tc-1", "name": tool_name, "args": tool_args}
        if "error" in extra:
            payload["error"] = extra["error"]
        if event == "PreInvocation":
            payload["lastUserInput"] = extra.get("prompt", "continue")
        if event == "Stop":
            payload["terminationReason"] = "NO_TOOL_CALL"
            payload["continuationActive"] = extra.get("continuation_active", False)
        return payload

    payload = {"cwd": str(cwd), "hook_event_name": event}
    if event in ("PreToolUse", "PostToolUse"):
        payload["tool_name"] = tool_name
        payload["tool_input"] = tool_args
    if "error" in extra:
        payload["error"] = extra["error"]
    if event == "UserPromptSubmit":
        payload["prompt"] = extra.get("prompt", "continue")
    if event == "Stop":
        payload["stop_hook_active"] = extra.get("continuation_active", False)
    return payload


@pytest.mark.parametrize("host", ["antigravity", "claude-code", "codex", "hermes"])
@pytest.mark.parametrize(
    "event", ["PreToolUse", "PostToolUse", "Stop", "UserPromptSubmit"]
)
def test_idle_workspace_defers_and_never_auto_approves(
    tmp_path: Path, host: str, event: str
) -> None:
    raw_event = "PreInvocation" if (host == "antigravity" and event == "UserPromptSubmit") else event
    raw_payload = _build_raw_payload(host, raw_event, tmp_path)
    out, decision = guard.process_hook_stdin(host, raw_event, json.dumps(raw_payload))

    assert decision.allowed is True
    assert decision.action == "defer"
    assert isinstance(out, dict)

    if host == "antigravity":
        expected = {
            "PreToolUse": {"decision": "allow"},
            "PostToolUse": {},
            "PreInvocation": {},
            "Stop": {"decision": "allow"},
        }
        assert out == expected[raw_event]
    elif host in ("claude-code", "codex"):
        assert out == {}
    elif host == "hermes":
        assert out["action"] == "defer"
        assert out["fail_closed"] is True


@pytest.mark.parametrize("host", ["antigravity", "claude-code", "codex", "hermes"])
def test_planning_phase_blocks_mutations_and_allows_reads(tmp_path: Path, host: str) -> None:
    ledger.init_run(str(tmp_path), "orch-loop", run_id="run-plan")

    # Mutating write tool is blocked
    write_payload = _build_raw_payload(
        host,
        "PreToolUse",
        tmp_path,
        tool_name="write_file",
        tool_args={"Path": "src/app.py", "Content": "x"},
    )
    out_write, dec_write = guard.process_hook_stdin(host, "PreToolUse", json.dumps(write_payload))
    assert dec_write.allowed is False
    if host == "antigravity":
        assert out_write["decision"] == "deny"
    elif host == "claude-code":
        assert out_write["hookSpecificOutput"]["permissionDecision"] == "deny"
    elif host == "codex":
        assert out_write["hookSpecificOutput"]["permissionDecision"] == "deny"
    elif host == "hermes":
        assert out_write["action"] == "deny"

    # Mutating shell command is blocked
    bash_payload = _build_raw_payload(
        host,
        "PreToolUse",
        tmp_path,
        tool_name="run_command",
        tool_args={"CommandLine": "rm -rf src/app.py"},
    )
    _, dec_bash = guard.process_hook_stdin(host, "PreToolUse", json.dumps(bash_payload))
    assert dec_bash.allowed is False

    # Read tool is allowed
    read_payload = _build_raw_payload(
        host, "PreToolUse", tmp_path, tool_name="read_file", tool_args={"Path": "src/app.py"}
    )
    _, dec_read = guard.process_hook_stdin(host, "PreToolUse", json.dumps(read_payload))
    assert dec_read.allowed is True


def test_executing_write_scope_lock_and_post_tool_integrity_replan(tmp_path: Path) -> None:
    test_file = tmp_path / "tests" / "test_app.py"
    test_file.parent.mkdir(parents=True)
    test_file.write_text("def test_ok():\n    assert 1 == 1\n", encoding="utf-8")

    run = ledger.init_run(
        str(tmp_path),
        "orch-loop",
        run_id="run-exec",
        locked_tests=["tests/test_app.py"],
        allowed_write_paths=["src/app.py"],
    )
    evidence.capture_baselines(tmp_path, run.run_dir, ["tests/test_app.py"])
    stage_plan(run)
    run.transition_phase("EXECUTING", reason="approved")

    # Outside allowed_write_paths -> blocked
    out_bad, dec_bad = guard.process_hook_stdin(
        "claude-code",
        "PreToolUse",
        json.dumps(
            _build_raw_payload(
                "claude-code",
                "PreToolUse",
                tmp_path,
                tool_name="Edit",
                tool_args={"file_path": "src/other.py"},
            )
        ),
    )
    assert dec_bad.allowed is False
    assert out_bad["hookSpecificOutput"]["permissionDecision"] == "deny"

    # Inside allowed_write_paths -> allowed
    _, dec_good = guard.process_hook_stdin(
        "claude-code",
        "PreToolUse",
        json.dumps(
            _build_raw_payload(
                "claude-code",
                "PreToolUse",
                tmp_path,
                tool_name="Edit",
                tool_args={"file_path": "src/app.py"},
            )
        ),
    )
    assert dec_good.allowed is True

    # Tamper locked test and trigger PostToolUse -> integrity_violation replan
    test_file.write_text("def test_ok():\n    pass\n", encoding="utf-8")
    out_post, dec_post = guard.process_hook_stdin(
        "hermes",
        "PostToolUse",
        json.dumps(_build_raw_payload("hermes", "PostToolUse", tmp_path, tool_name="Edit")),
    )
    assert dec_post.allowed is False
    assert dec_post.replan_trigger == "integrity_violation"
    assert out_post["action"] == "replan"
    assert run.load()["phase"] == "REPLAN_REQUIRED"


@pytest.mark.parametrize("host", ["antigravity", "claude-code", "codex", "hermes"])
def test_stop_requires_passing_evidence_in_executing_or_reviewing(
    tmp_path: Path, host: str
) -> None:
    run = ledger.init_run(str(tmp_path), "orch-loop", run_id="run-stop")
    argv = [sys.executable, "-c", "print('ok')"]
    stage_plan(run, argv)
    run.transition_phase("EXECUTING", reason="approved")
    run.transition_phase("REVIEWING", reason="ready")

    stop_payload = json.dumps(_build_raw_payload(host, "Stop", tmp_path))
    out_block, dec_block = guard.process_hook_stdin(host, "Stop", stop_payload)
    assert dec_block.allowed is False
    if host == "antigravity":
        assert out_block["decision"] == "continue"
    elif host in ("claude-code", "codex"):
        assert out_block["decision"] == "block"
    elif host == "hermes":
        assert out_block["action"] == "deny"

    # Record passing verification -> Stop allowed
    assert run.verify(argv, timeout=10)[0] == 0

    out_allow, dec_allow = guard.process_hook_stdin(host, "Stop", stop_payload)
    assert dec_allow.allowed is True
    assert out_allow != {}


def test_corrupted_ledger_and_malformed_stdin_fail_closed(tmp_path: Path) -> None:
    # Malformed stdin fails closed
    out_mal, dec_mal = guard.process_hook_stdin("antigravity", "PreToolUse", "{not valid json")
    assert dec_mal.allowed is False
    assert out_mal["decision"] == "deny"

    # Corrupted state.json fails closed
    orch_dir = tmp_path / ".orch"
    run_dir = orch_dir / "runs" / "bad"
    run_dir.mkdir(parents=True)
    (orch_dir / "active_run.json").write_text(json.dumps({"run_id": "bad"}), encoding="utf-8")
    (run_dir / "state.json").write_text("{corrupt", encoding="utf-8")

    out_corrupt, dec_corrupt = guard.process_hook_stdin(
        "codex",
        "PreToolUse",
        json.dumps(_build_raw_payload("codex", "PreToolUse", tmp_path)),
    )
    assert dec_corrupt.allowed is False
    assert out_corrupt["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_codex_cli_fail_closed_exit_code_2(tmp_path: Path) -> None:
    ledger.init_run(str(tmp_path), "orch-loop", run_id="run-cli-exit")
    payload = _build_raw_payload(
        "codex",
        "PreToolUse",
        tmp_path,
        tool_name="write_file",
        tool_args={"path": "foo.py"},
    )
    proc = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "core" / "guard.py"),
            "--host",
            "codex",
            "--event",
            "PreToolUse",
            "--fail-closed-exit",
        ],
        input=json.dumps(payload),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        check=False,
    )
    assert proc.returncode == 2
    parsed = json.loads(proc.stdout)
    assert "Blocked in read-only phase" in proc.stderr
    assert parsed["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_post_tool_consecutive_failures_and_halted_state_blocking(tmp_path: Path) -> None:
    run = ledger.init_run(str(tmp_path), "orch-loop", run_id="run-fail-hook")
    stage_plan(run)
    run.transition_phase("EXECUTING", reason="approved")

    fail_payload = json.dumps(
        _build_raw_payload(
            "antigravity",
            "PostToolUse",
            tmp_path,
            tool_name="run_command",
            tool_args={"CommandLine": "pytest"},
            error="exit status 1",
        )
    )
    out1, dec1 = guard.process_hook_stdin("antigravity", "PostToolUse", fail_payload)
    assert dec1.allowed is True
    assert out1 == {}

    out2, dec2 = guard.process_hook_stdin("antigravity", "PostToolUse", fail_payload)
    assert dec2.allowed is False
    assert dec2.replan_trigger == "consecutive_failures"
    assert out2 == {}
    assert run.load()["phase"] == "REPLAN_REQUIRED"

    # Trip hard circuit breaker (escalations 2 and 3)
    run.transition_phase("PLANNING", reason="replan")
    stage_plan(run)
    run.transition_phase("EXECUTING", reason="retry")
    run.trigger_replan("scope_drift", "drift")
    run.transition_phase("PLANNING", reason="replan 2")
    stage_plan(run)
    run.transition_phase("EXECUTING", reason="retry 2")
    halted_state = run.trigger_replan("decision_ambiguity", "ambiguous")
    assert halted_state["phase"] == "HALTED"

    # HALTED blocks mutating PreToolUse & PreInvocation, while allowing Stop
    out_pre, dec_pre = guard.process_hook_stdin(
        "antigravity",
        "PreToolUse",
        json.dumps(
            _build_raw_payload(
                "antigravity",
                "PreToolUse",
                tmp_path,
                tool_name="write_file",
                tool_args={"Path": "src/a.py"},
            )
        ),
    )
    assert dec_pre.allowed is False
    assert out_pre["decision"] == "deny"

    out_inv, dec_inv = guard.process_hook_stdin(
        "antigravity",
        "PreInvocation",
        json.dumps(_build_raw_payload("antigravity", "PreInvocation", tmp_path)),
    )
    assert dec_inv.allowed is True
    assert out_inv["terminationBehavior"] == ""
    assert "HALTED" in out_inv["injectSteps"][0]["systemMessage"]["systemMessage"]

    out_stop, dec_stop = guard.process_hook_stdin(
        "antigravity",
        "Stop",
        json.dumps(_build_raw_payload("antigravity", "Stop", tmp_path)),
    )
    assert dec_stop.allowed is True
    assert out_stop["decision"] == "allow"


def test_codex_refreshes_context_on_replaced_plan_and_session_change(tmp_path: Path) -> None:
    run = ledger.init_run(str(tmp_path), "orch-loop")
    stage_plan(run)

    def submit(session):
        payload = json.dumps({"session_id": session, "cwd": str(tmp_path)})
        return guard.process_hook_stdin("codex", "UserPromptSubmit", payload)[0]

    first = submit("planner")["hookSpecificOutput"]["additionalContext"]
    assert "phase=PLANNING" in first
    assert submit("planner") == {}
    assert submit("executor")["hookSpecificOutput"]["additionalContext"] == first
    stage_plan(run, [sys.executable, "-V"])
    second = submit("planner")["hookSpecificOutput"]["additionalContext"]
    assert second != first and run.load()["planned_sha256"][:12] in second
    assert submit("planner") == {}
    run.transition_phase("EXECUTING")
    assert run.load()["execution"]["id"][:12] in submit("executor")["hookSpecificOutput"]["additionalContext"]


@pytest.mark.parametrize("host", ["codex", "claude-code"])
def test_successful_write_does_not_echo_routine_context(tmp_path: Path, host: str) -> None:
    run = ledger.init_run(str(tmp_path), "orch-loop", allowed_write_paths=["a.py"])
    stage_plan(run)
    run.transition_phase("EXECUTING")
    raw = json.dumps({"cwd": str(tmp_path), "tool_name": "Edit", "tool_input": {"path": "a.py"}})
    output, decision = guard.process_hook_stdin(host, "PostToolUse", raw)
    assert decision.allowed and output == {}
    assert run.load()["counters"]["execution_steps"] == 1


def test_hermes_config_yaml_shell_protocol(tmp_path):
    payload = {"hook_event_name": "pre_tool_call", "tool_name": "terminal", "cwd": str(tmp_path),
               "tool_input": {"command": "echo text > file.txt"}, "extra": {"tool_call_id": "one"}}

    def check():
        return guard.process_hook_stdin("hermes", "pre_tool_call", json.dumps(payload))[0]

    assert check() == {}
    ledger.init_run(str(tmp_path), "orch-loop")
    denied = check()
    assert denied["action"] == "block" and "read-only phase" in denied["message"]
    payload["tool_input"]["command"] = "pwd"
    assert check() == {}
    payload["hook_event_name"] = "post_tool_call"
    assert check()["action"] == "block"
    assert guard.process_hook_stdin("hermes", "post_tool_call", json.dumps(payload))[0] == {}
