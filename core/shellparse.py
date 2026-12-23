"""Segmented shell command parsing and orchctl exemption inspection (Python 3.8+ stdlib)."""

from __future__ import annotations

import re
import shlex
from typing import Callable, List, Optional, Tuple

ORCHCTL_EXEMPT_SUBCOMMANDS = frozenset(
    {
        "init",
        "config",
        "status",
        "usage",
        "role",
        "version",
        "scope",
        "delegate",
        "phase",
        "replan",
        "record-result",
        "audit-tests",
        "close",
        "guard",
        "challenge",
        "verifier-reject",
        "route",
        "board",
        "worktree",
        "teamwork",
    }
)

_PYTHON_EXE_RE = re.compile(r"^python(?:3(?:\.\d+)?)?(?:\.exe)?$", re.IGNORECASE)
_PY_LAUNCHER_RE = re.compile(r"^py(?:\.exe)?$", re.IGNORECASE)
_PY_VERSION_FLAG_RE = re.compile(r"^-3(?:\.\d+)?$")
_UNHALT_FALLBACK_RE = re.compile(
    r"\borchctl(?:\.py)?\b[^\n;|&]*\bunhalt\b", re.IGNORECASE
)
_CLOSE_FALLBACK_RE = re.compile(
    r"\borchctl(?:\.py)?\b[^\n;|&]*\bclose\b", re.IGNORECASE
)
_UNSAFE_CMD_SUB_MUTATION_RE = re.compile(
    r"(?:\b(rm|mv|cp|touch|tee|sed|perl|del|Remove-Item|Set-Content|Out-File)\b|>)",
    re.IGNORECASE,
)


def _basename(token: str) -> str:
    return token.replace("\\", "/").rsplit("/", 1)[-1]


def split_shell_segments(command: str) -> Tuple[List[Tuple[str, List[str]]], bool]:
    """Split a shell command on unquoted separators and tokenize each segment.

    Returns ``(segments, has_unsafe)`` where ``segments`` is a list of
    ``(raw_segment, shlex_tokens)`` and ``has_unsafe`` is True if unquoted or
    double-quoted command substitution (``$(...)`` / backticks) or unclosed
    quotes are encountered.
    """
    text = command or ""
    raw_segments: List[str] = []
    buf: List[str] = []
    in_single = False
    in_double = False
    escape = False
    has_unsafe = False
    idx = 0
    length = len(text)

    def _flush() -> None:
        seg = "".join(buf).strip()
        buf.clear()
        if seg:
            raw_segments.append(seg)

    while idx < length:
        ch = text[idx]

        if escape:
            buf.append(ch)
            escape = False
            idx += 1
            continue

        if in_single:
            if ch == "'":
                in_single = False
            buf.append(ch)
            idx += 1
            continue

        if ch == "\\":
            buf.append(ch)
            escape = True
            idx += 1
            continue

        if in_double:
            if ch == '"':
                in_double = False
            elif ch == "`":
                has_unsafe = True
            elif ch == "$" and idx + 1 < length and text[idx + 1] == "(":
                has_unsafe = True
            buf.append(ch)
            idx += 1
            continue

        # Outside all quotes
        if ch == "'":
            in_single = True
            buf.append(ch)
            idx += 1
            continue
        if ch == '"':
            in_double = True
            buf.append(ch)
            idx += 1
            continue
        if ch == "`":
            has_unsafe = True
            buf.append(ch)
            idx += 1
            continue
        if ch == "$" and idx + 1 < length and text[idx + 1] == "(":
            has_unsafe = True
            buf.append(ch)
            idx += 1
            continue
        if ch in ("\n", "\r", ";"):
            _flush()
            idx += 1
            continue
        if ch == "|":
            _flush()
            if idx + 1 < length and text[idx + 1] == "|":
                idx += 2
            else:
                idx += 1
            continue
        if ch == "&":
            prev_ch = text[idx - 1] if idx > 0 else ""
            if idx + 1 < length and text[idx + 1] == "&":
                _flush()
                idx += 2
                continue
            if prev_ch not in (">", "<"):
                _flush()
                idx += 1
                continue

        buf.append(ch)
        idx += 1

    _flush()
    if in_single or in_double or escape:
        has_unsafe = True

    parsed: List[Tuple[str, List[str]]] = []
    for raw_seg in raw_segments:
        try:
            tokens = shlex.split(raw_seg, posix=True)
        except ValueError:
            tokens = raw_seg.split()
            has_unsafe = True
        if tokens:
            parsed.append((raw_seg, tokens))
    return parsed, has_unsafe


