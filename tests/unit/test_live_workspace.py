"""No host or provider access. All session records below are disposable fixtures."""
from contextlib import nullcontext
import json
import uuid

import pytest

from core import ledger
import live_workspace as live


class Host:
    def __init__(self):
        self.threads = {}
        self.archived = set()
        self.latest = {}
        self.fail = None

    def call(self, method, **params):
        if method == "thread/list":
            assert "cwd" not in params and params["modelProviders"] == []
            tid, = params["includedThreadIds"]
            row = self.threads.get(tid)
            if not row or (tid in self.archived) != params["archived"]:
                return {"data": []}
            return {"data": [row]}
        tid = params["threadId"]
        if method == "thread/turns/list":
            assert params["itemsView"] == "notLoaded" and params["limit"] == 1
            return {"data": [self.latest[tid]]}
        assert method == "thread/archive" and tid not in self.archived
        if self.fail == tid:
            raise RuntimeError("offline")
        self.archived.add(tid)
        return {}


@pytest.fixture
def host(monkeypatch, tmp_path):
    host = Host()
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    monkeypatch.setattr(live.codex_rpc, "connect", lambda *_: nullcontext(host))
    return host


def setup(project, host):
    project.mkdir()
    initial = live.trial_call(project, lambda *args: ledger.init_run(
        str(project), "orch-loop", run_id=args[-1]).load(), "init")
    run = ledger.RunLedger(project, initial["run_id"])
    state = run.load()
    instance = state["role_instance"] = uuid.uuid4().hex
    data = dict(turns=[], bindings={}, instance=instance, run_id=run.run_id, workspace=str(run.workspace_root))
    for role in ("planner", "executor", "planner"):
        write = role == "executor"
        tid, turn = str(uuid.uuid4()), str(uuid.uuid4())
        cwd = run.run_dir / "roles" / ("write-" + instance) if write else run.workspace_root
        info = json.dumps({"run": run.run_id, "role": role})
        intro = "Use apply_patch to edit only here" if write else "Read-only consultation."
        host.threads[tid] = dict(id=tid, cwd=str(cwd), status={"type": "notLoaded"},
                                 ephemeral=False, preview=intro + "\n" + info)
        host.latest[tid] = dict(id=turn, status="completed")
        data["turns"].append(dict(thread_id=tid, turn_id=turn, role=role, access="write" if write else "read"))
        data["bindings"][role] = dict(thread_id=tid, key=dict(home=live.os.environ["CODEX_HOME"]))
    ledger._atomic_write_json(run.run_dir / "roles.json", data)
    run._save(state)
    return run


def test_trial_close_and_retry(host, tmp_path):
    run = setup(tmp_path / "checkout", host)
    with pytest.raises(ValueError, match="still active"):
        live.archive(run.workspace_root, run.run_id)
    state = run.load()
    state["phase"] = "COMPLETED"
    run._save(state)
    ids = list(host.threads)
    host.fail = ids[1]
    with pytest.raises(RuntimeError, match="offline"):
        live.trial_call(run.workspace_root, lambda *_: state, "close", "--brief")
    assert host.archived == {ids[0]}
    host.fail = None
    assert live.archive(run.workspace_root, run.run_id) == 2
    assert live.archive(run.workspace_root, run.run_id) == 0
    assert host.archived == set(ids) and run.state_path.exists()


@pytest.mark.parametrize("problem", ["wrong_id", "wrong_project", "wrong_run", "advanced", "busy", "missing", "pending", "home"])
def test_refuse_before_archiving_any_thread(host, tmp_path, monkeypatch, problem):
    run = setup(tmp_path / "p", host)
    last = list(host.threads)[-1]
    row = host.threads[last]
    if problem == "wrong_id":
        row["id"] = str(uuid.uuid4())
    elif problem == "wrong_project":
        row["cwd"] = str(tmp_path)
    elif problem == "wrong_run":
        row["preview"] = row["preview"].replace(run.run_id, "other")
    elif problem == "advanced":
        host.latest[last]["id"] = "later"
    elif problem == "busy":
        row["status"] = {"type": "active"}
    elif problem == "missing":
        del host.threads[last]
    elif problem == "pending":
        path = run.run_dir / "roles.json"
        data = json.loads(path.read_bytes())
        data["bindings"]["planner"]["pending"] = True
        ledger._atomic_write_json(path, data)
    else:
        monkeypatch.setenv("CODEX_HOME", str(tmp_path / "other"))
    with pytest.raises(ValueError):
        live.archive(run.workspace_root, run.run_id, finished_early=True)
    assert not host.archived and run.state_path.exists()


def test_no_production_sweep(host, tmp_path):
    normal = ledger.init_run(str(tmp_path), "orch-loop")
    with pytest.raises(ValueError, match="live test"):
        live.archive(tmp_path, normal.run_id, finished_early=True)
    assert not host.archived
    with pytest.raises(ValueError):
        live.archive(tmp_path, "../other")


