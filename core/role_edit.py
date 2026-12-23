"""Stage explicit executor targets and publish them together after revalidation."""
from __future__ import annotations

import contextlib
import hashlib
import os
import re
import shutil
import stat
import sys
import tempfile
import time
from pathlib import Path
from typing import Dict, Iterator, List, Optional, Set, Tuple

from core import ledger, plan


_LIMIT = 1024 * 1024
_Snapshot = Tuple[os.stat_result, bytes]


def _read(path: Path) -> _Snapshot:
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or path.resolve(strict=True) != path
            or info.st_size > _LIMIT or info.st_mode & (stat.S_ISUID | stat.S_ISGID)):
        raise ledger.LedgerError(f"Expected a regular file up to 1 MiB without links: {path.name}")
    with path.open("rb") as handle:
        if not os.path.samestat(info, os.fstat(handle.fileno())):
            raise ledger.LedgerError(f"File changed while opening: {path.name}")
        data = handle.read(_LIMIT + 1)
    if len(data) > _LIMIT or b"\0" in data:
        raise ledger.LedgerError(f"Only UTF-8 text up to 1 MiB is supported: {path.name}")
    try:
        data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ledger.LedgerError(f"Invalid UTF-8 in {path.name}.") from exc
    return info, data


def _check(path: Path, expected: _Snapshot) -> None:
    before, original = expected
    info, content = _read(path)
    if (not os.path.samestat(info, before) or content != original
            or info.st_mode != before.st_mode or info.st_mtime_ns != before.st_mtime_ns):
        raise ledger.LedgerError(f"File changed during execution: {path.name}. Inspect before retrying.")


@contextlib.contextmanager
def _replacement(path: Path, source: _Snapshot, output: Optional[bytes] = None) -> Iterator[Tuple[Path, _Snapshot]]:
    """Prepare a same-volume replacement or rollback copy before publication."""
    info, original = source
    data = original if output is None else output
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".orch-edit-")
    candidate = Path(tmp)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp, stat.S_IMODE(info.st_mode))
        if output is None:
            os.utime(tmp, ns=(info.st_atime_ns, info.st_mtime_ns))
        yield candidate, (candidate.lstat(), data)
    finally:
        candidate.unlink(missing_ok=True)


class MultiEdit:
    def __init__(self, root: Path, workspace: Path, names: List[str]):
        self.root = root
        self.names = names
        self._workspace = workspace
        self._originals: Dict[str, _Snapshot] = {}
        self._directories: Dict[Path, Tuple[os.stat_result, Set[str]]] = {root: (root.lstat(), set())}
        for name in names:
            self._originals[name] = _read(workspace / name)
            directory = root
            for part in Path(name).parts[:-1]:
                self._directories[directory][1].add(part)
                directory = directory / part
                if directory not in self._directories:
                    directory.mkdir()
                    self._directories[directory] = (directory.lstat(), set())
            self._directories[directory][1].add(Path(name).name)
            with (root / name).open("xb") as handle:
                handle.write(self._originals[name][1])

    def original_digests(self) -> Dict[str, str]:
        """Identify the staged inputs, including targets absent from sync files."""
        return {name: hashlib.sha256(raw).hexdigest() for name, (_, raw) in self._originals.items()}

    def apply(self, confirmed_paths: Optional[List[str]] = None) -> List[str]:
        """Caller holds the ledger lock and has rechecked the run and frozen plan."""
        try:
            changes = self._changes(confirmed_paths)
            if changes:
                self._publish(changes)
            return list(changes)
        except (OSError, ValueError, RuntimeError) as exc:
            raise ledger.LedgerError(f"Could not safely publish execution files: {exc}") from exc

    def _changes(self, confirmed_paths: Optional[List[str]]) -> Dict[str, bytes]:
        for directory, (info, children) in self._directories.items():
            if not os.path.samestat(info, directory.lstat()) or set(os.listdir(directory)) != children:
                raise ledger.LedgerError("Executor changed the staging directory or wrote extra files.")
        changes = {}
        for name, original in self._originals.items():
            _, output = _read(self.root / name)
            _check(self._workspace / name, original)
            if output != original[1]:
                if confirmed_paths is not None and name not in confirmed_paths:
                    raise ledger.LedgerError(f"Missing confirmed patch event for {name}. No edits applied.")
                changes[name] = output
        return changes

    def _publish(self, changes: Dict[str, bytes]) -> None:
        # Individual replacements are atomic. A batch cannot be atomic across files.
        with contextlib.ExitStack() as stack:
            replacements, backups = {}, {}
            for name, output in changes.items():
                path = self._workspace / name
                original = self._originals[name]
                replacements[name] = stack.enter_context(_replacement(path, original, output))
                backups[name] = stack.enter_context(_replacement(path, original))
            current = self._originals.copy()
            for name, expected in current.items():
                _check(self._workspace / name, expected)
            published: List[str] = []
            try:
                for name, (candidate, snapshot) in replacements.items():
                    path = self._workspace / name
                    _check(candidate, snapshot)
                    _check(path, current[name])
                    os.replace(candidate, path)
                    current[name] = snapshot
                    published.append(name)
                for name, expected in current.items():
                    _check(self._workspace / name, expected)
            except BaseException as exc:
                unresolved = []
                for name in reversed(published):
                    path = self._workspace / name
                    backup, snapshot = backups[name]
                    try:
                        _check(backup, snapshot)
                        # Only revert our own unchanged replacement, never a newer edit.
                        _check(path, current[name])
                        os.replace(backup, path)
                    except (ledger.LedgerError, OSError, ValueError, RuntimeError):
                        unresolved.append(name)
                if unresolved:
                    raise ledger.LedgerError("Rollback incomplete. Inspect these files before retrying: "
                                             + ", ".join(unresolved)) from exc
                raise


