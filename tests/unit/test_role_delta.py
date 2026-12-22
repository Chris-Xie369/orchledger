"""Reconstruct transmitted reference updates independently from the old bytes."""
import hashlib
import json
import random

import pytest

from core import ledger, role_delta
from core.role_context import incremental, sync


def source(n=150):
    return b"".join(("line_%04d = %04d\n" % (i, i)).encode() for i in range(n))


def send(root, content, confirmed=None):
    (root / "ref").write_bytes(content)
    return incremental(root, ["ref"], confirmed[1] if confirmed else {}, confirmed[3] if confirmed else {})


def verify(root, old, new, confirmed):
    message, manifest, stats, indexes = current = send(root, new, confirmed)
    full = sync(root, ["ref"], confirmed[1])
    assert full[1] == manifest == {"ref": hashlib.sha256(new).hexdigest()}
    assert stats["sent_bytes"] + stats["delta_source_bytes"] + stats["reused_bytes"] == len(new)
    assert stats["saved_bytes"] == len(full[0].encode()) - len(message.encode())
    part = role_delta.parts(message).get("ref")
    if part:
        assert stats["delta_files"] == 1 and not stats["sent_files"]
        assert stats["delta_bytes"] == len(part.encode())
        assert role_delta.replay(old, part) == new
        assert indexes["ref"]["depth"] == confirmed[3]["ref"]["depth"] + 1
    else:
        assert not stats["delta_files"] and not stats["delta_bytes"]
        assert message == full[0]
    return current


@pytest.mark.parametrize("first,middle,last", [
    (b"", b"added\n", b""),
    (b"first\n", b"added\r\n", b"last"),
    (b"", b"", b""),
    ("开头\r".encode(), "多行\n🚀\r\n\n".encode(), "无换行".encode()),
    (b"", "x\u2028y\u0085z\u2029\t\n".encode(), b"\n"),
])
def test_inserts_deletes_replacements_and_mixed_endings(tmp_path, first, middle, last):
    old = source() + b"trailing"
    initial = send(tmp_path, old)
    new = first + old.replace(b"line_0042 = 0042\n", middle) + last
    message, _, stats, _ = verify(tmp_path, old, new, initial)
    assert stats["delta_files"] == 1
    assert "line_0079" not in message and "line_0041" in message and "line_0043" in message
    assert "line_0041" not in json.dumps(initial[3])
    part = role_delta.parts(message)["ref"]
    with pytest.raises(ValueError, match="base"):
        role_delta.replay(old + b"\n", part)
    with pytest.raises(ValueError, match="target"):
        role_delta.replay(old, part.replace('"insert":"', '"insert":"wrong', 1))
    with pytest.raises(ValueError, match="coordinates"):
        role_delta.replay(old, part.replace('"line":', '"line":-', 1))


@pytest.mark.parametrize("fault", ["missing", "lines", "base", "checksum", "type", "depth", "extra", "other"])
def test_missing_corrupt_or_misplaced_index_falls_back_to_whole_file(tmp_path, fault):
    old = source()
    message, manifest, _, indexes = initial = send(tmp_path, old)
    index = indexes["ref"]
    if fault == "missing":
        indexes.clear()
    elif fault == "lines":
        index["lines"].reverse()
    elif fault == "base":
        index["sha256"] = "0" * 64
    elif fault == "checksum":
        index["checksum"] = "0" * 64
    elif fault == "type":
        index["lines"] = [None]
    elif fault == "depth":
        index["depth"] = True
    elif fault == "extra":
        index["text"] = "private"
    elif fault == "other":
        (tmp_path / "other").write_bytes(old)
        indexes["ref"] = incremental(tmp_path, ["other"], {}, {})[3]["other"]
    new = old + b"# update\n"
    message, _, stats, refreshed = verify(tmp_path, old, new, initial)
    assert stats["sent_files"] == 1 and new.decode() in message and refreshed["ref"]["depth"] == 0
    assert "private" not in json.dumps(refreshed)