@pytest.mark.parametrize("nested", [False, True])
def test_interrupt_archives_before_removing_scratch(host, tmp_path, nested):
    sentinel = tmp_path / "keep"
    sentinel.write_text("keep")
    with pytest.raises(KeyboardInterrupt):
        with live.scratch() as folder:
            if nested:
                (folder / "arm").mkdir()
            setup(folder / ("arm/checkout" if nested else "checkout"), host)
            raise KeyboardInterrupt
    assert not folder.exists() and len(host.archived) == 3 and sentinel.is_file()


def test_preserve_scratch_on_archive_failure(host, tmp_path, monkeypatch):
    monkeypatch.setattr(live.tempfile, "tempdir", str(tmp_path))
    with pytest.raises(RuntimeError, match="offline"):
        with live.scratch() as folder:
            run = setup(folder / "checkout", host)
            host.fail = next(iter(host.threads))
    assert run.state_path.exists()


def test_preserve_replacement_directory(tmp_path, monkeypatch):
    monkeypatch.setattr(live.tempfile, "tempdir", str(tmp_path))
    with pytest.raises(ValueError, match="replaced"):
        with live.scratch() as folder:
            folder.rename(tmp_path / "original")
            folder.mkdir()
            (folder / "mine").touch()
    assert (folder / "mine").is_file()


@pytest.mark.parametrize("change", ["last_turn", "busy"])
def test_thread_resumed_during_preflight_is_not_archived(tmp_path, host, monkeypatch, change):
    run = setup(tmp_path / "checkout", host)
    first, _, last = host.threads
    original = host.call

    def race(method, **params):
        if method == "thread/turns/list" and params["threadId"] == last:
            if change == "last_turn":
                host.latest[first]["id"] = "manual"
            else:
                host.threads[first]["status"]["type"] = "active"
        return original(method, **params)

    monkeypatch.setattr(host, "call", race)
    with pytest.raises(ValueError, match="advanced|busy"):
        live.archive(run.workspace_root, run.run_id, finished_early=True)
    assert not host.archived


@pytest.mark.parametrize("fixture", ["scratch", "loopback_scratch"])
def test_windows_handle_released_after_archive(tmp_path, host, monkeypatch, fixture):
    monkeypatch.setattr(live.tempfile, "tempdir", str(tmp_path))
    remove = live.role_edit.shutil.rmtree
    attempts = []

    def release_late(path):
        attempts.append(path)
        if len(attempts) == 1:
            error = PermissionError("sharing violation")
            error.winerror = 32
            raise error
        remove(path)

    monkeypatch.setattr(live.role_edit.shutil, "rmtree", release_late)
    with getattr(live, fixture)() as folder:
        setup(folder / "checkout", host)
    assert attempts == [folder, folder] and not folder.exists()
    # The loopback smoke test has a private CODEX_HOME. Never contact the real one.
    assert len(host.archived) == (3 if fixture == "scratch" else 0)


def test_cleanup_rechecks_ownership_on_retry(tmp_path, monkeypatch):
    monkeypatch.setattr(live.tempfile, "tempdir", str(tmp_path))

    def replace(path):
        path.rename(tmp_path / "original")
        path.mkdir()
        (path / "mine").touch()
        error = PermissionError("sharing violation")
        error.winerror = 32
        raise error

    monkeypatch.setattr(live.role_edit.shutil, "rmtree", replace)
    with pytest.raises(ValueError, match="replaced"):
        with live.scratch() as folder:
            pass
    assert (folder / "mine").is_file()


def test_loopback_owns_only_its_child_of_the_runner_directory(tmp_path):
    marker = tmp_path / "keep"
    marker.write_bytes(b"untouched")
    with live.loopback_scratch(tmp_path) as folder:
        assert folder.parent == tmp_path.resolve()
        (folder / "project").mkdir()
    assert not folder.exists() and marker.read_bytes() == b"untouched"


@pytest.mark.parametrize("winerror, retries", [(32, 6), (None, 0)])
def test_persistent_lock_is_reported(tmp_path, monkeypatch, capsys, winerror, retries):
    monkeypatch.setattr(live.tempfile, "tempdir", str(tmp_path))
    delays = []
    monkeypatch.setattr(live.role_edit.time, "sleep", delays.append)

    def locked(path):
        error = PermissionError("locked")
        error.winerror = winerror
        raise error

    monkeypatch.setattr(live.role_edit.shutil, "rmtree", locked)
    with pytest.raises(PermissionError, match="locked"):
        with live.loopback_scratch() as folder:
            pass
    assert len(delays) == retries and folder.is_dir()
    assert str(folder) in capsys.readouterr().err
