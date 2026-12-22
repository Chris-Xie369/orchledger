"""Give an executor a disposable, one-file workspace. Publish only after revalidation."""
from __future__ import annotations

import contextlib
import os
import re
import shutil
import stat
import tempfile
from pathlib import Path
from typing import Iterator, Tuple

from core import ledger, plan


_LIMIT = 1024 * 1024


def _read(path: Path) -> Tuple[os.stat_result, bytes]:
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or path.resolve(strict=True) != path
            or info.st_size > _LIMIT or info.st_mode & (stat.S_ISUID | stat.S_ISGID)):
        raise ledger.LedgerError("Expected a regular file up to 1 MiB without links.")
    with path.open("rb") as handle:
        if not os.path.samestat(info, os.fstat(handle.fileno())):
            raise ledger.LedgerError("File changed while opening.")
        data = handle.read(_LIMIT + 1)
    if len(data) > _LIMIT or b"\0" in data:
        raise ledger.LedgerError("Only UTF-8 text up to 1 MiB is supported.")
    data.decode("utf-8")
    return info, data


class Edit:
    def __init__(self, root: Path, workspace: Path, name: str):
        self.root = root
        self.name = name
        self._source = workspace / name
        self._info, self._original = _read(self._source)
        directory = root
        self._directories = [(root, root.lstat())]
        for part in Path(name).parts[:-1]:
            directory = directory / part
            directory.mkdir()
            self._directories.append((directory, directory.lstat()))
        with (root / name).open("xb") as handle:
            handle.write(self._original)

    def _check_source(self) -> None:
        info, content = _read(self._source)
        if (not os.path.samestat(info, self._info) or content != self._original
                or info.st_mode != self._info.st_mode or info.st_mtime_ns != self._info.st_mtime_ns):
            raise ledger.LedgerError("Source changed during execution. No edit applied.")

    def apply(self) -> bool:
        """The caller holds the ledger lock and has rechecked the run and frozen plan."""
        for (directory, info), part in zip(self._directories, Path(self.name).parts):
            if not os.path.samestat(info, directory.lstat()) or os.listdir(directory) != [part]:
                raise ledger.LedgerError("Executor changed the staging directory or wrote extra files.")
        _, output = _read(self.root / self.name)
        self._check_source()
        if output == self._original:
            return False
        fd, tmp = tempfile.mkstemp(dir=str(self._source.parent))
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(output)
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(tmp, stat.S_IMODE(self._info.st_mode))
            self._check_source()
            os.replace(tmp, self._source)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
        return True


@contextlib.contextmanager
def stage(run: ledger.RunLedger, state: dict, relative_file: str) -> Iterator[Edit]:
    """Stage only an explicitly selected existing file from the frozen execution scope."""
    instance = state.get("role_instance") or ""
    if (state["active_mode"] != "orch-loop" or state["phase"] != "EXECUTING" or not isinstance(instance, str)
            or not re.fullmatch("[a-f0-9]{32}", instance)):
        raise ledger.LedgerError("A write requires an executing orch-loop role.")
    workspace = run.workspace_root
    try:
        name = plan.normalize_paths(workspace, [relative_file])[0]
        scope = run._frozen_execution(state)["scope"]
        blocked = scope["forbidden_files"] + scope["locked_tests"] + state["locked_tests"]
        if (not plan.matches_path(name, scope["allowed_files"]) or plan.matches_path(name, blocked)
                or any(p.lower() in (".git", ".orch") or ":" in p for p in Path(name).parts)
                or (workspace / name).samefile(workspace / state["plan_path"])
                or any((workspace / name).samefile(workspace / test) for test in state["locked_tests"])):
            raise ledger.LedgerError("Execution file is protected or outside the frozen scope.")
        # Reject aliases that bypass case-sensitive plan patterns on macOS or Windows.
        directory = workspace
        for part in Path(name).parts:
            if part not in os.listdir(directory) or (directory / part).is_symlink():
                raise ledger.LedgerError("Use the exact existing workspace file name.")
            directory = directory / part
        staging = run.run_dir / "roles"
        if (run.run_dir.parent != workspace / ".orch" / "runs" or staging.resolve() != staging):
            raise ledger.LedgerError("Unsafe staging location.")
        staging.mkdir(exist_ok=True)
        root = staging / ("write-" + instance)
        root.mkdir(mode=0o700)
        identity = root.lstat()
        try:
            yield Edit(root, workspace, name)
        finally:
            # Never clean a directory we did not create.
            if root.resolve() == root and root.exists() and os.path.samestat(identity, root.lstat()):
                shutil.rmtree(root)
    except (OSError, ValueError, RuntimeError) as exc:
        raise ledger.LedgerError("Could not stage or safely publish the executor's file.") from exc
