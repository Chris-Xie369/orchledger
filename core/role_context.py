"""Send approved reference files once per confirmed thread and content revision."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import stat
from typing import Dict, List, Optional, Tuple

from core import ledger, plan, role_delta, role_focus, role_imports


_LIMIT = 256 * 1024


def _read(root: Path, name: str, remaining: int) -> bytes:
    path = root
    for part in Path(name).parts:
        # Reject alternate spellings on case-insensitive filesystems.
        if (part.lower() in (".git", ".orch") or ":" in part or part not in os.listdir(path)
                or (path / part).is_symlink()):
            raise ledger.LedgerError("Use exact workspace reference names outside .git and .orch without links.")
        path = path / part
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or path.resolve(strict=True) != path:
        raise ledger.LedgerError("A synced reference must be an unlinked regular file.")
    with path.open("rb") as stream:
        if not os.path.samestat(info, os.fstat(stream.fileno())):
            raise ledger.LedgerError("Reference changed while opening.")
        raw = stream.read(remaining + 1)
    if len(raw) > remaining:
        raise ledger.LedgerError("Synced references exceed 256 KiB in total.")
    if b"\0" in raw:
        raise ledger.LedgerError("Synced references must be UTF-8 text.")
    return raw


def sync(root: Path, files: List[str], previous: dict, *, query: Optional[str] = None,
         candidates: Optional[List[str]] = None) -> Tuple[str, dict, dict]:
    """Pass {} unless resuming a confirmed turn on the same role thread.

    Save only the returned manifest after the turn is accepted. Omitted files
    drop out of the manifest, so reselecting them always sends full content.
    Counts refer to original bytes, including line endings, not tokens.
    """
    message, manifest, stats, _ = _sync(root, files, previous, None, query=query, candidates=candidates)
    return message, manifest, stats


def incremental(root: Path, files: List[str], previous: dict, indexes: dict, *,
                receipt_bytes: int = 0, query: Optional[str] = None,
                candidates: Optional[List[str]] = None) -> Tuple[str, dict, dict, dict]:
    """Allow compact updates only against indexes from the same confirmed turn."""
    return _sync(root, files, previous, indexes if isinstance(indexes, dict) else {}, receipt_bytes, query, candidates)


def _sync(root: Path, files: List[str], previous: dict, indexes: Optional[dict],
          receipt_bytes: int = 0, query: Optional[str] = None,
          candidates: Optional[List[str]] = None) -> Tuple[str, dict, dict, dict]:
    if not isinstance(previous, dict) or any(
            not isinstance(k, str) or not k or not isinstance(v, str) or not re.fullmatch("[a-f0-9]{64}", v)
            for k, v in previous.items()):
        raise ledger.LedgerError("Invalid reference manifest.")
    if candidates and (query is None or not isinstance(candidates, list) or not isinstance(files, list)):
        raise ledger.LedgerError("Candidate files require an on-demand query and explicit paths.")
    required = len(files) if isinstance(files, list) else 0
    if candidates:
        files = files + candidates
    # On POSIX a backslash can be a literal filename character. Do not let
    # scope normalization turn such a request into a different file.
    if not isinstance(files, list) or any(not isinstance(p, str) or not p.strip()
                                         or (os.sep == "/" and "\\" in p) for p in files):
        raise ledger.LedgerError("Specify explicit workspace reference files.")
    stats: dict = dict(sent_files=0, reused_files=0, sent_bytes=0, reused_bytes=0)
    if query is not None:
        stats.update(source_sha256={}, source_bytes=0, omitted_bytes=0, focused_files=0)
    if candidates:
        stats.update(candidate_files=len(candidates), excluded_files=0, excluded_bytes=0)
    if indexes is not None:
        stats.update(delta_files=0, delta_bytes=0, delta_source_bytes=0, saved_bytes=0)
    manifest: Dict[str, str] = {}
    next_indexes: Dict[str, dict] = {}
    capacity = 8192
    patches: Dict[str, str] = {}
    parts: Dict[str, str] = {}
    remaining = _LIMIT
    try:
        names = plan.normalize_paths(root, files)
        if len(names) != len(files):
            raise ledger.LedgerError("Specify each synced reference once.")
        sources: Dict[str, bytes] = {}
        for name in names:
            raw = _read(root, name, remaining)
            remaining -= len(raw)
            sources[name] = raw
        views = sources
        if query is not None:
            for name, raw in sources.items():
                raw.decode("utf-8")
                stats["source_sha256"][name] = hashlib.sha256(raw).hexdigest()
                stats["source_bytes"] += len(raw)
            if candidates or sum(n.endswith(".py") for n in names) > 1:
                roots = names[:required] + [n for n in names[required:] if role_focus.matches(n, sources[n], query)]
                views, links = role_imports.resolve(sources, roots, query)
                stats.update(links)
                if candidates:
                    excluded = sources.keys() - views.keys()
                    stats.update(excluded_files=len(excluded), excluded_bytes=sum(len(sources[n]) for n in excluded))
            else:
                views = {name: role_focus.select(name, raw, query) for name, raw in sources.items()}
            stats["focused_files"] = sum(sources[name] != view for name, view in views.items())
            stats["omitted_bytes"] = stats["source_bytes"] - sum(map(len, views.values()))
        for name, raw in views.items():
            content = raw.decode("utf-8")
            digest = manifest[name] = hashlib.sha256(raw).hexdigest()
            label = json.dumps(name, ensure_ascii=False)
            full = "Current reference " + label + "\n" + content
            parts[name] = full
            patch = ""
            if indexes is not None:
                full_size = len(full.encode())
                patch, index = role_delta.update(name, raw, digest, previous.get(name), indexes.get(name, {}),
                                                 capacity, full_size)
                if index:
                    next_indexes[name] = index
                    capacity -= len(index["lines"])
            if patch:
                patches[name] = patch
                size = len(patch.encode())
                stats["delta_files"] += 1
                stats["delta_bytes"] += size
                stats["delta_source_bytes"] += len(raw)
                stats["saved_bytes"] += full_size - size
            elif previous.get(name) == digest:
                parts[name] = "Unchanged, reuse prior reference " + label
                stats["reused_files"] += 1
                stats["reused_bytes"] += len(raw)
            else:
                stats["sent_files"] += 1
                stats["sent_bytes"] += len(raw)
    except (OSError, ValueError, RuntimeError) as exc:
        raise ledger.LedgerError("Cannot read a synced UTF-8 workspace reference.") from exc
    if candidates and not manifest:
        raise ledger.LedgerError("No candidate matched. Name a path or symbol or provide a required --sync-file.")
    # One receipt covers every patch. Reuse these exact bytes on fallback and
    # reset only the indexes whose whole files will now be sent.
    if patches and stats["saved_bytes"] <= receipt_bytes:
        for name in patches:
            next_indexes[name] = role_delta.make_index(name, manifest[name], next_indexes[name]["lines"])
        patches.clear()
        stats["sent_files"] += stats["delta_files"]
        stats["sent_bytes"] += stats["delta_source_bytes"]
        stats.update(delta_files=0, delta_bytes=0, delta_source_bytes=0, saved_bytes=0)
    # Put all machine-readable records ahead of any free-form file content.
    records = list(patches.values()) + [part for name, part in parts.items() if name not in patches]
    message = role_delta.HEADER + "\n".join(records) if records else ""
    if query is not None:
        stats["view_sha256"] = manifest.copy()
    return message, manifest, stats, next_indexes
