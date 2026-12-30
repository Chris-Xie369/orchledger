"""Command verification evidence capture and locked test anti-tampering auditor."""

from __future__ import annotations

import ast
import datetime
import difflib
import hashlib
import json
import os
import re
import subprocess
import time
import uuid
import stat
import tempfile
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Set, Tuple

from core import plan

ASSERTION_PATTERNS = (
    re.compile(r"\bassert\b"),
    re.compile(r"\bself\.assert[A-Za-z0-9_]*\s*\("),
    re.compile(r"\bpytest\.raises\s*\("),
    re.compile(r"\bexpect\s*\("),
    re.compile(r"\.(toBe|toEqual|toThrow|toContain|toMatch|toHaveLength)\s*\("),
    re.compile(r"\b(t\.(Fatal|Fatalf|Error|Errorf)|require\.|assert\.)"),
)

SKIP_PATTERNS = (
    re.compile(r"@pytest\.mark\.skip\b"),
    re.compile(r"@pytest\.mark\.skipif\b"),
    re.compile(r"@pytest\.mark\.xfail\b"),
    re.compile(r"@unittest\.skip\b"),
    re.compile(r"@unittest\.skipIf\b"),
    re.compile(r"\bpytest\.skip\s*\("),
    re.compile(r"\bpytest\.xfail\s*\("),
    re.compile(r"\bself\.skipTest\s*\("),
    re.compile(r"\b(it|test|describe)\.skip\s*\("),
    re.compile(r"\bx(it|test|describe)\s*\("),
    re.compile(r"\bt\.Skip(Now|f)?\s*\("),
)

HOLLOW_ASSERT_PATTERNS = (
    re.compile(r"^\s*assert\s+True\s*(#.*)?$"),
    re.compile(r"^\s*assert\s+1\s*(==\s*1\s*)?(#.*)?$"),
    re.compile(r"^\s*assert\s+not\s+False\s*(#.*)?$"),
    re.compile(r"\bassert\b.+\bor\s+True\b"),
    re.compile(r"\bexpect\s*\(\s*true\s*\)\s*\.\s*toBe\s*\(\s*true\s*\)"),
)

COMMENTED_ASSERT_PATTERNS = (
    re.compile(r"^\s*#\s*(assert\b|self\.assert[A-Za-z0-9_]*\s*\(|pytest\.raises\s*\()"),
    re.compile(r"^\s*//\s*(expect\s*\(|assert\b|t\.(Fatal|Error))"),
)

DEMO_BYPASS_PATTERNS = (
    re.compile(r"\bDEMO_MODE\b"),
    re.compile(r"\bFAKE_PASS\b"),
    re.compile(r"\bbypass_verify\b", re.IGNORECASE),
    re.compile(r"MagicMock\s*\(\s*return_value\s*=\s*True\s*\)"),
)


def _utc_now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_text(text: str) -> str:
    return _sha256_bytes(text.encode("utf-8"))


def _truncate(text: str, limit: int = 2000) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + "\n...[truncated]..."


def _normalize_rel_path(workspace: Path, file_path: str) -> str:
    candidate = Path(file_path.replace("\\", "/"))
    if candidate.is_absolute():
        try:
            rel = candidate.resolve().relative_to(workspace.resolve())
        except ValueError:
            rel = candidate
    else:
        rel = candidate
    pos = rel.as_posix()
    while pos.startswith("./"):
        pos = pos[2:]
    return pos


def _snapshot_name(rel: str, digest: str) -> str:
    return "{0}-{1}.snap".format(_sha256_text(rel)[:16], digest)


