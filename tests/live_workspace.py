"""Lifecycle of billable test runs only. Never sweep the user's thread list or temp directory."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import codex_rpc, ledger, roles  # noqa: E402


def trial_call(project, invoke, *args):
    """Only the live test drivers opt in. Production init and close stay unchanged."""
    if args[0] == "init":
        args += ("--run-id", "trial-" + uuid.uuid4().hex)
    result = invoke(*args)
    if args[0] == "close" and result["run_id"].startswith("trial-"):
        archive(project, result["run_id"])
    return result


def _matching_thread(client, tid, cwd, run_id, role, archived):
    page = client.call("thread/list", includedThreadIds=[tid], cwd=str(cwd), archived=archived)
    if not page["data"]:
        return False
    thread, = page["data"]
    if (thread["id"] != tid or Path(thread["cwd"]) != cwd or thread["ephemeral"]
            or thread["status"]["type"] not in ("idle", "notLoaded")):
        raise ValueError("Unexpected or busy test thread.")
    # The opening message has the same run and role even in pre-0.4 comparison builds.
    lines = thread["preview"].splitlines()
    if len(lines) < 2 or not lines[0].startswith(("Read-only consultation.", "Use apply_patch to edit only")):
        raise ValueError("Missing test prompt.")
    opening = json.loads(lines[1])
    if opening.get("run") != run_id or opening.get("role") != role:
        raise ValueError("The thread does not belong to this trial role.")
    return True


def _check_last_turn(client, tid, turn_id):
    last, = client.call("thread/turns/list", threadId=tid, limit=1,
                        sortDirection="desc", itemsView="notLoaded")["data"]
    if last["status"] != "completed" or last["id"] != turn_id:
        raise ValueError("Test thread advanced or is incomplete.")


def _archive_threads(client, run, data):
    latest = {row["thread_id"]: row for row in data["turns"]}
    pending = []
    for tid, row in latest.items():
        if str(uuid.UUID(tid)) != tid or row["access"] not in ("read", "write"):
            raise ValueError("Invalid test thread record.")
        cwd = run.workspace_root
        if row["access"] == "write":
            cwd = run.run_dir / "roles" / ("write-" + data["instance"])
        if _matching_thread(client, tid, cwd, run.run_id, row["role"], True):
            continue
        if not _matching_thread(client, tid, cwd, run.run_id, row["role"], False):
            raise ValueError("Test thread not found in this Codex home.")
        _check_last_turn(client, tid, row["turn_id"])
        pending.append((tid, cwd, row["role"]))
    for tid, cwd, role in pending:
        # A user may have resumed this thread while we preflighted the others.
        _check_last_turn(client, tid, latest[tid]["turn_id"])
        client.call("thread/archive", threadId=tid)
        if not _matching_thread(client, tid, cwd, run.run_id, role, True):
            raise ValueError("Codex did not confirm the archive.")
    return len(pending)


def archive(project, run_id, *, finished_early=False):
    """Archive only a registered test's verified role threads, including replaced ones."""
    if not re.fullmatch(r"trial-[0-9a-f]{32}", run_id):
        raise ValueError("Expected a live test run ID.")
    run = ledger.RunLedger(project, run_id)
    roles._check_location(run)
    if not run.state_path.is_file():
        raise ValueError("Unknown trial.")
    with ledger._orch_lock(run.run_dir / "roles"):
        state = run.load()
        if (state["run_id"] != run_id or state["workspace_root"] != str(run.workspace_root)
                or state["active_mode"] != "orch-loop"):
            raise ValueError("Trial workspace mismatch.")
        if not state.get("role_instance") and (run.run_dir / "roles.json").exists():
            raise ValueError("Missing trial identity.")
        if not finished_early and state["phase"] != "COMPLETED":
            raise ValueError("Trial is still active.")
        data = roles._read(run, state)
        home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").resolve()
        for binding in data["bindings"].values():
            if binding.get("pending") or binding["key"]["home"] != str(home):
                raise ValueError("Unconfirmed test turn or changed Codex home. Preserve the trial.")
        if not data["turns"]:
            return 0
        if not re.fullmatch("[a-f0-9]{32}", data["instance"]):
            raise ValueError("Invalid staging identity.")
        with codex_rpc.connect(ROOT, 60) as client:
            count = _archive_threads(client, run, data)
    if count:
        print(f"Archived and verified {count} test sessions for {run_id}.", file=sys.stderr)
    return count


def scratch():
    """Archive verified trial threads before removing a live working copy."""
    return _scratch(loopback=False)


def loopback_scratch():
    """The offline smoke test owns a private Codex home inside this directory."""
    return _scratch(loopback=True)


@contextmanager
def _scratch(*, loopback):
    prefix = "orchledger-smoke-" if loopback else "orchledger-trial-"
    root = Path(tempfile.mkdtemp(prefix=prefix)).resolve()
    identity = root.lstat()

    def check_root():
        if root.resolve() != root or not os.path.samestat(identity, root.lstat()):
            raise ValueError("Scratch directory replaced.")

    try:
        yield root
    finally:
        try:
            if not loopback:
                check_root()
                # Trials use either project/ or arm/project/. Cover interruption
                # before close, without following linked checkouts into other runs.
                for pattern in ("*/.orch/runs/trial-*", "*/*/.orch/runs/trial-*"):
                    for path in root.glob(pattern):
                        if path.resolve() != path:
                            raise ValueError("Linked trial directory.")
                        archive(path.parents[2], path.name, finished_early=True)
            # Windows may briefly retain handles after the CLI exits. Never retry
            # archival or silently ignore a persistent lock or a changed directory.
            for attempt in range(7):
                check_root()
                try:
                    shutil.rmtree(root)
                    break
                except OSError as exc:
                    if attempt == 6 or getattr(exc, "winerror", None) not in (5, 32, 33, 145):
                        raise
                    time.sleep(.1 * 2 ** attempt)
        except BaseException:
            print(f"Check trial cleanup manually: {root}", file=sys.stderr)
            raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Retry archival for one known test, without deleting files.")
    parser.add_argument("project", type=Path)
    parser.add_argument("run_id")
    parser.add_argument("--abandon", action="store_true", help="Archive an unfinished trial you will not resume")
    options = parser.parse_args()
    count = archive(options.project, options.run_id, finished_early=options.abandon)
    print(json.dumps({"archived": count}))
