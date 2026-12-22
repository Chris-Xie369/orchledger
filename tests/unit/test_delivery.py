"""Regression coverage for the run's planning and completion contract."""
import json
import sys
import shlex

import pytest

from core import guard, ledger


def test_execution_requires_plan_and_freezes_scope(tmp_path):
    run = ledger.init_run(str(tmp_path), "orch-loop")
    with pytest.raises(ledger.LedgerError, match="plan"):
        run.transition_phase("EXECUTING")
    path = tmp_path / "plan.json"
    path.write_text(json.dumps({"run_id": run.run_id}))
    with pytest.raises(ledger.LedgerError, match="plan"):
        run.update_scope(plan_path="plan.json")


def test_completion_needs_every_current_planned_command(tmp_path):
    from core.orchctl import main

    def cli(*args):
        return main(["--workspace", str(tmp_path), *args])

    run = ledger.init_run(str(tmp_path), "orch-loop")
    plan = {
        "schema_version": "1.0.0",
        "plan_id": "plan-1", "run_id": run.run_id, "goal": "deliver",
        "created_at": "2026-12-05T00:00:00Z",
        "scope": {"allowed_files": ["app.py"], "forbidden_files": ["secret.py"], "locked_tests": []},
        "steps": [{"id": "1", "title": "fix", "files": ["app.py"], "changes": "edit", "verification": "test"}],
        "verification_commands": [
            {"command": shlex.join([sys.executable, "-c", "pass"]), "expected_exit_code": 0, "required": True},
            {"command": shlex.join([sys.executable, "-c", "raise SystemExit(7)"]), "expected_exit_code": 7, "required": True},
        ],
        "replan_conditions": [], "negative_constraints": [],
    }
    (tmp_path / "plan.json").write_text(json.dumps(plan))
    assert cli("scope", "--plan-path", "plan.json") == 0
    run.transition_phase("EXECUTING")
    with pytest.raises(ledger.LedgerError, match="PLANNING"):
        run.update_scope(allowed_write_paths=["secret.py"])
    run.transition_phase("REVIEWING")
    assert cli("verify", "--", sys.executable, "-c", "print('diagnostic')") != 0
    assert cli("verify", "--", sys.executable, "-c", "pass") == 0

    def can_stop():
        _, result = guard.process_hook_stdin("antigravity", "Stop", json.dumps({"cwd": str(tmp_path)}))
        return result.allowed

    assert not can_stop()
    assert cli("phase", "--to", "COMPLETED") != 0
    assert cli("close", "--status", "COMPLETED") != 0
    assert cli("verify", "--", sys.executable, "-c", "raise SystemExit(7)") == 0
    assert can_stop()
    (tmp_path / "app.py").write_text("# later edit\n")
    assert not can_stop()
    assert cli("close", "--status", "COMPLETED") != 0
    assert cli("verify", "--", sys.executable, "-c", "pass") == 0
    assert cli("verify", "--", sys.executable, "-c", "raise SystemExit(7)") == 0
    assert cli("close", "--status", "COMPLETED") == 0


def test_verification_rejects_writes_during_command_and_replan_invalidates_evidence(tmp_path):
    from conftest import stage_plan

    run = ledger.init_run(str(tmp_path), "orch-loop")
    change = [sys.executable, "-c", "from pathlib import Path; Path('app.py').write_text('new')"]
    stage_plan(run, change)
    run.transition_phase("EXECUTING")
    code, report = run.verify(change, timeout=10)
    assert code == 1
    assert report["evidence"]["fingerprint"] != report["evidence"]["fingerprint_after"]
    with pytest.raises(ledger.LedgerError, match="stale|failed"):
        run.require_completion(run.load())

    run.trigger_replan("scope_drift", "switch commands")
    run.transition_phase("PLANNING")
    stable = [sys.executable, "-c", "print('stable')"]
    stage_plan(run, stable)
    run.transition_phase("EXECUTING")
    assert run.verify(stable, timeout=10)[0] == 0
    run.require_completion(run.load())
    run.trigger_replan("decision_ambiguity", "new execution round")
    run.transition_phase("PLANNING")
    run.transition_phase("EXECUTING")
    with pytest.raises(ledger.LedgerError, match="missing"):
        run.require_completion(run.load())


def test_frozen_plan_is_checked_before_verification_and_close(tmp_path):
    from conftest import stage_plan

    run = ledger.init_run(str(tmp_path), "orch-loop")
    argv = [sys.executable, "-c", "print('stable')"]
    stage_plan(run, argv)
    source = run.run_dir / "artifacts/plan.json"
    original = source.read_bytes()
    source.write_bytes(original + b"\n")
    with pytest.raises(ledger.LedgerError, match="Plan changed"):
        run.transition_phase("EXECUTING")
    run.update_scope(plan_path=str(source))
    run.transition_phase("EXECUTING")
    run.transition_phase("REVIEWING")
    assert run.verify(argv, timeout=10)[0] == 0
    source.write_bytes(original)
    with pytest.raises(ledger.LedgerError, match="Frozen plan changed"):
        run.close_run()