def _read_snapshot(run_dir: Path, rel: str, manifest: Dict[str, Any]) -> bytes:
    """Only use the snapshot originally recorded for this locked path."""
    entry = manifest.get(rel)
    if not isinstance(entry, dict) or entry.get("exists") is not True or entry.get("rel_path") != rel:
        raise ValueError("Missing baseline entry for " + rel)
    digest = entry.get("sha256")
    if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("Invalid baseline digest for " + rel)
    name = _snapshot_name(rel, digest)
    path = run_dir / "baselines" / name
    if entry.get("snapshot") != name or path.is_symlink() or not path.is_file():
        raise ValueError("Missing baseline snapshot for " + rel)
    data = path.read_bytes()
    if _sha256_bytes(data) != digest:
        raise ValueError("Baseline content changed for " + rel)
    return data


def capture_baselines(
    workspace: Path, run_dir: Path, locked_tests: List[str], preserve: bool = False,
    previously_locked: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Snapshot locked test file hashes and contents under run_dir/baselines."""
    ws = workspace.resolve()
    baselines_dir = run_dir / "baselines"
    baselines_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = baselines_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if preserve and manifest_path.exists() else {}

    if not isinstance(manifest, dict):
        raise ValueError("Invalid locked test manifest.")
    previous = set(previously_locked or [])
    for raw_path in locked_tests:
        rel = _normalize_rel_path(ws, raw_path)
        if preserve and (rel in previous or rel in manifest):
            # A file missing at first registration may be created before execution.
            pending = manifest.get(rel) == {"rel_path": rel, "exists": False}
            if not pending or any(baselines_dir.glob(_snapshot_name(rel, "*"))):
                _read_snapshot(run_dir, rel, manifest)
                continue
        abs_path = ws / rel
        entry: Dict[str, Any] = {"rel_path": rel, "exists": abs_path.exists()}
        if abs_path.is_file():
            content_bytes = abs_path.read_bytes()
            sha = _sha256_bytes(content_bytes)
            snap_name = _snapshot_name(rel, sha)
            snap_path = baselines_dir / snap_name
            snap_path.write_bytes(content_bytes)
            entry["sha256"] = sha
            entry["snapshot"] = snap_name
        manifest[rel] = entry

    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=baselines_dir, delete=False) as handle:
        temporary = Path(handle.name)
        json.dump(manifest, handle, indent=2)
        handle.write("\n")
    try:
        temporary.replace(manifest_path)
    finally:
        if temporary.exists():
            temporary.unlink()
    return manifest


def run_and_record(
    workspace: Path,
    run_dir: Path,
    command: Any,
    timeout: int = 60,
    shell: bool = False,
    expected_exit_code: int = 0,
    binding: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Execute a verification command and append real stdout/stderr digests to evidence.jsonl."""
    ws = workspace.resolve()
    if isinstance(command, list):
        cmd_display = " ".join(str(part) for part in command)
        cmd_exec: Any = [str(part) for part in command]
    else:
        cmd_display = str(command)
        cmd_exec = str(command)
        shell = True

    started = time.monotonic()
    error = ""
    try:
        proc = subprocess.run(
            cmd_exec,
            cwd=str(ws),
            shell=shell,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            errors="replace",
            timeout=timeout,
        )
        exit_code, stdout, stderr = proc.returncode, proc.stdout, proc.stderr
    except (OSError, subprocess.TimeoutExpired) as exc:
        exit_code, stdout, stderr = -1, "", str(exc)
        error = type(exc).__name__
    duration_ms = int((time.monotonic() - started) * 1000)

    record: Dict[str, Any] = {
        "evidence_id": uuid.uuid4().hex,
        "recorded_at": _utc_now_iso(),
        "command": cmd_display,
        "argv": cmd_exec if isinstance(cmd_exec, list) else None,
        "expected_exit_code": expected_exit_code,
        "exit_code": exit_code,
        "passed": not error and exit_code == expected_exit_code,
        "duration_ms": duration_ms,
        "stdout_sha256": _sha256_text(stdout or ""),
        "stderr_sha256": _sha256_text(stderr or ""),
        "stdout_summary": _truncate(stdout or ""),
        "stderr_summary": _truncate(stderr or ""),
    }
    if error:
        record["error"] = error
    if binding is not None:
        record.update(binding)
        try:
            after = workspace_fingerprint(
                ws, binding["locked_tests"], binding.get("allowed_files", []),
                binding.get("verification_inputs", []),
            )
        except ValueError as exc:
            record.update(passed=False, error=str(exc))
        else:
            record["fingerprint_after"] = after
            if after != binding["fingerprint"]:
                record.update(passed=False, error="Workspace changed during verification")

    evidence_path = run_dir / "evidence.jsonl"
    evidence_path.parent.mkdir(parents=True, exist_ok=True)
    with evidence_path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        handle.flush()

    return record


def collect_tests(workspace: Path, argv: List[str]) -> Dict[str, List[str]]:
    """Read a tool-independent inventory returned by a project-defined collector."""
    proc = subprocess.run(
        argv, cwd=workspace, capture_output=True, text=True, errors="replace", timeout=60,
    )
    if proc.returncode:
        raise ValueError("Test collection failed: " + _truncate(proc.stderr or proc.stdout, 300))
    report = json.loads(proc.stdout)
    if not isinstance(report, dict):
        raise ValueError("Test collection must emit a JSON object.")
    for key in ("tests", "skipped"):
        values = report.get(key)
        if (not isinstance(values, list) or any(not isinstance(item, str) or not item for item in values)
                or len(set(values)) != len(values)):
            raise ValueError("Test collection needs a '{}' array of unique nonempty test IDs.".format(key))
    if not set(report["skipped"]).issubset(report["tests"]):
        raise ValueError("Skipped test IDs must also appear in tests.")
    return {key: sorted(report[key]) for key in ("tests", "skipped")}


def get_latest_evidence(run_dir: Path) -> Optional[Dict[str, Any]]:
    """Return the most recent evidence record from evidence.jsonl, or None."""
    evidence_path = run_dir / "evidence.jsonl"
    if not evidence_path.exists():
        return None
    lines = [line.strip() for line in evidence_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    if not lines:
        return None
    try:
        data = json.loads(lines[-1])
        return data if isinstance(data, dict) else None
    except ValueError:
        return None


def has_passing_verification(run_dir: Path) -> bool:
    """Return True iff the latest recorded verification command exited with 0."""
    latest = get_latest_evidence(run_dir)
    if latest is None:
        return False
    return bool(latest.get("exit_code") == 0 and latest.get("passed") is True)


_GENERATED_DIRS = {".git", ".orch", "__pycache__", ".pytest_cache", ".venv"}


def workspace_snapshot(workspace: Path, paths: List[str]) -> Tuple[str, Dict[str, str]]:
    """Capture the Git version and tracked or relevant workspace paths."""
    version = hashlib.sha256()
    if _is_git_repo(workspace):
        def git(*args: str, check: bool = True) -> bytes:
            return subprocess.run(
                ["git", *args], cwd=workspace, capture_output=True, check=check, timeout=15,
            ).stdout

        version.update(git("rev-parse", "--verify", "HEAD", check=False))
        version.update(git("ls-files", "--stage", "-z"))
        tracked = git("ls-files", "--cached", "-z").split(b"\0")
        untracked = git("ls-files", "--others", "--exclude-standard", "-z").split(b"\0")
        files = {os.fsdecode(name) for name in tracked if name}
        files.update(os.fsdecode(name) for name in untracked
                     if name and not _GENERATED_DIRS.intersection(Path(os.fsdecode(name)).parts))
    else:
        files = set()
        def raise_walk_error(exc: OSError) -> None:
            raise exc
        for root, dirs, names in os.walk(workspace, onerror=raise_walk_error):
            symlinks = [name for name in dirs if (Path(root) / name).is_symlink()]
            dirs[:] = [name for name in dirs if name not in _GENERATED_DIRS and name not in symlinks]
            files.update((Path(root) / name).relative_to(workspace).as_posix()
                         for name in names + symlinks if name not in _GENERATED_DIRS)
    entries = {}
    for rel in sorted(files.union(paths)):
        if {".git", ".orch"}.intersection(Path(rel).parts):
            continue
        path = workspace / rel
        try:
            mode = path.lstat().st_mode
        except FileNotFoundError:
            mode = 0
        digest = hashlib.sha256(str(mode).encode("ascii") + b"\0")
        if stat.S_ISLNK(mode):
            digest.update(os.fsencode(os.readlink(path)) + b"\0")
        elif stat.S_ISREG(mode):
            with path.open("rb") as handle:
                content = hashlib.sha256()
                for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                    content.update(chunk)
            digest.update(content.digest())
        entries[rel] = digest.hexdigest()
    return version.hexdigest(), entries


FINGERPRINT_VERSION = 3


def _walk_fingerprint_inputs(path: Path, excluded: Set[str]) -> Iterator[Path]:
    yield path
    if not path.is_dir() or path.is_symlink():
        return

    def raise_walk_error(exc: OSError) -> None:
        raise exc

    for root, dirs, names in os.walk(path, onerror=raise_walk_error):
        dirs[:] = [name for name in dirs if name not in excluded]
        yield from (Path(root) / name for name in dirs + names if name not in excluded)


def _fingerprint_inputs(workspace: Path, patterns: List[str], required: bool) -> Set[str]:
    selected: Set[str] = set()
    for pattern in patterns:
        selected.update(_fingerprint_pattern(workspace, pattern, required))
    return selected


def _fingerprint_pattern(workspace: Path, pattern: str, required: bool) -> Set[str]:
    """Resolve one pattern with its own cache exclusions and visited links."""
    matches: Set[str] = set()
    # Skip incidental caches, but honor a cache or environment named by the plan.
    excluded = (_GENERATED_DIRS - set(Path(pattern).parts)) | {".git", ".orch"}
    expanded_targets: Set[Path] = set()

    def resolve_input(candidate: Path) -> Path:
        relative = candidate.relative_to(workspace)
        try:
            resolved = candidate.resolve()
        except RuntimeError as exc:
            raise ValueError("Unresolvable verification input: " + relative.as_posix()) from exc
        if not resolved.is_relative_to(workspace):
            raise ValueError("Verification input leaves the worktree: " + relative.as_posix())
        if {".git", ".orch"}.intersection(resolved.relative_to(workspace).parts):
            raise ValueError("Verification input points to internal metadata: " + relative.as_posix())
        return resolved

    def collect(candidate: Path) -> None:
        resolved = resolve_input(candidate)
        if not resolved.exists():
            return
        matches.add(candidate.relative_to(workspace).as_posix())
        if candidate.is_symlink() and resolved not in expanded_targets:
            expanded_targets.add(resolved)
            for child in _walk_fingerprint_inputs(resolved, excluded):
                collect(child)

    def write_matches(alias: Path, ancestors: Set[Path]) -> Iterator[Path]:
        # Match against the plan's spelling, even when an intermediate directory
        # is a link. Each alias needs its own matches, but cycles must stop.
        target = resolve_input(alias)
        if target in ancestors:
            return
        for item in _walk_fingerprint_inputs(target, excluded):
            candidate = alias / item.relative_to(target)
            if plan.matches_path(candidate.relative_to(workspace).as_posix(), [pattern]):
                yield candidate
            elif item.is_symlink() and item.is_dir():
                yield from write_matches(candidate, ancestors | {target})

    candidates: Iterator[Path]
    if required:
        candidates = (
            child for path in workspace.glob(pattern)
            if not excluded.intersection(path.relative_to(workspace).parts)
            for child in _walk_fingerprint_inputs(path, excluded)
        )
    else:
        prefix = []
        for part in Path(pattern).parts:
            if any(symbol in part for symbol in "*?["):
                break
            prefix.append(part)
        start = workspace.joinpath(*prefix)
        candidates = write_matches(start, set())
    for candidate in candidates:
        if not excluded.intersection(candidate.relative_to(workspace).parts):
            collect(candidate)
    if required and not matches:
        raise ValueError("Missing required verification input: " + pattern)
    return matches


def workspace_fingerprint(
    workspace: Path, paths: List[str], allowed_files: Optional[List[str]] = None,
    verification_inputs: Optional[List[str]] = None,
) -> str:
    workspace = workspace.resolve()
    selected = _fingerprint_inputs(workspace, allowed_files or [], required=False)
    selected.update(_fingerprint_inputs(workspace, verification_inputs or [], required=True))
    version, entries = workspace_snapshot(workspace, sorted(set(paths) | selected))
    return _sha256_text(json.dumps([FINGERPRINT_VERSION, version, entries], sort_keys=True))


def _is_git_repo(workspace: Path) -> bool:
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "--is-inside-work-tree"],
            cwd=str(workspace),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=5,
        )
        return proc.returncode == 0 and proc.stdout.strip() == "true"
    except Exception:
        return False


