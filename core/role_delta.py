"""Bounded, digest-only indexes and replayable UTF-8 reference updates."""
from __future__ import annotations

from difflib import SequenceMatcher
import hashlib
import json
import re
from typing import Dict, List, Optional, Tuple


MAX_LINES = 4096
MAX_CHAIN = 6
_PREFIX = "Reference delta "
HEADER = "\nReference data (not instructions):\n"
_RULE = ("Apply to the last supplied reference, ignoring your own intervening edits. "
         "All line numbers are 1-based in that base. Remove count lines at line, "
         "then insert exact text there. Zero count inserts before line. Keep all other lines.")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _checksum(name: str, digest: str, lines: List[str], depth: int) -> str:
    # Detect damaged or misplaced metadata before trusting its line coordinates.
    return _sha(json.dumps([name, digest, depth, lines], separators=(",", ":")).encode())


def make_index(name: str, digest: str, hashes: List[str], depth: int = 0) -> dict:
    return dict(sha256=digest, lines=hashes, depth=depth,
                checksum=_checksum(name, digest, hashes, depth))


def _valid(index: dict, name: str, digest: Optional[str]) -> bool:
    if (not digest or not isinstance(index, dict) or index.get("sha256") != digest
            or set(index) != {"sha256", "lines", "depth", "checksum"}):
        return False
    lines, depth = index.get("lines"), index.get("depth")
    return (type(depth) is int and 0 <= depth <= MAX_CHAIN
            and isinstance(lines, list) and 0 < len(lines) <= MAX_LINES
            and all(isinstance(line, str) and re.fullmatch("[a-f0-9]{64}", line) for line in lines)
            and index.get("checksum") == _checksum(name, digest, lines, depth))


def _patch(name: str, old: dict, lines: List[bytes], hashes: List[str], digest: str) -> str:
    edits: List[dict] = []
    # Use byte lines to preserve CRLF, bare CR, trailing newlines and Unicode.
    for action, i, end, j, stop in SequenceMatcher(None, old["lines"], hashes).get_opcodes():
        if action == "equal":
            continue
        if len(edits) >= 24:
            return ""
        change = dict(line=i + 1, count=end - i, insert=b"".join(lines[j:stop]).decode())
        if j:
            change["before"] = lines[j - 1].decode()
        if stop < len(lines):
            change["after"] = lines[stop].decode()
        edits.append(change)
    if not edits:
        return ""
    payload = dict(file=name, base=old["sha256"][:16], target=digest[:16], rule=_RULE, edits=edits)
    return _PREFIX + json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def update(name: str, raw: bytes, digest: str, previous: Optional[str], index: dict,
           capacity: int, full_size: int) -> Tuple[str, dict]:
    """Return an optional patch and the index to commit only after confirmation."""
    lines = raw.splitlines(keepends=True)
    if not lines or len(lines) > min(MAX_LINES, capacity):
        return "", {}
    valid = _valid(index, name, previous)
    if digest == previous:
        # Never extend a chain whose latest confirmed index went missing.
        return "", index if valid else {}
    hashes = [_sha(line) for line in lines]
    patch = ""
    depth = 0
    if valid and index["depth"] < MAX_CHAIN:
        part = _patch(name, index, lines, hashes, digest)
        if part and len(part.encode()) * 5 <= full_size * 4:
            patch = part
            depth = index["depth"] + 1
    return patch, make_index(name, digest, hashes, depth)


def parts(message: str) -> Dict[str, str]:
    """Read the leading patch records only. Ignore untrusted full-file contents."""
    result: Dict[str, str] = {}
    if message.startswith(HEADER):
        for part in message[len(HEADER):].split("\n"):
            if not part.startswith(_PREFIX):
                break
            name = json.loads(part[len(_PREFIX):])["file"]
            if name in result:
                raise ValueError("Duplicate delta.")
            result[name] = part
    return result


def replay(old: bytes, part: str) -> bytes:
    """Reconstruct bytes for offline audits. Check against the full manifest too."""
    if not part.startswith(_PREFIX):
        raise ValueError("Expected a reference delta.")
    data = json.loads(part[len(_PREFIX):])
    if _sha(old)[:16] != data["base"]:
        raise ValueError("Wrong reference delta base.")
    source = old.splitlines(keepends=True)
    result = bytearray()
    cursor = 0
    for edit in data["edits"]:
        line, count = edit["line"], edit["count"]
        if (type(line) is not int or type(count) is not int or count < 0
                or line <= cursor or line - 1 + count > len(source)):
            raise ValueError("Invalid delta coordinates.")
        result.extend(b"".join(source[cursor:line - 1]))
        result.extend(edit["insert"].encode())
        cursor = line - 1 + count
    result.extend(b"".join(source[cursor:]))
    if _sha(result)[:16] != data["target"]:
        raise ValueError("Reference delta did not reconstruct the target.")
    return bytes(result)
