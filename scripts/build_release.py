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


def build(output):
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
    build(parser.parse_args().output)