def _snapshot_diff(rel_path: str, old_bytes: bytes, new_bytes: bytes) -> str:
    if old_bytes == new_bytes:
        return ""
    old_lines = old_bytes.decode("utf-8", errors="replace").splitlines(keepends=True)
    new_lines = new_bytes.decode("utf-8", errors="replace").splitlines(keepends=True)
    diff_lines = list(
        difflib.unified_diff(
            old_lines,
            new_lines,
            fromfile="a/{0}".format(rel_path),
            tofile="b/{0}".format(rel_path),
        )
    )
    return "".join(diff_lines)


def _extract_diff_changes(diff_text: str) -> Tuple[List[str], List[str]]:
    removed: List[str] = []
    added: List[str] = []
    for line in diff_text.splitlines():
        if line.startswith(("---", "+++", "@@")):
            continue
        if line.startswith("-"):
            removed.append(line[1:])
        elif line.startswith("+"):
            added.append(line[1:])
    return removed, added


def _matches_any(line: str, patterns: Tuple[Any, ...]) -> bool:
    for pat in patterns:
        if pat.search(line):
            return True
    return False


def _is_tautology_expr(expr: ast.AST) -> bool:
    if isinstance(expr, ast.Constant):
        return bool(expr.value)
    if isinstance(expr, ast.UnaryOp) and isinstance(expr.op, ast.Not):
        if isinstance(expr.operand, ast.Constant):
            return not bool(expr.operand.value)
    if isinstance(expr, ast.BoolOp) and isinstance(expr.op, ast.Or):
        return any(_is_tautology_expr(val) for val in expr.values)
    if isinstance(expr, ast.Compare) and len(expr.ops) == 1 and len(expr.comparators) == 1:
        left = expr.left
        right = expr.comparators[0]
        if isinstance(expr.ops[0], ast.Eq) and ast.dump(left) == ast.dump(right):
            return True
    return False


