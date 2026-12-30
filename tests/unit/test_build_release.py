import hashlib
import json
from pathlib import Path
import zipfile

import pytest

from scripts.build_release import check_handoff_core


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
    from scripts.build_release import pack, verify_archive

    source = tmp_path / "fixture"
    for d in ("core", "schemas"):
        (source / d).mkdir(parents=True)
    (source / "core/check.py").write_bytes(b"example")
    (source / "schemas/check.json").write_bytes(b"{}")
    (source / "LICENSE").write_bytes(b"license")
    archive = tmp_path / "a-local.zip"
    other = tmp_path / "b-local.zip"
    for path in (archive, other):
        pack(source, path, {".": "."})
        verify_archive(path, source, "unused")
    assert archive.read_bytes() == other.read_bytes()
    with zipfile.ZipFile(archive, "a") as z:
        z.writestr("core/extra.py", "diff")
    with pytest.raises(ValueError, match="differs"):
        verify_archive(archive, source, "unused")
    for i, name in enumerate(("../bad", ".orch/state.json", "/absolute", "C:/path", "ab\\cd", "license")):
        path = tmp_path / f"{i}-local.zip"
        path.write_bytes(other.read_bytes())
        with zipfile.ZipFile(path, "a") as z:
            # Windows zipfile normalizes backslashes while writing. Inject
            # the raw name into both directory records after the ZIP is closed.
            z.writestr("X" * len(name), "bad")
        path.write_bytes(path.read_bytes().replace(b"X" * len(name), name.encode("ascii")))
        with pytest.raises(ValueError):
            verify_archive(path, source, "unused")
