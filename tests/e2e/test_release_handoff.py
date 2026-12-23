"""Rehearse the cross-host release gates without network or model calls."""
import sys

import pytest

import live_handoff as check
from live_role_development import command, ROOT, RUNNER, SPEC


def test_installed_host_handoff_and_gate_failures(tmp_path):
    project = (tmp_path / "sample").resolve()
    project.mkdir()
    for host in ("codex", "antigravity", "claude-code"):
        command(project, sys.executable, ROOT / "scripts/install.py", "install", "--host", host,
                "--dest", project.parent / host)
    target = "src.py"
    (project / target).write_text("value = 42\n")
    (project / SPEC).parent.mkdir()
    (project / SPEC).write_text("from src import value\n\ndef test_value():\n    assert value == 42\n")
    (project / RUNNER).write_text("from src import value\nassert value == 42\n")
    call = check.controller
    run = call(project, "codex", "init", "--mode", "orch-loop", "--lock-test", SPEC, "--lock-test", RUNNER)
    check.plan(project, run, [target], 1, ["Check value"])
    call(project, "codex", "phase", "--to", "EXECUTING")
    state = call(project, "codex", "phase", "--to", "REVIEWING", "--brief")
    with pytest.raises(AssertionError, match="execution_id"):
        check.receive(project, "antigravity", dict(state, execution_id="another"))
    check.receive(project, "antigravity", state)
    assert "missing:" in call(project, "antigravity", "close", code=1)["message"]
    result = call(project, "antigravity", "verify", "--", *check.TEST, "tests")
    fresh = call(project, "codex", "status", "--brief")
    check.receive(project, "claude-code", fresh)
    check.reject_change(project, SPEC, "stale:")
    check.reject_change(project, SPEC, "Locked test integrity", weaken=True)
    check.reject_change(project, "plan.json", "Frozen plan changed")
    check.reject_change(project, target, "stale:")
    assert call(project, "claude-code", "close", "--brief")["phase"] == "COMPLETED"
    history = call(project, "codex", "status", "--run-id", run["run_id"])
    assert history["latest_verification"]["evidence_id"] == result["evidence"]["evidence_id"]
    assert history["phase"] == "COMPLETED" and project.is_dir()