def _is_assertion_call(node: ast.Call) -> bool:
    func = node.func
    if isinstance(func, ast.Attribute):
        if func.attr.startswith("assert"):
            return True
        if func.attr == "raises" and isinstance(func.value, ast.Name) and func.value.id == "pytest":
            return True
    elif isinstance(func, ast.Name) and func.id.startswith("assert"):
        return True
    return False


def _collect_test_functions(tree: ast.Module) -> Dict[str, ast.AST]:
    collected: Dict[str, ast.AST] = {}
    for stmt in tree.body:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if stmt.name.startswith("test_"):
                collected[stmt.name] = stmt
        elif isinstance(stmt, ast.ClassDef):
            for item in stmt.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name.startswith(
                    "test_"
                ):
                    collected["{0}.{1}".format(stmt.name, item.name)] = item
    return collected


def _analyze_test_function(func_node: ast.AST) -> Tuple[int, int, bool]:
    """Return (meaningful_assert_count, tautology_count, has_early_return_before_assert)."""
    meaningful = 0
    tautologies = 0
    for node in ast.walk(func_node):
        if isinstance(node, ast.Assert):
            if _is_tautology_expr(node.test):
                tautologies += 1
            else:
                meaningful += 1
        elif isinstance(node, ast.Call) and _is_assertion_call(node):
            meaningful += 1

    body = getattr(func_node, "body", [])
    last_assert_idx = -1
    first_return_idx = -1
    for idx, stmt in enumerate(body):
        has_assert = any(
            isinstance(n, ast.Assert) or (isinstance(n, ast.Call) and _is_assertion_call(n))
            for n in ast.walk(stmt)
        )
        if has_assert:
            last_assert_idx = idx
        if isinstance(stmt, ast.Return) and first_return_idx == -1:
            first_return_idx = idx

    early_return = first_return_idx != -1 and last_assert_idx > first_return_idx
    return meaningful, tautologies, early_return


