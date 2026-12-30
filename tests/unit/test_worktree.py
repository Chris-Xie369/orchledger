"""Unit tests for core/worktree.py (static import wave split, .parallel-lock.json, and git worktrees)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from core import worktree


def _init_git_repo(repo_dir: Path) -> None:
    subprocess.run(["git", "init"], cwd=str(repo_dir), check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=str(repo_dir), check=True)
    subprocess.run(["git", "config", "user.name", "Test User"], cwd=str(repo_dir), check=True)
    (repo_dir / "README.md").write_text("# repo\n", encoding="utf-8")
    subprocess.run(["git", "add", "README.md"], cwd=str(repo_dir), check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=str(repo_dir), check=True, stdout=subprocess.PIPE)


def test_static_dependency_analysis_splits_shared_base_and_leaves(tmp_path: Path) -> None:
    pkg = tmp_path / "pkg"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "base.py").write_text("VALUE = 1\n", encoding="utf-8")
    (pkg / "leaf_a.py").write_text("from pkg.base import VALUE\nA = VALUE + 1\n", encoding="utf-8")
    (pkg / "leaf_b.py").write_text("from . import base\nB = base.VALUE + 2\n", encoding="utf-8")
    (pkg / "leaf_c.py").write_text("C = 99\n", encoding="utf-8")

    files = ["pkg/base.py", "pkg/leaf_a.py", "pkg/leaf_b.py", "pkg/leaf_c.py"]
    result = worktree.analyze_dependencies(tmp_path, files, fan_in_threshold=2)

    assert result["shared_base"] == ["pkg/base.py"]
    assert result["parallel_leaves"] == ["pkg/leaf_a.py", "pkg/leaf_b.py", "pkg/leaf_c.py"]
    assert result["fan_in"]["pkg/base.py"] == 2
    assert result["edges"]["pkg/leaf_a.py"] == ["pkg/base.py"]
    assert result["edges"]["pkg/leaf_b.py"] == ["pkg/base.py"]


def test_parallel_lock_rejects_overlap_and_checks_worker_scope(tmp_path: Path) -> None:
    with pytest.raises(worktree.LockOverlapError):
        worktree.write_parallel_lock(
            tmp_path,
            {"worker-a": ["src/shared.py"], "worker-b": ["src/shared.py"]},
        )

    lock_payload = worktree.write_parallel_lock(
        tmp_path,
        {"worker-a": ["src/a.py"], "worker-b": ["src/b.py"]},
        shared_base=["src/base.py"],
    )
    assert lock_payload["workers"]["worker-a"] == ["src/a.py"]

    ok_own, _ = worktree.check_worker_write_allowed(tmp_path, "worker-a", "src/a.py")
    assert ok_own is True

    ok_other, reason_other = worktree.check_worker_write_allowed(tmp_path, "worker-a", "src/b.py")
    assert ok_other is False
    assert "outside worker 'worker-a' scope" in reason_other

    ok_trav, _ = worktree.check_worker_write_allowed(tmp_path, "worker-a", "src/../src/b.py")
    assert ok_trav is False

    ok_unknown, _ = worktree.check_worker_write_allowed(tmp_path, "unknown", "src/a.py")
    assert ok_unknown is False


def test_git_worktree_lifecycle_protects_dirty_changes(tmp_path: Path) -> None:
    _init_git_repo(tmp_path)

    wt = worktree.create_worktree(tmp_path, "worker-a")
    wt_path = Path(wt["path"])
    assert wt_path.is_dir()
    assert wt["branch"] == "orch/worker-a"

    listed = worktree.list_worktrees(tmp_path)
    assert any(item["path"] == str(wt_path.resolve()) for item in listed)

    # Uncommitted file inside worktree triggers DirtyWorktreeError unless force=True
    (wt_path / "dirty.txt").write_text("uncommitted work\n", encoding="utf-8")
    assert worktree.has_uncommitted_changes(wt_path) is True
    with pytest.raises(worktree.DirtyWorktreeError):
        worktree.remove_worktree(tmp_path, "worker-a", force=False)

    removed = worktree.remove_worktree(tmp_path, "worker-a", force=True)
    assert removed["removed"] is True
    assert not wt_path.exists()
