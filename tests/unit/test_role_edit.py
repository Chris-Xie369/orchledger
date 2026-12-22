"""An executor can publish a change only to its single staged execution file."""
import json
import os
import stat

import pytest

from conftest import stage_plan
from core import ledger, role_edit


@pytest.fixture
def execution(tmp_path):
    (tmp_path / "src").mkdir()
    for name in ("src/task.py", "src/locked.py", "src/secret.py", "outside.py"):
        (tmp_path / name).write_bytes(b"original\r\n")
    run = ledger.init_run(str(tmp_path), "orch-loop", locked_tests=["src/locked.py"],
                          allowed_write_paths=["src/*", "plan.json"])
    stage_plan(run)
    plan = json.loads((run.run_dir / "artifacts/plan.json").read_text())
    plan["scope"]["forbidden_files"] = ["src/secret*"]
    (tmp_path / "plan.json").write_text(json.dumps(plan))
    run.update_scope(plan_path="plan.json")
    state = run.transition_phase("EXECUTING")
    state["role_instance"] = "a" * 32
    return run, state


def test_execution_uses_one_disposable_copy_at_a_stable_path(execution, tmp_path):
    run, state = execution
    target = tmp_path / "src/task.py"
    target.chmod(0o750)
    mode = stat.S_IMODE(target.stat().st_mode)
    with role_edit.stage(run, state, "./src/task.py") as edit:
        root = edit.root
        assert edit.name == "src/task.py"
        assert [p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()] == [edit.name]
        copy = root / edit.name
        assert copy.read_bytes() == target.read_bytes()
        copy.write_text("改动\n", encoding="utf-8")
        assert target.read_bytes() == b"original\r\n"
        assert edit.apply() is True
    assert target.read_text(encoding="utf-8") == "改动\n"
    assert stat.S_IMODE(target.stat().st_mode) == mode
    assert not root.exists()
    with role_edit.stage(run, state, "src/task.py") as edit:
        assert edit.root == root
        assert edit.apply() is False
    assert not root.exists()


@pytest.mark.parametrize("name", ["outside.py", "plan.json", "src/locked.py", "src/secret.py",
                                  "src/../src/task.py", ".orch/active_run.json", "src/.git/config",
                                  "src/*", "src/absent.py"])
def test_refuse_protected_or_unscoped_file(execution, name):
    with pytest.raises(ledger.LedgerError), role_edit.stage(*execution, name):
        pytest.fail("Opened an invalid execution workspace")


@pytest.mark.parametrize("failure", ["extra", "deleted", "invalid", "nul", "large", "concurrent", "replaced"])
def test_reject_unexpected_output_and_concurrent_source_changes(execution, tmp_path, failure):
    target = tmp_path / "src/task.py"
    with pytest.raises(ledger.LedgerError), role_edit.stage(*execution, "src/task.py") as edit:
        copy = edit.root / edit.name
        copy.write_bytes(b"modified")
        if failure == "extra":
            (edit.root / "other.txt").write_bytes(b"extra")
        elif failure == "deleted":
            copy.unlink()
        elif failure == "invalid":
            copy.write_bytes(b"\xff")
        elif failure == "nul":
            copy.write_bytes(b"binary\x00")
        elif failure == "large":
            copy.write_bytes(b"x" * (1024 * 1024 + 1))
        elif failure == "concurrent":
            target.write_bytes(b"concurrent")
        elif failure == "replaced":
            replacement = tmp_path / "other"
            replacement.write_bytes(target.read_bytes())
            replacement.replace(target)
        edit.apply()
    assert not edit.root.exists()
    assert target.read_bytes() == (b"concurrent" if failure == "concurrent" else b"original\r\n")


def test_no_cleanup_of_preexisting_directory(execution):
    run, state = execution
    root = run.run_dir / "roles" / ("write-" + state["role_instance"])
    root.mkdir(parents=True)
    (root / "keep").write_text("user data")
    with pytest.raises(ledger.LedgerError), role_edit.stage(*execution, "src/task.py"):
        pytest.fail("Opened a pre-existing staging directory")
    assert (root / "keep").read_text() == "user data"


def test_locked_test_alias_cannot_be_overwritten(execution, tmp_path):
    alias = tmp_path / "src/locked.py"
    alias.unlink()
    try:
        alias.symlink_to(tmp_path / "src/task.py")
    except OSError:
        pytest.skip("Host does not permit symbolic links")
    with pytest.raises(ledger.LedgerError), role_edit.stage(*execution, "src/task.py"):
        pytest.fail("Staged a protected test through its target")


@pytest.mark.skipif(os.name == "nt", reason="POSIX mode change")
def test_concurrent_mode_change_aborts_publication(execution, tmp_path):
    target = tmp_path / "src/task.py"
    with pytest.raises(ledger.LedgerError), role_edit.stage(*execution, "src/task.py") as edit:
        (edit.root / edit.name).write_bytes(b"changed")
        target.chmod(stat.S_IMODE(target.stat().st_mode) ^ stat.S_IXUSR)
        edit.apply()
    assert target.read_bytes() == b"original\r\n"


@pytest.mark.parametrize("link", ["source", "output", "parent", "hardlink"])
def test_linked_files_cannot_redirect_writes(execution, tmp_path, link):
    protected = tmp_path / "src/locked.py"
    try:
        if link == "source":
            (tmp_path / "src/symlink").symlink_to(protected)
        if link == "hardlink":
            os.link(protected, tmp_path / "src/symlink")
    except OSError:
        pytest.skip("Host does not permit links")
    name = "src/symlink" if link in ("source", "hardlink") else "src/task.py"
    with pytest.raises(ledger.LedgerError), role_edit.stage(*execution, name) as edit:
        assert link in ("parent", "output")
        copy = edit.root / name
        copy.unlink()
        try:
            if link == "parent":
                copy.parent.rmdir()
                copy.parent.symlink_to(tmp_path / "src", target_is_directory=True)
            else:
                copy.symlink_to(protected)
        except OSError:
            pytest.skip("Host does not permit symbolic links")
        edit.apply()
    assert protected.read_bytes() == (tmp_path / "src/task.py").read_bytes() == b"original\r\n"
