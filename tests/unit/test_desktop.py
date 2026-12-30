"""The setup worker must leave unrelated files, settings and project data alone."""
import json
import os
import zipfile

import pytest

from core import __version__
from desktop.manager import Manager, Problem, unpack
from desktop.profiles import BIN, configure, without_chat


@pytest.fixture
def setup(tmp_path, monkeypatch):
    archive = tmp_path / "release.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr(BIN, "fixture")
    m = Manager(tmp_path, "opencode2", archive, sandbox=True)
    m.config.parent.mkdir(parents=True)
    m.config.write_bytes(b'{"instructions":["custom.md"], "mcp": {"other": {}}}\r\n')
    monkeypatch.setattr(m, "verify", lambda record: __version__)
    return m


def test_restore_exact_original(setup):
    original = setup.config.read_bytes()
    for _ in range(2):
        assert setup.apply("install") == __version__
        config = json.loads(setup.config.read_bytes())
        assert config["instructions"][0] == "custom.md" and len(config["instructions"]) == 6
        assert config["mcp"]["other"] == {} and "orchledger" in config["mcp"]
        assert setup.backup.read_bytes() == original
    setup.apply("remove")
    assert setup.config.read_bytes() == original
    assert not any(p.exists() for p in (setup.dest, setup.backup, setup.record))
    with pytest.raises(Problem):
        setup.apply("remove")


@pytest.mark.parametrize("existing", [False, True])
def test_rollback_after_failed_verification(setup, existing, monkeypatch):
    if existing:
        setup.apply("install")
    paths = (setup.record, setup.config, setup.backup, setup.dest / BIN)

    def snapshot():
        return [f.read_bytes() if f.exists() else None for f in paths]

    before = snapshot()
    with zipfile.ZipFile(setup.archive, "w") as z:
        z.writestr(BIN, "broken upgrade")

    def fail(record):
        raise OSError("simulated failure")
    monkeypatch.setattr(setup, "verify", fail)
    with pytest.raises(OSError):
        setup.apply("install")
    assert snapshot() == before
    assert not (setup.root / "opencode2.recovery").exists()


@pytest.mark.parametrize("target", ["config", "backup", "dest"])
def test_changed_files_prevent_replacement_or_removal(setup, target):
    setup.apply("install")
    file = setup.dest / "mine" if target == "dest" else getattr(setup, target)
    file.write_bytes(b"new user data")
    for action in ("install", "remove", "check"):
        with pytest.raises(Problem):
            setup.apply(action)
        assert file.read_bytes() == b"new user data"


def test_busy_and_interrupted_setup(setup):
    with setup.lock(), pytest.raises(Problem):
        setup.apply("install")
    (setup.root / "opencode2.recovery").mkdir()
    with pytest.raises(Problem):
        setup.apply("install")
    assert not setup.dest.exists()


@pytest.mark.skipif(os.name == "nt", reason="Symlink creation can require elevation")
def test_redirected_profile(setup):
    (setup.home / ".orchledger").symlink_to(setup.config.parent, target_is_directory=True)
    with pytest.raises(Problem):
        Manager(setup.home, setup.host, setup.archive, sandbox=True)


@pytest.mark.parametrize("invalid", [b'{"plugins":[],"plugins":[]}', b'{"plugin":[]}',
                                      b'{"mcp":{"orchledger":{}}}', b'{"instructions":"custom"}'])
def test_conflicting_settings(setup, invalid):
    setup.config.write_bytes(invalid)
    with pytest.raises(Problem):
        setup.apply("install")
    assert setup.config.read_bytes() == invalid and not setup.dest.exists()


@pytest.mark.parametrize("name", ["../escape", "a/../escape", "C:/escape", "a\\escape", "/escape", "FILE"])
def test_unexpected_zip_names(tmp_path, name):
    with zipfile.ZipFile(tmp_path / "bad.zip", "w") as z:
        z.writestr("file", "first")
        z.writestr(name.replace("\\", "~"), "bad")
    # Windows normalizes backslashes in writestr. Preserve the raw input for the reader.
    if "\\" in name:
        archive = tmp_path / "bad.zip"
        archive.write_bytes(archive.read_bytes().replace(b"a~escape", b"a\\escape"))
    with pytest.raises(Problem):
        unpack(tmp_path / "bad.zip", tmp_path / "extract")
    assert not (tmp_path / "escape").exists()


@pytest.mark.skipif(os.name == "nt", reason="Hermes requires POSIX shell hooks")
def test_yaml_roundtrip_and_conflicts(tmp_path):
    yaml = pytest.importorskip("yaml")
    original = b"# preferences\nmodel: 'yes'\nskills:\n  enabled: true\nmcp_servers: {}\n"
    result = configure(original, tmp_path / "space here", "hermes")
    data = yaml.safe_load(result)
    assert result.startswith(b"# preferences\nmodel: 'yes'") and data["skills"]["enabled"]
    assert data["hooks"]["pre_tool_call"][0]["fail_closed"]
    for bad in (result, b"hooks: &enabled {}\nother: *enabled", b"skills: {}\nskills: {}"):
        with pytest.raises(Problem):
            configure(bad, tmp_path, "hermes")


def test_chat_only_owns_one_server(tmp_path):
    original = b'{"mcpServers":{"other":{"args":[]}}, "preference":true}\n'
    settings = configure(original, tmp_path, "claude-chat")
    assert without_chat(settings, original, tmp_path) == original
    with pytest.raises(Problem):
        configure(settings, tmp_path, "claude-chat")
    doc = json.loads(settings)
    doc["preference"] = False
    edited = without_chat(json.dumps(doc), original, tmp_path)
    assert json.loads(edited) == {"mcpServers": {"other": {"args": []}}, "preference": False}
    doc["mcpServers"]["orchledger"]["args"] = ["unknown"]
    with pytest.raises(Problem):
        without_chat(json.dumps(doc), original, tmp_path)


def test_chat_preserves_later_preferences(tmp_path):
    new = configure(b"", tmp_path, "claude-chat")
    assert without_chat(new, None, tmp_path) is None
    custom = dict(json.loads(new), preferences={"language": "zh"})
    assert json.loads(without_chat(json.dumps(custom), None, tmp_path)) == {"preferences": {"language": "zh"}}