def test_benchmark_baseline_uses_dirty_version_at_lock_time(tmp_path):
    import subprocess
    from conftest import stage_plan

    def git(*args):
        subprocess.run(["git", *args], cwd=tmp_path, capture_output=True, check=True)
    git("init")
    test_file = tmp_path / "test_target.py"
    test_file.write_text("def test_target():\n    assert 1 == 1\n")
    git("add", test_file.name)
    git("-c", "user.name=Test", "-c", "user.email=test@example.test", "commit", "-m", "base")
    test_file.write_text("def test_target():\n    assert 2 == 2\n")
    run = ledger.init_run(str(tmp_path), "orch-loop", locked_tests=[test_file.name], integrity_mode="benchmark")
    argv = [sys.executable, "-c", "print('unchanged since lock')"]
    stage_plan(run, argv)
    run.transition_phase("EXECUTING")
    assert run.verify(argv, timeout=10)[0] == 0
    test_file.write_text("def test_target():\n    assert 3 == 3\n")
    assert run.verify(argv, timeout=10)[0] == 3


def test_owner_session_controls_flow_and_can_pause(tmp_path):
    from conftest import stage_plan

    run = ledger.init_run(str(tmp_path), "orch-loop")
    stage_plan(run)

    def hook(event, session_id, **values):
        return guard.process_hook_stdin("antigravity", event, json.dumps({
            "cwd": str(tmp_path), "conversationId": session_id, **values,
        }))[1]

    hook("PostToolUse", "owner", toolCall={"name": "run_command", "args": {"CommandLine": "python3 core/orchctl.py init"}})
    assert run.load()["owner_session"] == "antigravity:owner"
    payload = {"toolCall": {"name": "write_file", "args": {"Path": "src/target.py"}}}
    assert not hook("PreToolUse", "owner", **payload).allowed
    assert hook("PreToolUse", "other", **payload).allowed
    assert not hook("PreToolUse", "other", toolCall={"name": "write_file", "args": {
        "Path": str(run.state_path),
    }}).allowed
    run.set_session("antigravity:worker", delegate=True)
    assert not hook("PreToolUse", "worker", **payload).allowed
    assert hook("PreInvocation", "owner").injected_context
    assert hook("PreInvocation", "owner").injected_context is None
    run.transition_phase("EXECUTING")
    assert hook("Stop", "owner", terminationReason="USER_CANCELED").allowed
    run.transition_phase("AWAITING_USER")
    assert hook("Stop", "owner").allowed
    assert not hook("PreToolUse", "owner", **payload).allowed
    run.transition_phase("EXECUTING")
    assert run.load()["counters"]["escalations"] == 0


def test_unknown_planning_command_is_checked_after_actual_write(tmp_path):
    import subprocess

    run = ledger.init_run(str(tmp_path), "orch-loop")
    argv = [sys.executable, "-c", "from pathlib import Path; Path('unexpected.py').write_text('write')"]
    raw = json.dumps({"cwd": str(tmp_path), "toolCall": {"id": "effect", "name": "run_command",
                                                       "args": {"CommandLine": shlex.join(argv)}}})
    policy, decision = guard.process_hook_stdin("antigravity", "PreToolUse", raw)
    assert decision.allowed and policy["decision"] == "ask"
    subprocess.run(argv, cwd=tmp_path, check=True)
    _, decision = guard.process_hook_stdin("antigravity", "PostToolUse", raw)
    assert decision.replan_trigger == "integrity_violation"
    assert run.load()["phase"] == "REPLAN_REQUIRED"


def test_configured_collection_catches_removed_and_newly_skipped_tests(tmp_path):
    from conftest import stage_plan

    run = ledger.init_run(str(tmp_path), "orch-loop")
    stage_plan(run)
    spec_path = run.run_dir / "artifacts/plan.json"
    spec = json.loads(spec_path.read_text())
    spec["test_collection"] = shlex.join([sys.executable, "-c", "from pathlib import Path; print(Path('inventory.json').read_text())"])
    spec_path.write_text(json.dumps(spec))
    tests = tmp_path / "inventory.json"
    tests.write_text(json.dumps({"tests": ["first", "second"], "skipped": []}))
    run.update_scope(plan_path=str(spec_path))
    run.transition_phase("EXECUTING")
    argv = shlex.split(spec["verification_commands"][0]["command"])
    assert run.verify(argv, timeout=10)[0] == 0
    tests.write_text(json.dumps({"tests": ["first"], "skipped": ["first"]}))
    with pytest.raises(ledger.LedgerError, match=r"Missing: .*second.*Newly skipped: .*first"):
        run.verify(argv, timeout=10)
    with pytest.raises(ledger.LedgerError, match="stale"):
        run.require_completion(run.load())


def test_stop_nudges_once_when_host_omits_continuation_flag(tmp_path):
    from conftest import stage_plan

    run = ledger.init_run(str(tmp_path), "orch-loop")
    stage_plan(run)
    run.transition_phase("EXECUTING")
    payload = json.dumps({"cwd": str(tmp_path), "conversationId": "fixture", "terminationReason": "NO_TOOL_CALL"})
    first, _ = guard.process_hook_stdin("antigravity", "Stop", payload)
    repeated, _ = guard.process_hook_stdin("antigravity", "Stop", payload)
    assert first["decision"] == "continue"
    assert repeated["decision"] == "allow"
    assert run.load()["phase"] == "EXECUTING"