class Edit:
    """Single-target API for clients expecting a boolean result."""

    def __init__(self, root: Path, workspace: Path, name: str):
        self.root, self.name = root, name
        self._batch = MultiEdit(root, workspace, [name])

    def apply(self) -> bool:
        return bool(self._batch.apply())


def _targets(run: ledger.RunLedger, state: dict, relative_files: List[str]) -> List[str]:
    if (not isinstance(relative_files, (list, tuple)) or not 1 <= len(relative_files) <= 8
            or not all(isinstance(name, str) for name in relative_files)):
        raise ledger.LedgerError("Choose 1 to 8 explicit existing execution files.")
    workspace = run.workspace_root
    names = sorted(plan.normalize_paths(workspace, relative_files))
    if len(names) != len(relative_files):
        raise ledger.LedgerError("Each execution file must be specified only once.")
    scope = run._frozen_execution(state)["scope"]
    blocked = scope["forbidden_files"] + scope["locked_tests"] + state["locked_tests"]
    for name in names:
        if (not plan.matches_path(name, scope["allowed_files"]) or plan.matches_path(name, blocked)
                or any(p.lower() in (".git", ".orch") or ":" in p for p in Path(name).parts)
                or (workspace / name).samefile(workspace / state["plan_path"])
                or any((workspace / name).samefile(workspace / test) for test in state["locked_tests"])):
            raise ledger.LedgerError(f"Execution file is protected or outside the frozen scope: {name}")
        # Reject aliases that bypass case-sensitive plan patterns on macOS or Windows.
        directory = workspace
        for part in Path(name).parts:
            if part not in os.listdir(directory) or (directory / part).is_symlink():
                raise ledger.LedgerError(f"Use the exact existing workspace file name without links: {name}")
            directory = directory / part
    return names


