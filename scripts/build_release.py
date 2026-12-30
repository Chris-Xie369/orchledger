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


def pack(root, destination, entries, *, intro=None):
    """Package a small allowlist. Paths and timestamps must not depend on the build host."""
    files = {}
    for original, target in entries.items():
        src = root / original
        if not src.exists() or src.is_symlink():
            raise ValueError(f"Missing or linked archive input: {original}")
        for path in sorted(src.rglob("*")) if src.is_dir() else [src]:
            if path.is_symlink():
                raise ValueError(f"Unexpected link: {path}")
            if path.is_file():
                name = (Path(target) / path.relative_to(src)).as_posix()
                if name in files:
                    raise ValueError(f"Duplicate entry: {name}")
                files[name] = path.read_bytes()
    if intro:
        files["INSTALL.md"] = intro.encode("utf-8")
    with zipfile.ZipFile(destination, "x") as archive:
        for name, data in sorted(files.items()):
            item = zipfile.ZipInfo(name)
            item.create_system = 3
            item.external_attr = 0o100644 << 16
            archive.writestr(item, data, compress_type=zipfile.ZIP_DEFLATED)


def bundle(source, stage, kind, destination):
    dest = stage / kind
    subprocess.run([sys.executable, "-B", "scripts/install.py", "install", "--host", "antigravity",
                    "--bundle", kind, "--dest", dest], cwd=source, check=True, stdout=subprocess.DEVNULL)
    if (dest / "skills").exists() != (kind == "full"):
        raise ValueError("Unexpected Antigravity bundle contents.")
    pack(dest, destination, {".": "."})


def client_archives(source, products, name):
    common = {key: key for key in ("core", "schemas", "LICENSE")}
    plugin = {key: key for key in ("skills", "rules", "plugin.json", "mcp.json", ".agents/plugins",
              ".claude-plugin", "adapters/codex/hooks.json", "adapters/claude-code/agents",
              "adapters/claude-code/hooks")}
    pack(source, products / (name + "-plugin.zip"), {**common, **plugin}, intro=(
        "# OrchLedger\n\nExtract to a permanent folder, including dot directories. "
        "Use Python 3.9+ as python3. From that folder, choose one local host.\n\n"
        "    claude plugin marketplace add ./\n"
        "    claude plugin install orchledger@orchledger-marketplace\n\n"
        "    codex plugin marketplace add ./\n"
        "    codex plugin add orchledger@orchledger-marketplace\n\n"
        "Review the installed commands in /hooks before trusting them. Check /mcp in a new session.\n"))
    pack(source, products / (name + "-claude-desktop.mcpb"),
         {**common, "adapters/claude-desktop/manifest.json": "manifest.json"})
    pack(source, products / (name + "-skills.zip"), {"skills": ".", "LICENSE": "LICENSE"}, intro=(
        "# OrchLedger skills\n\nCopy the five directories together to a supported skills directory. "
        "Install the controller separately from the matching source archive and set ORCHCTL to the "
        "absolute path to core/orchctl.py. Skills alone do not install hooks or MCP.\n"))


def verify_archive(path, source, prefix):
    """Reject stray state and compare each shipped runtime with the committed tree."""
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        if archive.testzip() or not names or len(set(n.casefold() for n in names)) != len(names):
            raise ValueError(f"Corrupt or ambiguous archive: {path.name}")
        for info in archive.infolist():
            key = info.orig_filename.rstrip("/")
            parts = key.split("/")
            if (info.orig_filename != info.filename or set(parts) & {"", ".", "..", ".git", ".venv", ".orch", "__pycache__", ".DS_Store",
                              ".orchledger-backups", ".orchledger.json", ".orch-suite.json"}
                    or ":" in key or "\\" in key or key.endswith((".pyc", ".pyo"))
                    or (info.external_attr >> 16) & 0o170000 == 0o120000):
                raise ValueError(f"Unexpected archive member: {info.filename}")
        base = prefix + "/" if path.name.endswith("-source.zip") else ""
        if archive.read(base + "LICENSE") != (source / "LICENSE").read_bytes():
            raise ValueError(f"Missing or changed license: {path.name}")
        if not path.name.endswith("-skills.zip"):
            expected = {p.relative_to(source).as_posix(): p.read_bytes() for d in ("core", "schemas")
                        for p in (source / d).rglob("*") if p.is_file()}
            actual = {n[len(base):]: archive.read(n) for n in names
                      if n.startswith((base + "core/", base + "schemas/")) and not n.endswith("/")}
            if not expected or actual != expected:
                raise ValueError(f"Runtime differs from source: {path.name}")
        skill_root = "" if path.name.endswith("-skills.zip") else base + "skills/"
        expected_skills = {skill_root + p.parent.name + "/SKILL.md"
                           for p in (source / "skills").glob("*/SKILL.md")}
        if path.name.endswith((".mcpb", "-antigravity-ledger.zip")):
            expected_skills = set()
        if {n for n in names if n.endswith("/SKILL.md")} != expected_skills:
            raise ValueError(f"Wrong skills in {path.name}")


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
        if "driver_sha256" in record:
            driver = (source / "tests/smoke_projects.py").read_bytes()
            if record["driver_sha256"] != hashlib.sha256(driver).hexdigest():
                raise ValueError(f"Trial driver does not match the {project} handoff.")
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
            subprocess.run([sys.executable, "-B", "scripts/" + script, *args], cwd=source, check=True,
                           env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
        for kind in ("ledger", "full"):
            bundle(source, stage, kind, products / (name + "-antigravity-" + kind + ".zip"))
        client_archives(source, products, name)
        if evidence is not None:
            check_handoff_core(source, evidence, sorted(products.glob("*-antigravity-*.zip")))
        checks = []
        for path in sorted(products.iterdir()):
            verify_archive(path, source, prefix)
            checks.append(hashlib.sha256(path.read_bytes()).hexdigest() + "  " + path.name)
        (products / "SHA256SUMS").write_text("\n".join(checks) + "\n", encoding="ascii")
        products.rename(output)
    print(commit, output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="New directory for five ZIP files, one MCPB and SHA256SUMS")
    parser.add_argument("--check-handoff-core", type=Path, metavar="DIR",
                        help="Match source and bundles to committed Click and Packaging evidence")
    args = parser.parse_args()
    build(args.output, args.check_handoff_core)
