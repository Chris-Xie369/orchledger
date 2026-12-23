"""One confirmed turn is the entire reuse boundary for approved files."""
import hashlib
import os
from pathlib import Path

import pytest

from core import ledger
from core.role_context import sync


def test_sync_tracks_path_and_raw_revision_without_caching_text(tmp_path):
    first = "接口\r\n".encode()
    second = b"unchanged text\n"
    (tmp_path / "src").mkdir()
    (tmp_path / "src/a").write_bytes(first)
    (tmp_path / "b").write_bytes(second)
    files = ["./src/a", "b"]
    message, confirmed, stats = sync(tmp_path, files, {})
    assert first.decode() in message and second.decode() in message
    assert confirmed == {"src/a": hashlib.sha256(first).hexdigest(), "b": hashlib.sha256(second).hexdigest()}
    assert stats == dict(sent_bytes=len(first + second), reused_bytes=0, sent_files=2, reused_files=0)

    # Only the line ending changed. Reordering the list must not invalidate b.
    (tmp_path / "src/a").write_bytes(first[:-2] + b"\n")
    message, changed, stats = sync(tmp_path, ["b", "src/a"], confirmed)
    assert "接口\n" in message and '"b"' in message and second.decode() not in message
    assert changed != confirmed and changed["b"] == confirmed["b"]
    assert stats == dict(sent_bytes=len(first) - 1, reused_bytes=len(second), sent_files=1, reused_files=1)

    # A rejected response cannot update the caller's confirmed manifest.
    assert sync(tmp_path, ["b", "src/a"], confirmed) == (message, changed, stats)
    assert sync(tmp_path, files, changed)[2]["reused_files"] == 2
    assert sync(tmp_path, files, {})[2]["sent_files"] == 2


def test_omission_drops_reference_even_when_a_new_name_has_identical_bytes(tmp_path):
    for name in ("a", "b"):
        (tmp_path / name).write_bytes(b"approved")
    _, initial, _ = sync(tmp_path, ["a"], {})
    (tmp_path / "a").unlink()
    message, state, _ = sync(tmp_path, ["b"], initial)
    assert "approved" in message and list(state) == ["b"]
    assert sync(tmp_path, [], state) == ("", {}, dict(sent_files=0, reused_files=0, sent_bytes=0, reused_bytes=0))


def test_aggregate_bound_also_counts_unchanged_files(tmp_path):
    (tmp_path / "a").write_bytes(b"x" * (256 * 1024))
    (tmp_path / "b").write_bytes(b"")
    names = ["a", "b"]
    _, manifest, stats = sync(tmp_path, names, {})
    assert stats["sent_bytes"] == 256 * 1024 and stats["sent_files"] == 2
    (tmp_path / "b").write_bytes(b"y")
    with pytest.raises(ledger.LedgerError, match="256 KiB"):
        sync(tmp_path, names, manifest)


@pytest.mark.parametrize("files", [
    ["./x", "x"], [""], [None], ["sub/../x"], ["missing"], ["sub"], ["*"], ["C:/x"],
    [".GiT/config"], ["sub/.ORCH/ledger"], ["x:stream"], "x",
])
def test_invalid_or_protected_selection(tmp_path, files):
    (tmp_path / "x").write_bytes(b"content")
    for name in (".GiT/config", "sub/.ORCH/ledger"):
        path = tmp_path / name
        path.parent.mkdir(parents=True)
        path.write_bytes(b"private")
    with pytest.raises(ledger.LedgerError):
        sync(tmp_path, files, {})


@pytest.mark.skipif(os.sep != "/", reason="Backslash is a separator on Windows")
def test_literal_backslash_never_redirects_to_another_file(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src/private").write_bytes(b"not selected")
    with pytest.raises(ledger.LedgerError):
        sync(tmp_path, [r"src\private"], {})


@pytest.mark.parametrize("payload", [b"\xff", b"\x00"])
def test_recheck_text_even_when_manifest_matches(tmp_path, payload):
    (tmp_path / "x").write_bytes(payload)
    with pytest.raises(ledger.LedgerError):
        sync(tmp_path, ["x"], {"x": hashlib.sha256(payload).hexdigest()})


@pytest.mark.parametrize("invalid", [None, [], {"x": None}, {"x": "invalid"}, {123: "a" * 64}])
def test_malformed_previous_state_fails_closed(tmp_path, invalid):
    (tmp_path / "x").write_bytes(b"ok")
    with pytest.raises(ledger.LedgerError, match="manifest"):
        sync(tmp_path, ["x"], invalid)


@pytest.mark.parametrize("kind", ["symlink", "parent", "hardlink"])
def test_existing_digest_cannot_approve_linked_source(tmp_path, kind):
    src = tmp_path / "sub"
    src.mkdir()
    target = src / "x"
    target.write_bytes(b"content")
    _, manifest, _ = sync(tmp_path, ["sub/x"], {})
    try:
        if kind == "hardlink":
            os.link(target, tmp_path / "linked")
        elif kind == "parent":
            src.symlink_to(src.rename(tmp_path / "other"), target_is_directory=True)
        else:
            target.symlink_to(target.rename(tmp_path / "moved"))
    except OSError:
        pytest.skip("Creating links is unavailable")
    with pytest.raises(ledger.LedgerError):
        sync(tmp_path, ["sub/x"], manifest)


def test_detect_replacement_between_stat_and_read(tmp_path, monkeypatch):
    target = tmp_path / "x"
    target.write_bytes(b"content")
    new = tmp_path / "replacement"
    new.write_bytes(b"new")
    open_file = Path.open

    def swap(path, *args, **kwargs):
        if path == target:
            new.replace(path)
        return open_file(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", swap)
    with pytest.raises(ledger.LedgerError, match="opening"):
        sync(tmp_path, ["x"], {})
