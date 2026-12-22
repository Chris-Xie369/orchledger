"""Edge-case boundary tests for core/guard.py across all four hosts."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict

import pytest

from conftest import stage_plan
from core import evidence, guard, ledger


def _payload(host: str, event: str, cwd: Path, **extra: Any) -> Dict[str, Any]:
    tool_name = extra.get("tool_name", "write_file")
    tool_args = extra.get("tool_args", {"Path": "src/app.py"})
    if host == "antigravity":
        p: Dict[str, Any] = {"cwd": str(cwd), "hookEventName": event}
        if event in ("PreToolUse", "PostToolUse"):
            p["toolCall"] = {"id": "tc-edge", "name": tool_name, "args": tool_args}
        if event == "PreInvocation":
            p["lastUserInput"] = "check status"
        return p
    p = {"cwd": str(cwd), "hook_event_name": event}
    if event in ("PreToolUse", "PostToolUse"):
        p["tool_name"] = tool_name
        p["tool_input"] = tool_args
    if event == "UserPromptSubmit":
        p["prompt"] = "check status"
    return p


def test_path_traversal_blocked_by_benchmark_and_write_scope(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "tests").mkdir()
    locked = tmp_path / "tests" / "test_locked.py"
    locked.write_text("def test_x():\n    assert 1 == 1\n", encoding="utf-8")

    run = ledger.init_run(
        str(tmp_path),
        "orch-boost",
        run_id="run-traversal",
        integrity_mode="benchmark",
        locked_tests=["tests/test_locked.py"],
        allowed_write_paths=["src/app.py"],
    )
    evidence.capture_baselines(tmp_path, run.run_dir, ["tests/test_locked.py"])
    stage_plan(run)
    run.transition_phase("EXECUTING", reason="approved")

    # Path traversal targeting locked test is blocked in benchmark mode
    out_trav, dec_trav = guard.process_hook_stdin(
        "claude-code",
        "PreToolUse",
        json.dumps(
            _payload(
                "claude-code",
                "PreToolUse",
                tmp_path,
                tool_name="Edit",
                tool_args={"file_path": "src/../tests/test_locked.py"},
            )
        ),
    )
    assert dec_trav.allowed is False
    assert out_trav["hookSpecificOutput"]["permissionDecision"] == "deny"

    # External path escaping workspace root is blocked by allowed_write_paths
    _, dec_escape = guard.process_hook_stdin(
        "codex",
        "PreToolUse",
        json.dumps(
            _payload(
                "codex",
                "PreToolUse",
                tmp_path,
                tool_name="write_file",
                tool_args={"path": "../../etc/passwd"},
            )
        ),
    )
    assert dec_escape.allowed is False


def test_subdirectory_cwd_discovers_parent_active_run(tmp_path: Path) -> None:
    sub = tmp_path / "pkg" / "nested"
    sub.mkdir(parents=True)
    ledger.init_run(str(tmp_path), "orch-loop", run_id="run-sub")

    out, dec = guard.process_hook_stdin(
        "antigravity",
        "PreToolUse",
        json.dumps(
            _payload(
                "antigravity",
                "PreToolUse",
                sub,
                tool_name="write_file",
                tool_args={"Path": "pkg/nested/mod.py"},
            )
        ),
    )
    assert dec.allowed is False
    assert out["decision"] == "deny"


@pytest.mark.parametrize(
    "cmd",
    [
        'sh -c "rm -f src/app.py"',
        "bash -c 'touch src/new.py'",
        "python3 -c \"open('src/app.py', 'w').write('x')\"",
        "perl -pi -e 's/a/b/' src/app.py",
    ],
)
def test_shell_mutation_bypass_patterns_blocked_in_planning(tmp_path: Path, cmd: str) -> None:
    ledger.init_run(str(tmp_path), "orch-loop", run_id="run-shell-bypass")
    _, dec = guard.process_hook_stdin(
        "antigravity",
        "PreToolUse",
        json.dumps(
            _payload(
                "antigravity",
                "PreToolUse",
                tmp_path,
                tool_name="run_command",
                tool_args={"CommandLine": cmd},
            )
        ),
    )
    assert dec.allowed is False


@pytest.mark.parametrize("host", ["antigravity", "claude-code", "codex", "hermes"])
@pytest.mark.parametrize("bad_stdin", ["[]", '"just a string"', "123", "{bad"])
def test_non_object_or_bad_stdin_fails_closed_across_hosts(
    host: str, bad_stdin: str
) -> None:
    out, dec = guard.process_hook_stdin(host, "PreToolUse", bad_stdin)
    assert dec.allowed is False
    assert out != {}
    if host == "antigravity":
        assert out["decision"] == "deny"
    elif host == "claude-code":
        assert out["hookSpecificOutput"]["permissionDecision"] == "deny"
    elif host == "codex":
        assert out["hookSpecificOutput"]["permissionDecision"] == "deny"
    elif host == "hermes":
        assert out["action"] == "deny"


def test_orch_boost_context_includes_challenge_rounds(tmp_path: Path) -> None:
    run = ledger.init_run(str(tmp_path), "orch-boost", run_id="run-boost-ctx")
    run.record_challenge_round("round 1 edge case")

    out, dec = guard.process_hook_stdin(
        "antigravity",
        "PreInvocation",
        json.dumps(_payload("antigravity", "PreInvocation", tmp_path)),
    )
    assert dec.allowed is True
    assert out != {}
    injected = out["injectSteps"][0]["systemMessage"]["systemMessage"]
    assert "mode=orch-boost" in injected
    assert "challenge_rounds=1/3" in injected


@pytest.mark.parametrize(
    "tool_name,cmd",
    [
        ("powershell", "Remove-Item src\\app.py"),
        ("pwsh", 'Set-Content src/app.py "x"'),
        ("run_command", 'pwsh -c "Out-File src/app.py"'),
        ("cmd", 'cmd /c "del src\\app.py"'),
        ("run_command", "move src\\a.py src\\b.py"),
    ],
)
def test_windows_powershell_and_cmd_mutations_blocked_in_planning(
    tmp_path: Path, tool_name: str, cmd: str
) -> None:
    ledger.init_run(str(tmp_path), "orch-loop", run_id="run-win-shell")
    _, dec = guard.process_hook_stdin(
        "codex",
        "PreToolUse",
        json.dumps(
            _payload(
                "codex",
                "PreToolUse",
                tmp_path,
                tool_name=tool_name,
                tool_args={"command": cmd},
            )
        ),
    )
    assert dec.allowed is False


def test_windows_backslash_path_traversal_blocked_in_benchmark(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_locked.py").write_text(
        "def test_x():\n    assert 1 == 1\n", encoding="utf-8"
    )
    run = ledger.init_run(
        str(tmp_path),
        "orch-loop",
        run_id="run-win-path",
        integrity_mode="benchmark",
        locked_tests=["tests/test_locked.py"],
        allowed_write_paths=["src/app.py"],
    )
    evidence.capture_baselines(tmp_path, run.run_dir, ["tests/test_locked.py"])
    stage_plan(run)
    run.transition_phase("EXECUTING", reason="approved")

    _, dec = guard.process_hook_stdin(
        "claude-code",
        "PreToolUse",
        json.dumps(
            _payload(
                "claude-code",
                "PreToolUse",
                tmp_path,
                tool_name="Edit",
                tool_args={"file_path": "src\\..\\tests\\test_locked.py"},
            )
        ),
    )
    assert dec.allowed is False
