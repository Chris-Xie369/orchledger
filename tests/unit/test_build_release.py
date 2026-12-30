import hashlib
import json
from pathlib import Path
import shutil
import zipfile

import pytest

from scripts.build_release import ROOT, check_handoff_core, pack, verify_archive
from scripts.distribution import STATIC_TARGETS, local_entries, static_entries


def test_handoff_check_uses_the_source_tree_and_both_bundles(tmp_path):
    for folder in ("core", "tests", "reports"):
        (tmp_path / folder).mkdir()
    module = tmp_path / "core/role.py"
    module.write_bytes(b"original")
    evidence = Path("reports")
    for project in ("click", "packaging"):
        contract = tmp_path / "tests" / f"trial_{project}_contract.py"
        contract.write_bytes(project.encode())
        record = dict(phase="COMPLETED", source=project + "-1",
                      core_sha256={module.name: hashlib.sha256(module.read_bytes()).hexdigest()},
                      contract_sha256=hashlib.sha256(contract.read_bytes()).hexdigest())
        (tmp_path / evidence / (project + ".json")).write_text(json.dumps(record), encoding="utf-8")

    bundles = [tmp_path / "ledger.zip", tmp_path / "full.zip"]
    for path in bundles:
        with zipfile.ZipFile(path, "w") as archive:
            archive.write(module, "core/role.py")
    check_handoff_core(tmp_path, evidence, bundles)
    for other in (tmp_path / evidence, Path("../reports")):
        with pytest.raises(ValueError, match="inside the source"):
            check_handoff_core(tmp_path, other, bundles)
    for path in (module, *sorted((tmp_path / "tests").glob("*.py"))):
        original = path.read_bytes()
        path.write_bytes(b"changed")
        with pytest.raises(ValueError, match="does not match"):
            check_handoff_core(tmp_path, evidence, bundles)
        path.write_bytes(original)
    with zipfile.ZipFile(bundles[1], "w") as archive:
        archive.writestr("core/role.py", b"changed")
    with pytest.raises(ValueError, match="full.zip"):
        check_handoff_core(tmp_path, evidence, bundles)


def test_archive_preserves_source_and_rejects_unsafe_or_changed_entries(tmp_path):
    source = tmp_path / "fixture"
    for d in ("core", "schemas"):
        (source / d).mkdir(parents=True)
    (source / "core/check.py").write_bytes(b"example")
    (source / "schemas/check.json").write_bytes(b"{}")
    (source / "LICENSE").write_bytes(b"license")
    archive = tmp_path / "a-fixture.zip"
    other = tmp_path / "b-fixture.zip"
    for path in (archive, other):
        pack(source, path, {".": "."})
        verify_archive(path, source, "unused")
    assert archive.read_bytes() == other.read_bytes()
    with zipfile.ZipFile(archive, "a") as z:
        z.writestr("core/extra.py", "diff")
    with pytest.raises(ValueError, match="differs"):
        verify_archive(archive, source, "unused")
    for i, name in enumerate(("../bad", ".orch/state.json", "/absolute", "C:/path", "ab\\cd", "license")):
        path = tmp_path / f"{i}-fixture.zip"
        path.write_bytes(other.read_bytes())
        with zipfile.ZipFile(path, "a") as z:
            # Windows zipfile normalizes backslashes while writing. Inject
            # the raw name into both directory records after the ZIP is closed.
            z.writestr("X" * len(name), "bad")
        path.write_bytes(path.read_bytes().replace(b"X" * len(name), name.encode("ascii")))
        with pytest.raises(ValueError):
            verify_archive(path, source, "unused")


@pytest.mark.parametrize("target", STATIC_TARGETS)
def test_public_archives_reject_extra_scripts(tmp_path, target):
    archive = tmp_path / f"test-{target}.zip"
    pack(ROOT, archive, static_entries(target))
    verify_archive(archive, ROOT, "unused")
    with zipfile.ZipFile(archive, "a") as z:
        z.writestr("core/unexpected.py", "pass")
    with pytest.raises(ValueError, match="Invalid static plugin"):
        verify_archive(archive, ROOT, "unused")


def test_enhanced_archive_requires_exact_hooks_and_files(tmp_path):
    source = tmp_path.resolve() / "source"
    for rel in local_entries():
        src, dest = ROOT / rel, source / rel
        if src.is_dir():
            shutil.copytree(src, dest, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store"))
        else:
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dest)
    path = tmp_path / "enhanced-local.zip"
    pack(source, path, local_entries())
    verify_archive(path, source, "unused")
    hooks = source / "adapters/codex/hooks.json"
    original = hooks.read_bytes()
    hooks.write_bytes(b"{}")
    with pytest.raises(ValueError, match="Local integration"):
        verify_archive(path, source, "unused")
    hooks.write_bytes(original)
    with zipfile.ZipFile(path, "a") as z:
        z.writestr("extra.txt", "unexpected")
    with pytest.raises(ValueError, match="Local integration"):
        verify_archive(path, source, "unused")


def test_root_and_nested_links_are_never_followed(tmp_path):
    source = tmp_path.resolve()
    folder = source / "files"
    folder.mkdir()
    (source / "other").write_text("example", encoding="utf-8")
    try:
        (folder / "link").symlink_to(source / "other")
    except OSError:
        pytest.skip("Symlinks unavailable")
    for item in ("files/link", "files"):
        with pytest.raises(ValueError, match="link"):
            pack(source, source / "invalid.zip", {item: "test"})