def _make_private_directory(root: Path) -> None:
    """Create an exclusive directory that the caller's restricted token can use."""
    if sys.platform != "win32":
        root.mkdir(mode=0o700)
        return

    # An elevated Windows process can create files owned by Administrators.
    # The owner-only rule in mkdir(0o700) then leaves its restricted Codex
    # token unable to read the files. Name the actual user explicitly in the
    # protected ACL at creation. Never modify permissions on an existing path.
    import ctypes
    from ctypes import wintypes

    class SecurityAttributes(ctypes.Structure):
        _fields_ = [("length", wintypes.DWORD), ("descriptor", ctypes.c_void_p),
                    ("inherit", wintypes.BOOL)]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    security = ctypes.WinDLL("advapi32", use_last_error=True)
    # GetCurrentProcessToken() is a Windows SDK macro for the pseudo-handle -4.
    token = wintypes.HANDLE(-4)
    needed = wintypes.DWORD()
    security.GetTokenInformation(token, 1, None, 0, ctypes.byref(needed))  # TokenUser
    if ctypes.get_last_error() != 122 or not needed.value:  # ERROR_INSUFFICIENT_BUFFER
        raise ctypes.WinError(ctypes.get_last_error())
    user = ctypes.create_string_buffer(needed.value)
    if not security.GetTokenInformation(token, 1, user, needed, ctypes.byref(needed)):
        raise ctypes.WinError(ctypes.get_last_error())
    # TOKEN_USER starts with the pointer to the user's SID.
    sid = wintypes.LPWSTR()
    if not security.ConvertSidToStringSidW(ctypes.c_void_p.from_buffer(user), ctypes.byref(sid)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        acl = f"D:P(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(A;OICI;FA;;;{sid.value})"
        descriptor = ctypes.c_void_p()
        if not security.ConvertStringSecurityDescriptorToSecurityDescriptorW(
                acl, 1, ctypes.byref(descriptor), None):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            attrs = SecurityAttributes(ctypes.sizeof(SecurityAttributes), descriptor, False)
            if not kernel.CreateDirectoryW(str(root), ctypes.byref(attrs)):
                raise ctypes.WinError(ctypes.get_last_error())
        finally:
            kernel.LocalFree(descriptor)
    finally:
        kernel.LocalFree(sid)


def remove_owned_tree(root: Path, identity: os.stat_result) -> None:
    """Remove only a directory we created, even if Windows releases its handle late."""
    for attempt in range(7):
        if root.resolve() != root or not os.path.samestat(identity, root.lstat()):
            raise ValueError("Temporary directory replaced.")
        try:
            shutil.rmtree(root)
            return
        except OSError as exc:
            # Never repeat an edit or an archive. Only retry the removal itself.
            if attempt == 6 or getattr(exc, "winerror", None) not in (5, 32, 33, 145):
                raise
            time.sleep(.1 * 2 ** attempt)


@contextlib.contextmanager
def _staging(run: ledger.RunLedger, state: dict, files: List[str]) -> Iterator[Tuple[Path, List[str]]]:
    instance = state.get("role_instance") or ""
    if (state["active_mode"] != "orch-loop" or state["phase"] != "EXECUTING" or not isinstance(instance, str)
            or not re.fullmatch("[a-f0-9]{32}", instance)):
        raise ledger.LedgerError("A write requires an executing orch-loop role.")
    try:
        names = _targets(run, state, files)
        staging = run.run_dir / "roles"
        if run.run_dir.parent != run.workspace_root / ".orch" / "runs" or staging.resolve() != staging:
            raise ledger.LedgerError("Unsafe staging location.")
        staging.mkdir(exist_ok=True)
        root = staging / ("write-" + instance)
        _make_private_directory(root)
        identity = root.lstat()
        try:
            yield root, names
        finally:
            remove_owned_tree(root, identity)
    except (OSError, ValueError, RuntimeError) as exc:
        raise ledger.LedgerError(f"Could not stage or safely publish execution files: {exc}") from exc


@contextlib.contextmanager
def stage_many(run: ledger.RunLedger, state: dict, relative_files: List[str]) -> Iterator[MultiEdit]:
    with _staging(run, state, relative_files) as (root, names):
        yield MultiEdit(root, run.workspace_root, names)


@contextlib.contextmanager
def stage(run: ledger.RunLedger, state: dict, relative_file: str) -> Iterator[Edit]:
    with _staging(run, state, [relative_file]) as (root, names):
        yield Edit(root, run.workspace_root, names[0])
