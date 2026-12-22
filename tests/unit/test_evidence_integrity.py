"""Regression checks for ignored write inputs and unavailable locked-test baselines."""

import json
import subprocess
import sys

import pytest

from conftest import stage_plan
from core import evidence, ledger


def _git(root, *args):
    subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@example.test", *args],
        cwd=root, check=True, capture_output=True,
    )


def _link(directory, target):
    try:
        directory.symlink_to(target, target_is_directory=True)
    except OSError:
        pytest.skip("Creating directory links requires host support")


@pytest.mark.parametrize("pattern", ["profiles/live/*.txt", "profiles/*/*.txt"])
def test_allowed_glob_through_link_invalidates_verification(tmp_path, pattern):
    _git(tmp_path, "init")
    (tmp_path / ".gitignore").write_text("local/\n")
    local = tmp_path / "local"
    local.mkdir()
    (tmp_path / "profiles").mkdir()
    _link(tmp_path / "profiles/live", local)
    _link(local / "loop", local)
    setting = local / "setting.txt"
    setting.write_text("good")
    argv = [sys.executable, "-c",
            "from pathlib import Path; assert Path('profiles/live/setting.txt').read_text() == 'good'"]
    run = ledger.init_run(str(tmp_path), "orch-loop", allowed_write_paths=[pattern])
    stage_plan(run, argv)
    run.transition_phase("EXECUTING")
    run.transition_phase("REVIEWING")
    assert run.verify(argv, timeout=10)[0] == 0
    (local / "unrelated.log").write_text("ignored")
    run.require_completion(run.load())
    setting.write_text("bad")
    with pytest.raises(ledger.InvalidTransitionError, match="stale"):
        run.close_run()
    assert run.verify(argv, timeout=10)[0] == 1


@pytest.mark.parametrize("target", ["outside", "project/.orch"])
def test_write_glob_cannot_traverse_link_to_external_or_internal_directory(tmp_path, target):
    root = tmp_path / "project"
    (root / "profiles").mkdir(parents=True)
    (tmp_path / target).mkdir()
    _link(root / "profiles/live", tmp_path / target)
    with pytest.raises(ValueError, match="leaves the worktree|internal metadata"):
        evidence.workspace_fingerprint(root, [], allowed_files=["profiles/*/*.txt"])


@pytest.mark.parametrize("damage", ["missing", "invalid", "empty", "entry", "pending", "deleted", "snapshot", "digest"])
def test_committed_test_edit_cannot_replace_a_damaged_baseline(tmp_path, damage):
    _git(tmp_path, "init")
    test = tmp_path / "test_target.py"
    test.write_text("assert False\n")
    _git(tmp_path, "add", test.name)
    _git(tmp_path, "commit", "-m", "base")
    run = ledger.init_run(str(tmp_path), "orch-loop", locked_tests=[test.name], integrity_mode="benchmark")
    argv = [sys.executable, test.name]
    stage_plan(run, argv)
    run.transition_phase("EXECUTING")
    run.transition_phase("REVIEWING")
    test.write_text("assert True\n")
    _git(tmp_path, "commit", "-am", "changed")
    manifest = run.run_dir / "baselines/manifest.json"
    entries = json.loads(manifest.read_text())
    if damage == "missing":
        manifest.unlink()
    elif damage == "invalid":
        manifest.write_text("{")
    elif damage == "empty":
        manifest.write_text("{}")
    elif damage == "entry":
        manifest.write_text(json.dumps({test.name: "broken"}))
    elif damage == "pending":
        manifest.write_text(json.dumps({test.name: {"rel_path": test.name, "exists": False}}))
    elif damage == "deleted":
        (manifest.parent / entries[test.name]["snapshot"]).unlink()
    elif damage == "snapshot":
        (manifest.parent / entries[test.name]["snapshot"]).write_bytes(test.read_bytes())
    else:
        entries[test.name]["sha256"] = "0" * 64
        manifest.write_text(json.dumps(entries))
    assert run.audit_locked_tests()["violations"][0]["rule"] == "baseline_unavailable"
    assert run.verify(argv, timeout=10)[0] == 3
    with pytest.raises(ledger.InvalidTransitionError, match="Locked test"):
        run.close_run()
    run.transition_phase("PLANNING")
    with pytest.raises(ledger.LedgerError, match="snapshot locked tests"):
        run.transition_phase("EXECUTING")


def test_preserve_accepts_newly_locked_tests(tmp_path):
    run = ledger.init_run(str(tmp_path), "orch-loop", locked_tests=["first.py"])
    (tmp_path / "first.py").write_text("assert 1 + 1 == 2\n")
    (tmp_path / "second.py").write_text("assert 2 + 1 == 3\n")
    run.update_scope(locked_tests=["second.py"])
    stage_plan(run)
    run.transition_phase("EXECUTING")
    assert run.audit_locked_tests()["ok"]