def test_delivery_hashes_ignored_planned_inputs(tmp_path):
    import subprocess
    from conftest import stage_plan

    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / ".gitignore").write_text("local.txt\ninputs/\nsrc/\n.pytest_cache/\n")
    (tmp_path / "local.txt").write_text("good")
    directory = tmp_path / "inputs"
    directory.mkdir()
    (directory / "one.txt").write_text("one")
    nested = tmp_path / "src/nested/settings.txt"
    nested.parent.mkdir(parents=True)
    nested.write_text("before")
    argv = [sys.executable, "-c", "from pathlib import Path; assert Path('local.txt').read_text() == 'good'"]
    run = ledger.init_run(str(tmp_path), "orch-loop", allowed_write_paths=["local.txt", "src/*.txt"])
    stage_plan(run, argv)
    plan_path = run.run_dir / "artifacts/plan.json"
    spec = json.loads(plan_path.read_text())
    spec["verification_inputs"] = ["inputs/*.txt"]
    plan_path.write_text(json.dumps(spec))
    run.update_scope(plan_path=str(plan_path))
    run.transition_phase("EXECUTING")
    assert run.verify(argv, timeout=10)[0] == 0
    run.transition_phase("REVIEWING")
    (tmp_path / ".pytest_cache").mkdir()
    (tmp_path / ".pytest_cache/cache").write_text("ignored")
    run.require_completion(run.load())

    nested.write_text("after")
    with pytest.raises(ledger.LedgerError, match="stale"):
        run.close_run()
    nested.write_text("before")
    (tmp_path / "local.txt").write_text("bad")
    with pytest.raises(ledger.LedgerError, match="stale"):
        run.close_run()
    with pytest.raises(ledger.LedgerError, match="stale"):
        run.transition_phase("COMPLETED")

    (tmp_path / "local.txt").write_text("good")
    (directory / "two.txt").write_text("new match")
    with pytest.raises(ledger.LedgerError, match="stale"):
        run.close_run()
    (directory / "two.txt").unlink()
    (directory / "one.txt").unlink()
    with pytest.raises(ledger.LedgerError, match=r"inputs/\*\.txt"):
        run.verify(argv, timeout=10)
    (directory / "one.txt").write_text("replaced")
    assert run.verify(argv, timeout=10)[0] == 0
    assert run.close_run()["phase"] == "COMPLETED"


def test_explicit_input_inside_ignored_environment(tmp_path):
    from core.evidence import workspace_fingerprint

    config = tmp_path / ".venv" / "pyvenv.cfg"
    config.parent.mkdir()
    config.write_text("include-system-site-packages = false")
    declared = [".venv/pyvenv.cfg"]
    previous = workspace_fingerprint(tmp_path, [], verification_inputs=declared)
    scoped = workspace_fingerprint(tmp_path, [], allowed_files=declared)
    config.write_text("include-system-site-packages = true")
    assert workspace_fingerprint(tmp_path, [], verification_inputs=declared) != previous
    assert workspace_fingerprint(tmp_path, [], allowed_files=declared) != scoped


def test_linked_directory_tracks_nested_linked_input(tmp_path):
    import subprocess
    from core.evidence import workspace_fingerprint

    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / ".gitignore").write_text("local/\n")
    local = tmp_path / "local"
    configs = local / "configs"
    configs.mkdir(parents=True)
    value = local / "setting.txt"
    value.write_text("one")
    try:
        (configs / "setting.txt").symlink_to(value)
        (tmp_path / "active-config").symlink_to(configs, target_is_directory=True)
    except OSError:
        pytest.skip("Creating a test symlink requires host support")
    previous = workspace_fingerprint(tmp_path, [], verification_inputs=["active-config"])
    value.write_text("two")
    assert workspace_fingerprint(tmp_path, [], verification_inputs=["active-config"]) != previous


def test_v2_fingerprints_require_reverification_but_remain_readable(tmp_path):
    from conftest import stage_plan

    run = ledger.init_run(str(tmp_path), "orch-loop")
    argv = [sys.executable, "-c", "print('ok')"]
    stage_plan(run, argv)
    run.transition_phase("EXECUTING")
    run.transition_phase("REVIEWING")
    assert run.verify(argv, timeout=10)[0] == 0
    old = run.load()
    old["verification_by_command"]["0"]["fingerprint_version"] = 2
    old["latest_verification"]["fingerprint_version"] = 2
    run.state_path.write_text(json.dumps(old), encoding="utf-8")
    with pytest.raises(ledger.InvalidTransitionError, match="stale"):
        run.close_run()
    assert run.verify(argv, timeout=10)[0] == 0
    run.close_run()
    old["phase"] = "COMPLETED"
    run.state_path.write_text(json.dumps(old), encoding="utf-8")
    assert "historical v2" in run.get_diagnostic_report()["evidence_scope"]
