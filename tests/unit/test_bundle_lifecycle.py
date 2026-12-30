"""Recovery and ownership checks shared by all script-installed bundles."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts import install


@pytest.mark.parametrize("host", install.SUPPORTED_INSTALL_HOSTS)
def test_upgrade_and_uninstall_are_reversible(host: str, tmp_path: Path) -> None:
    target = tmp_path / "plugin store" / "orchledger"
    preview = install.manage_bundle(host, ["route"], target, True)
    assert not target.parent.exists()
    first = install.manage_bundle(host, ["route"], target, False)
    assert first["files"] == preview["files"]
    original = target / "local-file"
    original.write_text("mine")
    with pytest.raises(ValueError):
        install.manage_bundle("codex" if host != "codex" else "opencode", [], target, False)
    assert original.read_text() == "mine"
    updated = install.manage_bundle(host, ["swarm"], target, False)
    assert not (target / "skills/route").exists()
    assert (target / "skills/swarm/SKILL.md").exists()
    old = Path(updated["backup"])
    assert (old / "local-file").read_text() == "mine"
    assert (old / "skills/route/SKILL.md").exists()
    for p in target.glob("*.json"):
        assert ".orchledger-backups" not in p.read_text(encoding="utf-8")
    install.manage_bundle(host, [], target, True, uninstall=True)
    assert target.is_dir()
    removed = install.manage_bundle(host, [], target, False, uninstall=True)
    assert not target.exists()
    assert (Path(removed["backup"]) / "core/orchctl.py").is_file()
    old.rename(target)
    assert original.read_text() == "mine"


def test_legacy_conflict_and_explicit_migration(tmp_path: Path) -> None:
    parent = tmp_path / "plugins"
    target, old = parent / "orchledger", parent / "orch-suite"
    (old / "core").mkdir(parents=True)
    (old / "plugin.json").write_text(json.dumps({"name": "orch-suite"}))
    (old / "core/orchctl.py").write_text("original")
    (old / "core/__init__.py").write_text('__display_name__ = "OrchLedger"')
    with pytest.raises(ValueError, match="--migrate"):
        install.manage_bundle("antigravity", [], target, False)
    preview = install.manage_bundle("antigravity", [], target, True, migrate=True)
    assert Path(preview["previous"]) == old.resolve() and not target.exists()
    result = install.manage_bundle("antigravity", [], target, False, migrate=True)
    backup = Path(result["backup"])
    assert not old.exists() and parent.resolve() not in backup.parents
    assert (backup / "core/orchctl.py").read_text() == "original"
    assert json.loads((target / "plugin.json").read_text())["name"] == "orchledger"


def test_unmanaged_or_linked_directory_stays_untouched(tmp_path: Path) -> None:
    dest = tmp_path / "other"
    dest.mkdir()
    (dest / "note").write_text("keep")
    for uninstall in (True, False):
        with pytest.raises(ValueError):
            install.manage_bundle("codex", [], dest, False, uninstall=uninstall)
    assert (dest / "note").read_text() == "keep"
    other = tmp_path / "managed"
    install.manage_bundle("codex", [], other, False)
    link = tmp_path / "link"
    try:
        link.symlink_to(other, target_is_directory=True)
    except OSError:
        return  # Some Windows accounts lack directory symlink privileges.
    with pytest.raises(ValueError):
        install.manage_bundle("codex", [], link, False, uninstall=True)
    assert (other / "core/orchctl.py").exists()


def test_failed_swap_recovers_previous_bundle(tmp_path: Path, monkeypatch) -> None:
    dest = tmp_path / "orchledger"
    install.manage_bundle("codex", ["boost"], dest, False)
    original = Path.rename

    def simulate_failure(source, to):
        if source.name == "bundle" and to == dest.resolve():
            raise OSError("in use")
        return original(source, to)

    monkeypatch.setattr(Path, "rename", simulate_failure)
    with pytest.raises(OSError, match="in use"):
        install.manage_bundle("codex", [], dest, False)
    assert (dest / "skills/boost/SKILL.md").exists()


def test_linked_controller_and_backup_are_refused(tmp_path):
    dest, other = tmp_path / "orchledger", tmp_path / "other"
    other.mkdir()
    install.manage_bundle("codex", [], dest, False)
    script = dest / "core/orchctl.py"
    script.rename(other / "original")
    try:
        script.symlink_to(other / "original")
    except OSError:
        pytest.skip("Host does not support symlinks")
    with pytest.raises(ValueError, match="isolated"):
        install.manage_bundle("codex", [], dest, False, uninstall=True)
    assert script.is_symlink() and script.is_file()
    plugins = tmp_path / "another"
    plugins.mkdir()
    (plugins / ".orchledger-backups").symlink_to(other, target_is_directory=True)
    with pytest.raises(ValueError, match="backup directory"):
        install.manage_bundle("codex", [], plugins / "orchledger", False)
    assert list(other.iterdir()) == [other / "original"]
