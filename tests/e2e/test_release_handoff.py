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


def test_redacted_release_handoffs():
    import hashlib
    import json
    import re

    seen = set()
    for name, (source, digest, files) in check.PROJECTS.items():
        text = (ROOT / "docs/evidence/release-040" / f"{name}.json").read_text(encoding="utf-8")
        assert not re.search(r'/Users/|/private/|/home/|Bearer |API_KEY|"(answer|prompt|turn_id|thread_id|run_id)"', text)
        data = json.loads(text)
        assert data["source"] == source and data["source_sha256"] == digest
        contract = (ROOT / f"tests/trial_{name}_contract.py").read_bytes().replace(b"\r\n", b"\n")
        assert data["contract_sha256"] == hashlib.sha256(contract).hexdigest()
        assert data["phase"] == "COMPLETED" and data["history_matches"]
        assert data["archive_verified"] and data["scratch_removed"]
        assert data["reviewer"]["approved"] and data["reviewer"]["identifiers_matched"] and data["codex_approved"]
        assert set(data["refused"]) == {"test_comment", "assertion_removed", "plan_drift", "stale_source"}
        rows = data["roles"]
        assert [row["role"] for row in rows] == ["planner", "executor"] * 3 + ["planner"]
        assert [row["mode"] for row in rows] == ["start"] * 2 + ["resume"] * 5
        for role in ("planner", "executor"):
            thread, = {row["thread_hash"] for row in rows if row["role"] == role}
            assert thread not in seen
            seen.add(thread)
        assert all(row["files"] == [] for row in rows[::2])
        assert all(row["files"] for row in rows[1::2])
        assert {path for row in rows for path in row["files"]} == set(files)
        assert [step["step"] for step in data["steps"]] == [1, 2, 3]
        for step in data["steps"]:
            assert step["handoff_matched"] and step["premature_close_blocked"] and step["tests_locked"]
            assert "failed" in step["red"] and "passed" in step["result"]
            assert step["adhoc"] == (step["step"] < 3)
            for key in ("execution_id", "plan_sha256", "evidence_id"):
                assert step[key] not in seen
                seen.add(step[key])


def test_fixed_project_handoffs_for_050():
    import hashlib
    import json
    import re

    seen = set()
    for name, (source, digest, _) in check.PROJECTS.items():
        text = (ROOT / "docs/evidence/release-050" / f"{name}.json").read_text(encoding="utf-8")
        assert not re.search(r'/Users/|/private/|/home/|Bearer |API_KEY|"(answer|prompt|thread_id|run_id)"', text)
        data = json.loads(text)
        assert data["source"] == source and data["source_sha256"] == digest
        assert data["phase"] == "COMPLETED" and data["history_matches"]
        assert data["model_calls"] == 0 and data["test_method"] == "fixed local edits and installed controllers"
        assert set(data["refused"]) == {"test_comment", "assertion_removed", "plan_drift", "stale_source"}
        for field, filename in (("contract_sha256", f"trial_{name}_contract.py"), ("driver_sha256", "smoke_projects.py")):
            content = (ROOT / "tests" / filename).read_bytes().replace(b"\r\n", b"\n")
            assert data[field] == hashlib.sha256(content).hexdigest()
        assert [entry["step"] for entry in data["steps"]] == [1, 2, 3]
        for entry in data["steps"]:
            assert entry["premature_close_blocked"] and entry["adhoc"] == (entry["step"] < 3)
            assert "failed" in entry["red"] and "passed" in entry["result"]
            for key in ("execution_id", "plan_sha256", "evidence_id"):
                assert entry[key] and entry[key] not in seen
                seen.add(entry[key])