def has_unquoted_redirection(raw_seg: str) -> bool:
    """Return True if raw_seg contains any unquoted '>' redirection operator."""
    in_single = False
    in_double = False
    escape = False
    for ch in raw_seg:
        if escape:
            escape = False
            continue
        if in_single:
            if ch == "'":
                in_single = False
            continue
        if ch == "\\":
            escape = True
            continue
        if in_double:
            if ch == '"':
                in_double = False
            continue
        if ch == "'":
            in_single = True
            continue
        if ch == '"':
            in_double = True
            continue
        if ch == ">":
            return True
    return False


_READ_COMMANDS = {"cat", "head", "tail", "wc", "ls", "rg", "grep", "diff", "cmp", "test", "[", "pwd"}


def is_read_only_segment(raw: str, argv: List[str]) -> bool:
    if not argv:
        return False
    # The null device discards output. Other output redirects need write checks.
    before_null = re.sub(r"\s+[12]?>>?\s*/dev/null\s*$", "", raw)
    if has_unquoted_redirection(before_null) or "<<" in before_null:
        return False
    executable = _basename(argv[0]).lower()
    if executable in _READ_COMMANDS:
        return not any(arg == "--pre" or arg.startswith("--pre=") for arg in argv[1:])
    if executable == "find":
        return not {"-delete", "-exec", "-execdir", "-ok", "-okdir", "-fls", "-fprint", "-fprint0", "-fprintf"}.intersection(argv)
    if executable == "git" and len(argv) > 1:
        return argv[1] in ("status", "log", "show", "diff", "rev-parse", "ls-files") and not any(
            arg == "--output" or arg.startswith("--output=") for arg in argv[2:]
        )
    return False


def is_read_only_command(command: str) -> bool:
    segments, unsafe = split_shell_segments(command)
    return bool(segments) and not unsafe and all(is_read_only_segment(raw, argv) for raw, argv in segments)


def classify_orchctl_segment(tokens: List[str]) -> Optional[Tuple[str, List[str]]]:
    """If tokens invoke orchctl(.py), return (subcommand, remaining_tokens); else None."""
    if not tokens:
        return None
    pos = 0
    first_base = _basename(tokens[0])
    if _PYTHON_EXE_RE.match(first_base):
        pos = 1
    elif _PY_LAUNCHER_RE.match(first_base):
        pos = 1
        if pos < len(tokens) and _PY_VERSION_FLAG_RE.match(tokens[pos]):
            pos += 1

    if pos >= len(tokens):
        return None
    target_base = _basename(tokens[pos]).lower()
    if target_base not in ("orchctl.py", "orchctl"):
        return None
    pos += 1

    while pos < len(tokens):
        tok = tokens[pos]
        if tok == "--workspace":
            pos += 2
            continue
        if tok.startswith("--workspace="):
            pos += 1
            continue
        break

    if pos >= len(tokens):
        return None
    return tokens[pos], tokens[pos + 1 :]


def _extract_verify_inner_tokens(rest: List[str]) -> List[str]:
    idx = 0
    while idx < len(rest):
        tok = rest[idx]
        if tok == "--":
            idx += 1
            break
        if tok in ("--brief", "--adhoc"):
            idx += 1
            continue
        if tok in ("--run-id", "--timeout"):
            idx += 2
            continue
        if tok.startswith("--run-id=") or tok.startswith("--timeout="):
            idx += 1
            continue
        break
    return rest[idx:]


def _extract_verify_raw_inner(raw_seg: str) -> str:
    match = re.search(r"(?:^|\s)--(?:\s+|$)", raw_seg)
    if match:
        return raw_seg[match.end() :].strip()
    return ""


