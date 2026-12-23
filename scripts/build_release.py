"""Prepare local distribution archives from the committed tree. No publish step."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, env=dict(os.environ, TZ="UTC"))


def bundle(source, stage, kind, destination):
    dest = stage / kind
    subprocess.run([sys.executable, "-B", "scripts/install.py", "install", "--host", "antigravity",
                    "--bundle", kind, "--dest", dest], cwd=source, check=True, stdout=subprocess.DEVNULL)
    if (dest / "skills").exists() != (kind == "full"):
        raise ValueError("Unexpected Antigravity bundle contents.")
    with zipfile.ZipFile(destination, "x") as archive:
        for path in sorted(dest.rglob("*")):
            if path.is_symlink():
                raise ValueError("Unexpected link in installation.")
            if path.is_file():
                item = zipfile.ZipInfo(path.relative_to(dest).as_posix())
                item.create_system = 3
                item.external_attr = 0o100644 << 16
                archive.writestr(item, path.read_bytes(), compress_type=zipfile.ZIP_DEFLATED)


def check_handoff_core(source, evidence, bundles):
    """Match the committed source and both installed cores to the two trial records."""
    if evidence.is_absolute() or ".." in evidence.parts:
        raise ValueError("Use a committed evidence directory inside the source tree.")
    hashes = {path.name: hashlib.sha256(path.read_bytes()).hexdigest()
              for path in (source / "core").glob("*.py")}
    if not hashes or len(bundles) != 2:
        raise ValueError("Expected a source core and two Antigravity bundles.")
    for project in ("click", "packaging"):
        record = json.loads((source / evidence / (project + ".json")).read_bytes())
        contract = (source / "tests" / f"trial_{project}_contract.py").read_bytes()
        if (record["phase"] != "COMPLETED" or not record["source"].startswith(project + "-")
                or record["core_sha256"] != hashes
                or record["contract_sha256"] != hashlib.sha256(contract).hexdigest()):
            raise ValueError(f"Source or acceptance contract does not match the {project} handoff.")
    for bundle_path in bundles:
        with zipfile.ZipFile(bundle_path) as archive:
            installed = {name.removeprefix("core/"): hashlib.sha256(archive.read(name)).hexdigest()
                         for name in archive.namelist() if name.startswith("core/") and name.endswith(".py")}
        if installed != hashes:
            raise ValueError(f"Packaged core does not match the handoffs in {bundle_path.name}.")
    print(f"Verified {len(hashes)} core modules in the source and both bundles against both handoffs.")


def build(output, evidence=None):
    if os.name == "nt":
        raise ValueError("Build on macOS or Linux so the Antigravity hooks use python3.")
    if git("status", "--porcelain", "--untracked-files=no"):
        raise ValueError("Commit tracked changes before packaging.")
    commit = git("rev-parse", "HEAD").decode().strip()
    version = json.loads(git("show", commit + ":plugin.json"))["version"]
    prefix = "orchledger-" + version
    name = "OrchLedger-" + version
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists() or output.is_symlink():
        raise FileExistsError(output)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        stage = Path(tmp).resolve()
        products = stage / "products"
        products.mkdir()
        src = products / (name + "-source.zip")
        git("archive", "--format=zip", "--prefix=" + prefix + "/", "-o", str(src), commit)
        with zipfile.ZipFile(src) as archive:
            archive.extractall(stage)
        source = stage / prefix
        for script, args in (("gen_manifests.py", ["--check"]), ("validate_all.py", [])):
            subprocess.run([sys.executable, "-B", "scripts/" + script, *args], cwd=source, check=True)
        for kind in ("ledger", "full"):
            bundle(source, stage, kind, products / (name + "-antigravity-" + kind + ".zip"))
        if evidence is not None:
            check_handoff_core(source, evidence, sorted(products.glob("*-antigravity-*.zip")))
        checks = []
        for path in sorted(products.glob("*.zip")):
            with zipfile.ZipFile(path) as archive:
                if archive.testzip() is not None:
                    raise ValueError("Corrupt distribution archive.")
            checks.append(hashlib.sha256(path.read_bytes()).hexdigest() + "  " + path.name)
        (products / "SHA256SUMS").write_text("\n".join(checks) + "\n", encoding="ascii")
        products.rename(output)
    print(commit, output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="New directory for the three ZIP files and SHA256SUMS")
    parser.add_argument("--check-handoff-core", type=Path, metavar="DIR",
                        help="Match source and bundles to committed Click and Packaging evidence")
    args = parser.parse_args()
    build(args.output, args.check_handoff_core)