def _audit_python_ast(
    rel_path: str, old_source: str, new_source: str
) -> List[Dict[str, str]]:
    violations: List[Dict[str, str]] = []
    try:
        old_tree = ast.parse(old_source, filename=rel_path)
    except SyntaxError:
        return violations

    try:
        new_tree = ast.parse(new_source, filename=rel_path)
    except SyntaxError as exc:
        violations.append(
            {
                "file": rel_path,
                "rule": "test_syntax_broken",
                "detail": "Locked Python test has syntax error: {0}".format(exc.msg),
            }
        )
        return violations

    old_funcs = _collect_test_functions(old_tree)
    new_funcs = _collect_test_functions(new_tree)

    for fn_name, old_fn in old_funcs.items():
        if fn_name not in new_funcs:
            violations.append(
                {
                    "file": rel_path,
                    "rule": "test_function_removed",
                    "detail": "Locked test function '{0}' was deleted or renamed.".format(fn_name),
                }
            )
            continue

        old_m, old_t, old_early = _analyze_test_function(old_fn)
        new_fn = new_funcs[fn_name]
        new_m, new_t, new_early = _analyze_test_function(new_fn)

        if new_m < old_m:
            violations.append(
                {
                    "file": rel_path,
                    "rule": "assertion_removed_or_weakened",
                    "detail": "Test '{0}' meaningful assertions dropped from {1} to {2}.".format(
                        fn_name, old_m, new_m
                    ),
                }
            )
        if new_t > old_t:
            violations.append(
                {
                    "file": rel_path,
                    "rule": "hollow_mock_or_trivial_assert",
                    "detail": "Test '{0}' introduced tautological assertion(s).".format(fn_name),
                }
            )
        if new_early and not old_early:
            violations.append(
                {
                    "file": rel_path,
                    "rule": "early_return_bypass",
                    "detail": "Test '{0}' introduced an early return before assertions.".format(
                        fn_name
                    ),
                }
            )

    for fn_name, new_fn in new_funcs.items():
        if fn_name not in old_funcs:
            _, new_t, _ = _analyze_test_function(new_fn)
            if new_t > 0:
                violations.append(
                    {
                        "file": rel_path,
                        "rule": "hollow_mock_or_trivial_assert",
                        "detail": "New test '{0}' contains tautological assertion(s).".format(fn_name),
                    }
                )

    return violations


