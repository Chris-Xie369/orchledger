"""Unit tests for core/board.py (SQLite WAL, @mention addressing, 4-state lifecycle, stalls)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from core import board


def test_board_wal_mode_states_and_addressing(tmp_path: Path) -> None:
    mb = board.MessageBoard(tmp_path / "board.sqlite")
    assert mb.get_journal_mode() == "wal"

    mb.register_worker("worker-a", group_name="backend", state="waiting")
    mb.register_worker("worker-b", group_name="frontend", state="working")
    mb.set_worker_state("worker-a", "working", detail="implementing api")

    with pytest.raises(board.BoardError):
        mb.set_worker_state("worker-a", "invalid_state")

    m1 = mb.post("coordinator", "@all Kickoff wave 1")
    m2 = mb.post("coordinator", "@backend Focus on schema")
    m3 = mb.post("coordinator", "@worker-b Check UI")
    m4 = mb.post("worker-a", "@group:backend Schema updated")

    msgs_a = mb.read(recipient="worker-a")
    assert [m["id"] for m in msgs_a] == [m1["id"], m2["id"], m4["id"]]

    msgs_b_since = mb.read(recipient="worker-b", since_id=m1["id"])
    assert [m["id"] for m in msgs_b_since] == [m3["id"]]


def test_board_stall_detection(tmp_path: Path) -> None:
    mb = board.MessageBoard(tmp_path / "board.sqlite")
    mb.register_worker("silent-worker", state="working", now=1000.0)
    mb.register_worker("chatty-worker", state="working", now=1000.0)
    mb.register_worker("done-worker", state="done", now=1000.0)
    mb.register_worker("waiting-worker", state="waiting", now=1000.0)

    # Chatty worker posts a recent message at t=1250
    mb.post("chatty-worker", "@all Still making progress", now=1250.0)

    stalled = mb.detect_stalls(timeout_seconds=300.0, now=1350.0)
    assert len(stalled) == 1
    assert stalled[0]["name"] == "silent-worker"
    assert stalled[0]["idle_seconds"] == 350.0


def test_board_concurrent_posts_preserve_all_messages(tmp_path: Path) -> None:
    db_path = tmp_path / "concurrent.sqlite"
    mb = board.MessageBoard(db_path)

    def post_batch(worker_idx: int) -> None:
        local = board.MessageBoard(db_path)
        for i in range(10):
            local.post("worker-{0}".format(worker_idx), "@all msg {0}-{1}".format(worker_idx, i))

    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = [pool.submit(post_batch, idx) for idx in range(6)]
        for fut in futures:
            fut.result()

    all_msgs = mb.read(limit=100)
    assert len(all_msgs) == 60


def test_post_requires_confirmation_and_rolls_back_an_ignored_insert(tmp_path):
    import sqlite3

    path = tmp_path / "ignored.sqlite"
    mb = board.MessageBoard(path)
    with sqlite3.connect(path) as db:
        db.execute("CREATE TRIGGER ignore_message BEFORE INSERT ON messages BEGIN SELECT RAISE(IGNORE); END")
    db.close()
    with pytest.raises(board.BoardError, match="did not confirm"):
        mb.post("planner", "draft")
    assert mb.read() == []
    with sqlite3.connect(path) as db:
        db.execute("DROP TRIGGER ignore_message")
    db.close()
    result = mb.post("planner", "approved")
    assert len(mb.read()) == 1 and mb.read()[0]["id"] == result["id"]
