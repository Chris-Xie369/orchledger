"""The executor can publish changes only to explicitly staged execution files."""
import json
import os
import stat
from pathlib import Path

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


def test_staging_retries_transient_windows_lock_without_replaying_edit(execution, tmp_path, monkeypatch):
    remove = role_edit.shutil.rmtree
    attempts = []

    def locked(path):
        attempts.append(path)
        if len(attempts) == 1:
            # rmtree has already unlinked the file when Windows rejects rmdir.
            (path / "src/task.py").unlink()
            error = PermissionError("directory in use")
            error.winerror = 32
            raise error
        remove(path)

    monkeypatch.setattr(role_edit.shutil, "rmtree", locked)
    with role_edit.stage(*execution, "src/task.py") as edit:
        (edit.root / edit.name).write_bytes(b"accepted")
        assert edit.apply()
    assert (tmp_path / edit.name).read_bytes() == b"accepted"
    assert attempts == [edit.root, edit.root] and not edit.root.exists()
    with role_edit.stage(*execution, "src/task.py") as resumed:
        assert resumed.root == edit.root and not resumed.apply()


def test_staging_preserves_replaced_directory_after_sharing_violation(execution, tmp_path, monkeypatch):
    def locked(path):
        path.rename(tmp_path / "saved")
        path.mkdir()
        (path / "keep").touch()
        error = PermissionError("directory in use")
        error.winerror = 32
        raise error

    monkeypatch.setattr(role_edit.shutil, "rmtree", locked)
    with pytest.raises(ledger.LedgerError, match="replaced"):
        with role_edit.stage(*execution, "src/task.py") as edit:
            pass
    assert (edit.root / "keep").exists()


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


@pytest.fixture
def targets(execution, tmp_path):
    names = ["src/alpha.py", "src/lib/beta.py", "src/lib/gamma.py", "src/task.py"]
    for name in names[:-1]:
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_bytes(b"original\r\n")
    return names


def test_stage_many_shares_parent_directories_and_publishes_only_changes(execution, targets, tmp_path):
    with role_edit.stage_many(*execution, ["./" + name for name in reversed(targets)]) as edit:
        assert edit.names == targets
        assert sorted(p.relative_to(edit.root).as_posix() for p in edit.root.rglob("*") if p.is_file()) == targets
        assert not edit.apply(confirmed_paths=[])
        for name in targets[1:]:
            (edit.root / name).write_text(name)
            assert (tmp_path / name).read_bytes() == b"original\r\n"
        assert edit.apply(confirmed_paths=targets[1:]) == targets[1:]
    assert not edit.root.exists()
    assert (tmp_path / targets[0]).read_bytes() == b"original\r\n"
    assert all((tmp_path / name).read_text() == name for name in targets[1:])
    assert not list(tmp_path.rglob(".orch-edit-*"))


@pytest.mark.parametrize("names", [
    [], ["src/task.py", "./src/task.py"], ["src/task.py", "src/locked.py"],
    ["src/secret.py", "src/task.py"], ["src/task.py", "outside.py"], ["src/task.py", "src/unknown"],
    [f"src/{i}.py" for i in range(9)],
])
def test_stage_many_rejects_entire_invalid_selection(execution, names):
    with pytest.raises(ledger.LedgerError), role_edit.stage_many(*execution, names):
        pytest.fail("Staged a partially invalid selection")


def test_stage_many_allows_eight_files(execution, tmp_path):
    names = [f"src/{i}.py" for i in range(8)]
    for name in names:
        (tmp_path / name).write_text("old")
    with role_edit.stage_many(*execution, names) as edit:
        for name in names:
            (edit.root / name).write_text("new")
        assert edit.apply() == names
    assert all((tmp_path / name).read_text() == "new" for name in names)


@pytest.mark.parametrize("failure", ["extra", "deleted", "tamper", "unconfirmed", "linked", "concurrent"])
def test_stage_many_validates_entire_tree_before_replacing_anything(execution, targets, tmp_path, failure, monkeypatch):
    def unexpected(*args):
        pytest.fail("Wrote a file before all checks passed")

    monkeypatch.setattr(os, "replace", unexpected)
    with pytest.raises(ledger.LedgerError), role_edit.stage_many(*execution, targets) as edit:
        (edit.root / targets[0]).write_text("changed")
        last = edit.root / targets[-1]
        if failure == "extra":
            (edit.root / "src/lib/unexpected").mkdir()
        elif failure == "deleted":
            last.unlink()
        elif failure == "tamper":
            (edit.root / "src/lib").rename(edit.root / "src/renamed")
        elif failure == "unconfirmed":
            last.write_text("unconfirmed")
        elif failure == "linked":
            last.unlink()
            try:
                os.link(edit.root / targets[0], last)
            except OSError:
                pytest.skip("Hardlinks unsupported")
        elif failure == "concurrent":
            # An untouched staged file is still an input to the edit.
            (tmp_path / targets[-1]).write_text("newer")
        edit.apply(confirmed_paths=[targets[0]])
    assert (tmp_path / targets[0]).read_bytes() == b"original\r\n"


@pytest.mark.parametrize("failure", ["io_error", "future_source", "published_source", "published_alias"])
def test_stage_many_rolls_back_prior_replacements_without_clobbering_edits(
        execution, targets, tmp_path, monkeypatch, failure):
    real_replace = os.replace
    paths = [tmp_path / name for name in targets]
    original_modes = [stat.S_IMODE(p.stat().st_mode) for p in paths]
    replaced = []

    def replace(temp, dest):
        dest = Path(dest)
        if dest == paths[2]:
            if failure == "published_source":
                paths[0].write_text("newer")
            elif failure == "published_alias":
                unrelated = tmp_path / "newer"
                unrelated.write_text("change")
                real_replace(unrelated, paths[0])
            raise OSError("simulated publication failure")
        real_replace(temp, dest)
        replaced.append(dest)
        if failure == "future_source" and dest == paths[1] and paths[1].read_text() == "change":
            paths[2].write_text("newer")

    monkeypatch.setattr(os, "replace", replace)
    with pytest.raises(ledger.LedgerError) as error, role_edit.stage_many(*execution, targets) as edit:
        for name in targets:
            (edit.root / name).write_text("change")
        edit.apply()
    assert replaced[:2] == paths[:2]
    if failure.startswith("published"):
        assert "Rollback incomplete" in str(error.value) and targets[0] in str(error.value)
        assert paths[0].read_text() == ("newer" if failure == "published_source" else "change")
        assert replaced[2:] == [paths[1]]
    else:
        assert replaced[2:] == [paths[1], paths[0]]
        assert paths[0].read_bytes() == b"original\r\n"
        assert [stat.S_IMODE(p.stat().st_mode) for p in paths] == original_modes
    assert paths[1].read_bytes() == paths[3].read_bytes() == b"original\r\n"
    assert paths[2].read_bytes() == (b"newer" if failure == "future_source" else b"original\r\n")
    assert not list(tmp_path.rglob(".orch-edit-*"))