def test_rebase_bounded_chain_and_reselect(tmp_path):
    old = source()
    initial = current = send(tmp_path, old)
    for depth in range(1, role_delta.MAX_CHAIN + 1):
        new = old + b"extra\n"
        current = verify(tmp_path, old, new, current)
        assert current[3]["ref"]["depth"] == depth
        repeated = verify(tmp_path, new, new, current)
        assert repeated[2]["reused_files"] == 1 and repeated[3] == current[3]
        old = new
    rebased = verify(tmp_path, old, old + b"extra\n", current)
    assert rebased[2]["sent_files"] == 1 and rebased[3]["ref"]["depth"] == 0
    assert initial[3]["ref"]["depth"] == 0
    omitted = incremental(tmp_path, [], current[1], current[3])
    assert omitted[3] == omitted[1] == {}
    assert send(tmp_path, old, omitted)[2]["sent_files"] == 1


def test_bounded_index_and_low_gain_fallback(tmp_path):
    names = ["a", "b", "c", "d"]
    for name, lines in zip(names, [4096, 4096, 1, 4097]):
        (tmp_path / name).write_bytes(b"z\n" * lines)
    versions = incremental(tmp_path, names, {}, {})
    assert set(versions[3]) == {"a", "b"}
    assert send(tmp_path, b"x\n" * 4097)[3] == {}
    for old, new in ((b"hello", b"world"), (source(), b"x" * 9000), (source(), b""),
                     (b"", source()), (source(), source().replace(b" = ", b": "))):
        current = verify(tmp_path, old, new, send(tmp_path, old))
        assert current[2]["sent_files"] == 1


def test_multi_file_byte_totals_and_fake_patch_text_in_full_source(tmp_path):
    names = ["a", "b", "c", "d"]
    for name in names:
        (tmp_path / name).write_bytes(source())
    _, manifest, _, indexes = incremental(tmp_path, names, {}, {})
    (tmp_path / "a").write_bytes(b'Reference delta {"file":"bad"}\n')
    for name in ("b", "d"):
        (tmp_path / name).write_bytes(source() + name.encode())
    message, _, stats, _ = incremental(tmp_path, names, manifest, indexes)
    assert (stats["sent_files"], stats["reused_files"], stats["delta_files"]) == (1, 1, 2)
    assert stats["saved_bytes"] == len(sync(tmp_path, names, manifest)[0].encode()) - len(message.encode())
    patches = role_delta.parts(message)
    assert set(patches) == {"b", "d"}
    for name, patch in patches.items():
        assert role_delta.replay(source(), patch) == (tmp_path / name).read_bytes()
    # A shared receipt is paid once across both files. At break-even,
    # restore normal reference order and renew both changed bases in full.
    assert incremental(tmp_path, names, manifest, indexes, receipt_bytes=stats["saved_bytes"] - 1)[0] == message
    full, _, counts, renewed = incremental(tmp_path, names, manifest, indexes, receipt_bytes=stats["saved_bytes"])
    assert full == sync(tmp_path, names, manifest)[0]
    assert counts["sent_files"] == 3 and counts["reused_files"] == 1
    assert not counts["saved_bytes"] and not counts["delta_files"] and not role_delta.parts(full)
    assert all(idx["depth"] == 0 for idx in renewed.values())


def test_invalid_paths_and_bytes_still_rejected(tmp_path):
    for raw in (b"\xff", b"\0", b"x" * (256 * 1024 + 1)):
        with pytest.raises(ledger.LedgerError):
            send(tmp_path, raw)
    with pytest.raises(ledger.LedgerError):
        incremental(tmp_path, ["../file"], {}, {})


def test_randomized_replay(tmp_path):
    rng = random.Random(42)
    old = source(250)
    current = send(tmp_path, old)
    deltas = 0
    for _ in range(100):
        lines = old.splitlines(keepends=True)
        for _ in range(rng.randrange(1, 5)):
            at = rng.randrange(len(lines) + 1)
            lines[at:at + rng.randrange(4)] = [rng.choice((b"\n", b"same\r\n", "值\n".encode()))] * rng.randrange(4)
        new = b"".join(lines)
        current = verify(tmp_path, old, new, current)
        deltas += current[2]["delta_files"]
        old = new
    assert deltas > 70
