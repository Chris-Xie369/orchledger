"""SQLite WAL append-only shared message board with @mention addressing and stall detection."""

from __future__ import annotations

import re
import sqlite3
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

VALID_WORKER_STATES = ("waiting", "working", "blocked", "done")
MENTION_RE = re.compile(r"^\s*(@(?:group:)?[A-Za-z0-9_-]+)\b")


class BoardError(Exception):
    """Base error for shared message board operations."""


class MessageBoard:
    """Append-only SQLite WAL message board for multi-worker swarm coordination."""

    def __init__(self, db_path: Path, *, read_only: bool = False) -> None:
        self.db_path = Path(db_path).resolve()
        self.read_only = read_only
        if read_only:
            return
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        if self.read_only:
            conn = sqlite3.connect(self.db_path.as_uri() + "?mode=ro", uri=True, timeout=15.0)
            conn.row_factory = sqlite3.Row
            return conn
        conn = sqlite3.connect(str(self.db_path), timeout=15.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA busy_timeout=5000;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        return conn

    def _init_schema(self) -> None:
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS workers (
                    name TEXT PRIMARY KEY,
                    group_name TEXT NOT NULL DEFAULT 'workers',
                    state TEXT NOT NULL,
                    updated_at REAL NOT NULL,
                    detail TEXT NOT NULL DEFAULT ''
                );
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    sender TEXT NOT NULL,
                    recipient TEXT NOT NULL,
                    body TEXT NOT NULL,
                    created_at REAL NOT NULL
                );
                """
            )
            conn.execute("COMMIT;")
        except Exception:
            conn.execute("ROLLBACK;")
            raise
        finally:
            conn.close()

    def get_journal_mode(self) -> str:
        conn = self._connect()
        try:
            row = conn.execute("PRAGMA journal_mode;").fetchone()
            return str(row[0]).lower() if row else ""
        finally:
            conn.close()

    def register_worker(
        self,
        name: str,
        group_name: str = "workers",
        state: str = "waiting",
        detail: str = "",
        now: Optional[float] = None,
    ) -> Dict[str, Any]:
        if state not in VALID_WORKER_STATES:
            raise BoardError(
                "Invalid worker state '{0}'. Expected one of: {1}".format(
                    state, ", ".join(VALID_WORKER_STATES)
                )
            )
        ts = float(time.time() if now is None else now)
        clean_name = name.lstrip("@")
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            conn.execute(
                """
                INSERT INTO workers (name, group_name, state, updated_at, detail)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(name) DO UPDATE SET
                    group_name = excluded.group_name,
                    state = excluded.state,
                    updated_at = excluded.updated_at,
                    detail = excluded.detail;
                """,
                (clean_name, group_name, state, ts, detail),
            )
            conn.execute("COMMIT;")
        except Exception:
            conn.execute("ROLLBACK;")
            raise
        finally:
            conn.close()
        return {
            "name": clean_name,
            "group_name": group_name,
            "state": state,
            "updated_at": ts,
            "detail": detail,
        }

    def set_worker_state(
        self,
        name: str,
        state: str,
        detail: str = "",
        now: Optional[float] = None,
    ) -> Dict[str, Any]:
        if state not in VALID_WORKER_STATES:
            raise BoardError(
                "Invalid worker state '{0}'. Expected one of: {1}".format(
                    state, ", ".join(VALID_WORKER_STATES)
                )
            )
        clean_name = name.lstrip("@")
        ts = float(time.time() if now is None else now)
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            cur = conn.execute(
                "UPDATE workers SET state = ?, updated_at = ?, detail = ? WHERE name = ?;",
                (state, ts, detail, clean_name),
            )
            if cur.rowcount == 0:
                conn.execute(
                    "INSERT INTO workers (name, group_name, state, updated_at, detail) VALUES (?, 'workers', ?, ?, ?);",
                    (clean_name, state, ts, detail),
                )
            row = conn.execute(
                "SELECT name, group_name, state, updated_at, detail FROM workers WHERE name = ?;",
                (clean_name,),
            ).fetchone()
            conn.execute("COMMIT;")
            return dict(row)
        except Exception:
            conn.execute("ROLLBACK;")
            raise
        finally:
            conn.close()

    def list_workers(self) -> List[Dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT name, group_name, state, updated_at, detail FROM workers ORDER BY name ASC;"
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    @staticmethod
    def _normalize_recipient(recipient: Optional[str], body: str) -> str:
        if recipient:
            rec = recipient.strip()
            return rec if rec.startswith("@") else "@" + rec
        match = MENTION_RE.match(body or "")
        if match:
            return match.group(1)
        return "@all"

    def post(
        self,
        sender: str,
        body: str,
        recipient: Optional[str] = None,
        now: Optional[float] = None,
    ) -> Dict[str, Any]:
        clean_sender = sender.lstrip("@")
        target = self._normalize_recipient(recipient, body)
        ts = float(time.time() if now is None else now)
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            cur = conn.execute(
                "INSERT INTO messages (sender, recipient, body, created_at) VALUES (?, ?, ?, ?);",
                (clean_sender, target, body, ts),
            )
            msg_id = cur.lastrowid
            if cur.rowcount != 1 or msg_id is None:
                raise BoardError("Board did not confirm a new message.")
            conn.execute("COMMIT;")
            return {
                "id": msg_id,
                "sender": clean_sender,
                "recipient": target,
                "body": body,
                "created_at": ts,
            }
        except Exception:
            conn.execute("ROLLBACK;")
            raise
        finally:
            conn.close()

    def read(
        self,
        recipient: Optional[str] = None,
        group_name: Optional[str] = None,
        since_id: int = 0,
        limit: int = 100,
    ) -> List[Dict[str, Any]]:
        conn = self._connect()
        try:
            if not recipient and not group_name:
                rows = conn.execute(
                    "SELECT id, sender, recipient, body, created_at FROM messages WHERE id > ? ORDER BY id ASC LIMIT ?;",
                    (int(since_id), int(limit)),
                ).fetchall()
                return [dict(r) for r in rows]

            targets = ["@all"]
            if recipient:
                clean_rec = recipient.lstrip("@")
                targets.append("@" + clean_rec)
                if not group_name:
                    wrow = conn.execute(
                        "SELECT group_name FROM workers WHERE name = ?;", (clean_rec,)
                    ).fetchone()
                    if wrow:
                        group_name = str(wrow["group_name"])
            if group_name:
                clean_grp = group_name.lstrip("@")
                targets.append("@" + clean_grp)
                targets.append("@group:" + clean_grp)

            placeholders = ",".join("?" for _ in targets)
            params: List[Any] = [int(since_id)] + targets + [int(limit)]
            rows = conn.execute(
                "SELECT id, sender, recipient, body, created_at FROM messages WHERE id > ? AND recipient IN ({0}) ORDER BY id ASC LIMIT ?;".format(
                    placeholders
                ),
                params,
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def detect_stalls(
        self, timeout_seconds: float = 300.0, now: Optional[float] = None
    ) -> List[Dict[str, Any]]:
        """Return workers in 'working' or 'blocked' state silent longer than timeout_seconds."""
        ref_now = float(time.time() if now is None else now)
        conn = self._connect()
        try:
            rows = conn.execute(
                """
                SELECT w.name, w.group_name, w.state, w.updated_at, w.detail,
                       COALESCE(MAX(m.created_at), 0.0) AS last_message_at
                FROM workers w
                LEFT JOIN messages m ON m.sender = w.name
                WHERE w.state IN ('working', 'blocked')
                GROUP BY w.name, w.group_name, w.state, w.updated_at, w.detail
                ORDER BY w.name ASC;
                """
            ).fetchall()
            stalled: List[Dict[str, Any]] = []
            for row in rows:
                last_activity = max(float(row["updated_at"]), float(row["last_message_at"]))
                idle_seconds = ref_now - last_activity
                if idle_seconds >= float(timeout_seconds):
                    stalled.append(
                        {
                            "name": row["name"],
                            "group_name": row["group_name"],
                            "state": row["state"],
                            "idle_seconds": round(idle_seconds, 2),
                            "last_activity": last_activity,
                            "detail": row["detail"],
                        }
                    )
            return stalled
        finally:
            conn.close()
