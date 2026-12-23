"""Review explicit handoff notes locally and pin approved append-only revisions."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
from typing import Dict, Iterator, List, Optional, Tuple

from core import ledger, plan, role_context, role_memory

# This format applies only to a file the user selected. Never scan thread history.
_KINDS = {
    "anchor": "anchor", "锚点": "anchor",
    "decision": "decision", "决定": "decision", "决策": "decision",
    "update": "update", "更新": "update",
    "requirement": "requirement", "要求": "requirement",
    "todo": "todo", "待办": "todo", "done": "done", "已完成": "done",
}
_LINE = re.compile(r"^(?:[-*+] +)?(" + "|".join(_KINDS) + r")\s*[:：]\s*(.*)$", re.I)
_KEY = re.compile(r"[\w.-]{1,64}")


def _items(content: str, *, strict: bool) -> Iterator[Tuple[int, str, str, str]]:
    for lineno, raw in enumerate(content.splitlines(), 1):
        line = raw.strip()
        if not line:
            continue
        match = _LINE.fullmatch(line)
        if not match:
            if strict:
                raise ledger.LedgerError(f"Expected a marked note at line {lineno}.")
            continue
        kind = _KINDS[match[1].lower()]
        key, value = "", match[2].strip()
        if kind in ("anchor", "decision", "update"):
            key, _, value = value.partition("=")
            key, value = key.strip(), value.strip()
            if not _KEY.fullmatch(key):
                raise ledger.LedgerError(f"Expected name=value at line {lineno}.")
        if not value:
            raise ledger.LedgerError(f"Empty note value at line {lineno}.")
        yield lineno, kind, key, value


def _active(text: str) -> dict:
    decisions: Dict[str, str] = {}
    anchors: Dict[str, str] = {}
    tasks: Dict[str, bool] = {}
    requirements: Dict[str, None] = {}
    for n, kind, key, value in _items(text, strict=True):
        if kind == "anchor":
            role_memory._anchor(anchors, key, value)
        elif kind in ("decision", "update"):
            if kind == "decision" and key in decisions and decisions[key] != value:
                raise ledger.LedgerError(f"Use Update to replace a named decision at line {n}.")
            if kind == "update" and key not in decisions:
                raise ledger.LedgerError(f"Update has no prior decision at line {n}.")
            decisions[key] = value
        elif kind == "requirement":
            requirements[value] = None
        else:
            if kind == "done" and value not in tasks:
                raise ledger.LedgerError(f"Done has no matching TODO at line {n}.")
            tasks[value] = kind == "todo"
    if not (decisions or anchors or tasks or requirements):
        raise ledger.LedgerError("The handoff notes are empty.")
    return dict(anchors=anchors, requirements=list(requirements),
                decisions=[f"{k}={v}" for k, v in decisions.items()] +
                          [f"Done: {task}" for task, pending in tasks.items() if not pending],
                pending=[task for task, pending in tasks.items() if pending])


def missing(prompt: str, facts: dict) -> List[int]:
    """Check only explicitly marked, whole user lines against the latest values."""
    absent = []
    for n, kind, key, value in _items(prompt, strict=False):
        if kind == "anchor":
            ok = facts.get("anchors", {}).get(key) == value
        elif kind in ("decision", "update"):
            ok = f"{key}={value}" in facts.get("decisions", [])
        elif kind == "done":
            ok = f"Done: {value}" in facts.get("decisions", []) and value not in facts.get("pending", [])
        else:
            ok = value in facts.get("pending" if kind == "todo" else "requirements", [])
        if not ok:
            absent.append(n)
    return absent


def review(root: Path, name: str, prior: Optional[dict] = None) -> Tuple[dict, dict]:
    if not name or (os.sep == "/" and "\\" in name):
        raise ledger.LedgerError("Specify an exact workspace notes file.")
    canonical = plan.normalize_paths(root, [name])[0]
    raw = role_context._read(root, canonical, 256 * 1024)
    if prior:
        size = prior.get("bytes")
        if (type(size) is not int or size < 1 or size > len(raw) or canonical != prior.get("path")
                or hashlib.sha256(raw[:size]).hexdigest() != prior.get("sha256")
                or (size < len(raw) and raw[size-1:size] not in (b"\r", b"\n")
                    and raw[size:size+1] not in (b"\r", b"\n"))):
            raise ledger.LedgerError("Previously approved notes changed. Append new lines or review before --fresh.")
    facts = _active(raw.decode("utf-8-sig"))
    active = role_memory._encoded(facts)
    return dict(path=canonical, bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest(),
                active_bytes=len(active), active_sha256=hashlib.sha256(active).hexdigest(),
                counts={k: len(v) for k, v in facts.items()}), facts


def bind(root: Path, name: Optional[str], approval: Optional[str], prior: Optional[dict],
         fresh: bool, facts: dict, prompt: str) -> Tuple[dict, dict]:
    if name is None and not prior:
        if approval is not None:
            raise ledger.LedgerError("Specify --notes-file to approve notes.")
        return {}, facts
    path = name if name is not None else (prior or {})["path"]
    ref, items = review(root, path, None if fresh and name and approval else prior)
    if (approval is not None or ref != prior) and approval != ref["sha256"]:
        raise ledger.LedgerError("Review with notes --file, then pass --approve-notes with the exact SHA-256.")
    # Revisions of reviewed notes must never silently override independent
    # plan or pinned decisions, or mark an independently pending task done.
    previous = facts.get("decisions", [])
    for item in items["decisions"]:
        key, sep, _ = item.partition("=")
        if ((sep and _KEY.fullmatch(key) and any(v.startswith(key + "=") and item != v for v in previous))
                or (item.startswith("Done: ") and item[6:] in facts.get("pending", []))):
            raise ledger.LedgerError("Reviewed notes conflict with independent plan or pinned facts.")
    if any(f"Done: {item}" in previous for item in items["pending"]):
        raise ledger.LedgerError("Reviewed notes conflict with a completed plan or pinned task.")
    merged = role_memory.merge(facts, items)
    absent = missing(prompt, merged)
    if absent:
        raise ledger.LedgerError(f"Unrecorded or stale marked facts at prompt lines {absent[:8]}. "
                                 "Review the notes before dispatch.")
    return ref, merged
