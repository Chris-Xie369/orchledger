"""Compact CLI replies must leave the delivery contract and stored evidence intact."""
import json
import sys

import pytest

from conftest import stage_plan
from core import ledger, shellparse
from measure_context import cli, collect_replies


@pytest.mark.parametrize("count", [1, 100])
def test_brief_round_trip(tmp_path, monkeypatch, count):
    monkeypatch.setenv("ORCH_SUITE_CONFIG_HOME", str(tmp_path / "home"))
    allowed = ["file%03d.py" % i for i in range(count)]
    argv = [sys.executable, "-c", "print('ok')", "--brief"]

    def measure(brief):
        ws = tmp_path / ("short" if brief else "whole")
        run, replies = collect_replies(ws, allowed, argv, brief)
        start = json.loads(replies["init"])
        scope = json.loads(replies["scope"])
        execution = json.loads(replies["EXECUTING"])
        report = json.loads(replies["verify"])
        closed = json.loads(replies["close"])
        assert closed["phase"] == "COMPLETED"
        state = run.load()
        assert start["model_config"] == state["model_config"]
        assert scope["plan_path"] == state["plan_path"]
        record = json.loads((run.run_dir / "evidence.jsonl").read_text(encoding="utf-8"))
        assert record["allowed_files"] == state["allowed_write_paths"] == allowed
        assert record["argv"] == argv
        assert record["stdout_summary"].strip() == "ok"
        assert report["ok"] and report["audit"]["ok"] and not report["evidence"]["adhoc"]
        assert report["evidence"]["evidence_id"] == closed["latest_verification"]["evidence_id"] == record["evidence_id"]
        if brief:
            assert scope["allowed_count"] == count
            assert execution["execution_id"] == record["execution_id"]
            assert "execution" not in closed and "allowed_files" not in report["evidence"]
            history = json.loads(cli(ws, "status", "--brief", "--run-id", run.run_id))
            assert history["evidence_scope"] == run.get_diagnostic_report()["evidence_scope"]
            assert history["latest_verification"] == closed["latest_verification"]
        else:
            assert closed == state
            assert report["evidence"] == record
        return sum(len(text.encode("utf-8")) for text in replies.values())

    full, brief = measure(False), measure(True)
    print(f"{count} allowed paths, six replies in UTF-8 bytes: default={full}, brief={brief}")
    assert brief < full // 2


def test_brief_recovery_and_replan(tmp_path):
    run = ledger.init_run(str(tmp_path), "orch-loop")
    run.set_session("codex:owner")
    delegate = json.loads(cli(tmp_path, "delegate", "--brief", "--host", "codex", "--session", "child"))
    assert delegate["delegate_count"] == 1
    stage_plan(run)
    state = run.transition_phase("EXECUTING")
    run.transition_phase("AWAITING_USER")
    status = json.loads(cli(tmp_path, "status", "--brief"))
    assert status["resume_phase"] == "EXECUTING"
    assert status["execution_id"] == state["execution"]["id"]
    assert status["plan_path"] == state["plan_path"]
    run.transition_phase("EXECUTING")
    args = ("replan", "--brief", "--trigger", "scope_drift", "--reason", "Need another file")
    replan = json.loads(cli(tmp_path, *args))
    assert replan["last_escalation"]["reason"] == "Need another file"
    run.transition_phase("PLANNING")
    assert "execution_id" not in json.loads(cli(tmp_path, "status", "--brief"))
    cli(tmp_path, *args)
    halted = json.loads(cli(tmp_path, *args, code=2))
    assert halted == run.load()
    assert cli(tmp_path, "status", "--brief") == cli(tmp_path, "status")


def test_brief_diagnostics_do_not_hide_failures(tmp_path):
    target = tmp_path / "test_app.py"
    target.write_text("def test_app(): assert 1 == 1\n")
    run = ledger.init_run(str(tmp_path), "orch-loop", locked_tests=[target.name], integrity_mode="benchmark")
    argv = [sys.executable, "-c", "print('error details'); raise SystemExit(7)"]
    stage_plan(run, argv)
    run.transition_phase("EXECUTING")
    run.transition_phase("REVIEWING")
    audit = json.loads(cli(tmp_path, "audit-tests", "--brief"))
    assert audit["ok"] and audit["checked_count"] == 1
    adhoc = json.loads(cli(tmp_path, "verify", "--brief", "--adhoc", "--", sys.executable, "-c", "pass"))
    assert adhoc["evidence"]["adhoc"]
    assert "missing" in cli(tmp_path, "close", "--brief", code=1)
    report = json.loads(cli(tmp_path, "verify", "--brief", "--", *argv, code=1))
    assert report["evidence"]["exit_code"] == 7
    assert "error details" in report["evidence"]["stdout_summary"]
    assert cli(tmp_path, "close", "--brief", code=1) == cli(tmp_path, "close", code=1)
    target.write_text("")
    assert cli(tmp_path, "audit-tests", "--brief", code=3) == cli(tmp_path, "audit-tests", code=3)
    assert cli(tmp_path, "verify", "--brief", "--", *argv, code=3) == cli(tmp_path, "verify", "--", *argv, code=3)


def test_brief_still_checks_the_wrapped_command():
    for separator in ("", "-- "):
        command = "orchctl verify --brief --adhoc --timeout 10 " + separator + "touch sample"
        assert shellparse.has_mutating_verify_inner(command, lambda text: text == "touch sample")


def test_brief_reports_a_planned_nonzero_exit(tmp_path):
    run = ledger.init_run(str(tmp_path), "orch-loop")
    argv = [sys.executable, "-c", "raise SystemExit(7)"]
    stage_plan(run, argv)
    path = run.run_dir / "artifacts" / "plan.json"
    plan = json.loads(path.read_text(encoding="utf-8"))
    plan["verification_commands"][0]["expected_exit_code"] = 7
    path.write_text(json.dumps(plan), encoding="utf-8")
    run.update_scope(plan_path=str(path))
    run.transition_phase("EXECUTING")
    report = json.loads(cli(tmp_path, "verify", "--brief", "--", *argv))
    evidence = report["evidence"]
    assert report["ok"] and evidence["passed"]
    assert evidence["exit_code"] == evidence["expected_exit_code"] == 7