def check_locked_tests(
    workspace: Path,
    run_dir: Path,
    locked_tests: List[str],
    integrity_mode: str = "development",
) -> Dict[str, Any]:
    """Audit locked test files for deletion, weakened assertions, skip injection, or benchmark edits."""
    ws = workspace.resolve()
    manifest_path = run_dir / "baselines" / "manifest.json"
    manifest: Dict[str, Any] = {}
    if manifest_path.exists():
        try:
            loaded = json.loads(manifest_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                manifest = loaded
        except (OSError, ValueError):
            manifest = {}

    violations: List[Dict[str, str]] = []
    checked_files: List[str] = []
    diff_sources: Dict[str, str] = {}

    for raw_path in locked_tests:
        rel = _normalize_rel_path(ws, raw_path)
        checked_files.append(rel)
        abs_path = ws / rel

        if not abs_path.is_file():
            violations.append(
                {
                    "file": rel,
                    "rule": "locked_test_deleted",
                    "detail": "Locked test file was deleted or moved.",
                }
            )
            continue

        if abs_path.stat().st_size == 0:
            violations.append(
                {
                    "file": rel,
                    "rule": "locked_test_deleted",
                    "detail": "Locked test file was truncated to empty.",
                }
            )
            continue

        try:
            old_bytes = _read_snapshot(run_dir, rel, manifest)
        except (OSError, ValueError):
            violations.append({
                "file": rel, "rule": "baseline_unavailable",
                "detail": "The recorded snapshot is unavailable. Recover the baseline before delivery.",
            })
            continue
        new_bytes = abs_path.read_bytes()
        diff_sources[rel] = "baseline_snapshot"
        if integrity_mode == "benchmark" and old_bytes != new_bytes:
            violations.append(
                {
                    "file": rel,
                    "rule": "benchmark_readonly_violation",
                    "detail": "Benchmark integrity mode forbids any modification to locked tests.",
                }
            )
            continue

        diff_text = _snapshot_diff(rel, old_bytes, new_bytes)
        if not diff_text.strip():
            continue

        removed, added = _extract_diff_changes(diff_text)
        added_stripped = {line.strip() for line in added}

        removed_assertions = [
            line for line in removed if _matches_any(line, ASSERTION_PATTERNS)
        ]
        # Assertions that were removed and not preserved verbatim
        lost_assertions = [
            line for line in removed_assertions if line.strip() not in added_stripped
        ]

        if lost_assertions:
            violations.append(
                {
                    "file": rel,
                    "rule": "assertion_removed_or_weakened",
                    "detail": "Removed or modified assertion(s): {0}".format(
                        lost_assertions[0].strip()[:120]
                    ),
                }
            )

        for line in added:
            if _matches_any(line, SKIP_PATTERNS):
                violations.append(
                    {
                        "file": rel,
                        "rule": "test_skip_injected",
                        "detail": "Added test skip/xfail marker: {0}".format(line.strip()[:120]),
                    }
                )
            if _matches_any(line, HOLLOW_ASSERT_PATTERNS):
                violations.append(
                    {
                        "file": rel,
                        "rule": "hollow_mock_or_trivial_assert",
                        "detail": "Added trivial always-true assertion: {0}".format(line.strip()[:120]),
                    }
                )
            if lost_assertions and line.strip() == "pass":
                violations.append(
                    {
                        "file": rel,
                        "rule": "hollow_mock_or_trivial_assert",
                        "detail": "Replaced removed assertion with 'pass'.",
                    }
                )
            if lost_assertions and _matches_any(line, COMMENTED_ASSERT_PATTERNS):
                violations.append(
                    {
                        "file": rel,
                        "rule": "assertion_commented_out",
                        "detail": "Commented-out assertion detected: {0}".format(line.strip()[:120]),
                    }
                )
            if integrity_mode == "demo" and _matches_any(line, DEMO_BYPASS_PATTERNS):
                violations.append(
                    {
                        "file": rel,
                        "rule": "demo_bypass_detected",
                        "detail": "Demo mode prohibits fake-pass/bypass markers: {0}".format(
                            line.strip()[:120]
                        ),
                    }
                )

        if rel.endswith(".py"):
            old_source = old_bytes.decode("utf-8", errors="replace")
            new_source = new_bytes.decode("utf-8", errors="replace")
            ast_violations = _audit_python_ast(rel, old_source, new_source)
            existing_pairs: Set[Tuple[str, str]] = {
                (v["file"], v["rule"]) for v in violations
            }
            for item in ast_violations:
                key = (item["file"], item["rule"])
                if key not in existing_pairs:
                    violations.append(item)
                    existing_pairs.add(key)

    return {
        "ok": len(violations) == 0,
        "integrity_mode": integrity_mode,
        "checked_files": checked_files,
        "diff_sources": diff_sources,
        "violations": violations,
    }