def has_mutating_verify_inner(
    command: str, mutating_check: Callable[[str], bool]
) -> bool:
    """Return True if any segment is an 'orchctl verify' wrapping a mutating or unhalt inner command."""
    if not command:
        return False
    segments, _ = split_shell_segments(command)
    for raw_seg, tokens in segments:
        parsed = classify_orchctl_segment(tokens)
        if parsed is None:
            continue
        subcmd, rest = parsed
        if subcmd != "verify":
            continue
        inner_tokens = _extract_verify_inner_tokens(rest)
        raw_inner = _extract_verify_raw_inner(raw_seg)
        candidates: List[str] = []
        if raw_inner:
            candidates.append(raw_inner)
        if inner_tokens:
            candidates.append(" ".join(inner_tokens))
            candidates.extend(inner_tokens)
        for cand in candidates:
            if (
                is_unhalt_command(cand)
                or mutating_check(cand)
                or has_unsafe_command_substitution_mutation(cand)
            ):
                return True
    return False


def is_unhalt_command(command: str) -> bool:
    """Return True if command attempts to run 'orchctl unhalt' directly or via shell wrapper."""
    if not command:
        return False
    segments, _ = split_shell_segments(command)
    for _, tokens in segments:
        parsed = classify_orchctl_segment(tokens)
        if parsed is not None and parsed[0] == "unhalt":
            return True
    return bool(_UNHALT_FALLBACK_RE.search(command))


def is_close_command(command: str) -> bool:
    """Return True if command attempts to run 'orchctl close' directly or via shell wrapper."""
    if not command:
        return False
    segments, _ = split_shell_segments(command)
    for _, tokens in segments:
        parsed = classify_orchctl_segment(tokens)
        if parsed is not None and parsed[0] == "close":
            return True
    return bool(_CLOSE_FALLBACK_RE.search(command))


def is_orchctl_exempt_command(
    command: str, mutating_check: Callable[[str], bool]
) -> bool:
    """Return True iff every segment in command is an allowed, non-redirected orchctl call."""
    if not command:
        return False
    segments, has_unsafe = split_shell_segments(command)
    if has_unsafe or not segments:
        return False

    for raw_seg, tokens in segments:
        if has_unquoted_redirection(raw_seg):
            return False
        parsed = classify_orchctl_segment(tokens)
        if parsed is None:
            return False
        subcmd, rest = parsed
        if subcmd == "verify":
            inner_tokens = _extract_verify_inner_tokens(rest)
            if not inner_tokens:
                return False
            if has_mutating_verify_inner(raw_seg, mutating_check):
                return False
        elif subcmd not in ORCHCTL_EXEMPT_SUBCOMMANDS:
            return False
    return True


def has_unsafe_command_substitution_mutation(command: str) -> bool:
    """Return True if unsafe command substitution appears alongside mutating syntax."""
    _, has_unsafe = split_shell_segments(command)
    if not has_unsafe:
        return False
    return bool(_UNSAFE_CMD_SUB_MUTATION_RE.search(command or ""))


def extract_shell_path_candidates(command: str) -> List[str]:
    """Extract plausible path tokens and redirection targets from all shell segments."""
    segments, _ = split_shell_segments(command)
    candidates: List[str] = []
    seen = set()

    def _add(val: str) -> None:
        cleaned = val.strip().strip("\"'")
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            candidates.append(cleaned)

    for raw_seg, tokens in segments:
        for tok in tokens:
            if tok.startswith("-"):
                if "=" in tok:
                    _add(tok.split("=", 1)[1])
                continue
            if ">" in tok:
                rhs = tok.split(">", 1)[1].lstrip(">")
                if rhs and not rhs.startswith("&"):
                    _add(rhs)
                continue
            _add(tok)

        for match in re.finditer(r"(?:^|[^>])>{1,2}\s*([^\s;|&\"']+|\"[^\"]+\"|'[^']+')", raw_seg):
            target = match.group(1)
            if target and not target.startswith("&"):
                _add(target)

    return candidates
