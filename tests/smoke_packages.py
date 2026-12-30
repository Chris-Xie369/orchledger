"""Exercise the actual release files. Use only with reviewed, locally built packages."""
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
sys.path.insert(0, str(ROOT))
from scripts.build_release import verify_archive
from scripts.distribution import assets
from scripts.gen_manifests import SKILLS


def probe(products, scratch, agy):
    version = json.loads((ROOT / "plugin.json").read_bytes())["version"]
    prefix = f"OrchLedger-{version}-"
    expected_files = assets(version)
    assert {p.name for p in products.iterdir()} == expected_files
    expected = [hashlib.sha256((products / name).read_bytes()).hexdigest() + "  " + name
                for name in sorted(expected_files - {"SHA256SUMS"})]
    assert (products / "SHA256SUMS").read_text(encoding="ascii").splitlines() == expected
    home = scratch / "home"
    (home / ".codex").mkdir(parents=True)
    (home / ".codex/config.toml").write_text("[features]\nremote_plugin = false\n", encoding="utf-8")
    env = dict(HTTP_PROXY="http://127.0.0.1:1", HTTPS_PROXY="http://127.0.0.1:1",
               HOME=str(home), USERPROFILE=str(home), CODEX_HOME=str(home / ".codex"),
               XDG_CONFIG_HOME=str(home / ".config"), CLAUDE_CONFIG_DIR=str(home / ".claude"),
               GEMINI_CLI_HOME=str(home), PATH=os.environ["PATH"], GIT_ALLOW_PROTOCOL="file",
               CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1", PYTHONDONTWRITEBYTECODE="1", TERM="dumb")

    def run(*args, cwd=scratch, stdin=""):
        result = subprocess.run(args, cwd=cwd, env=env, input=stdin, text=True, capture_output=True, timeout=60)
        if result.returncode:
            raise RuntimeError(f"{args} failed: {result.stdout[-800:]} {result.stderr[-800:]}")
        return result.stdout

    plugin = scratch / "local integration"
    with zipfile.ZipFile(products / (prefix + "source.zip")) as archive:
        archive.extractall(scratch)
    source = scratch / ("orchledger-" + version)
    for file in products.glob("*.zip"):
        verify_archive(file, source, source.name)
    with zipfile.ZipFile(products / (prefix + "local.zip")) as archive:
        archive.extractall(plugin)
    run("claude", "plugin", "validate", "plugins/orchledger", "--profile", "directory", "--strict", cwd=source)
    print("PASS: exact archive inventory, hashes, static byte comparisons and Claude directory checks.")
    for target in (".", ".claude-plugin/marketplace.json"):
        run("claude", "plugin", "validate", target, cwd=plugin)
    plugin_id = "orchledger@orchledger-marketplace"
    for client, install, remove in (("claude", "install", "uninstall"), ("codex", "add", "remove")):
        run(client, "plugin", "marketplace", "add", "./", cwd=plugin)
        run(client, "plugin", install, plugin_id)
        assert plugin_id in run(client, "plugin", "list", "--json")
        run(client, "plugin", remove, plugin_id)
        run(client, "plugin", "marketplace", "remove", "orchledger-marketplace")
        assert plugin_id not in run(client, "plugin", "list", "--json")
        print(f"PASS: {client} installed and removed the extracted local plugin.")
    if agy:
        assert "orchledger" not in run("agy", "plugin", "list", "--json")
        for kind in ("skills", "ledger", "full"):
            variant = "" if kind == "skills" else "-" + kind
            path = products / (prefix + "antigravity" + variant + ".zip")
            run("agy", "plugin", "validate", "--strict", path)
            folder = scratch / kind / "orchledger"
            with zipfile.ZipFile(path) as archive:
                archive.extractall(folder)
            run("agy", "plugin", "install", folder)
            assert "orchledger" in run("agy", "plugin", "list", "--json")
            installed = home / ".gemini/config/plugins/orchledger"
            assert (installed / "hooks.json").is_file() == (kind != "skills")
            names = sorted(p.parent.name for p in installed.glob("skills/*/SKILL.md"))
            assert names == ([] if kind == "ledger" else list(SKILLS)), names
            if kind != "skills":
                assert json.loads(run(sys.executable, installed / "core/orchctl.py", "version"))["version"] == version
            else:
                assert not (installed / "core").exists()
            run("agy", "plugin", "uninstall", "orchledger")
            assert "orchledger" not in run("agy", "plugin", "list", "--json")
            print(f"PASS: agy strict validation, {kind} install, readback and uninstall.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("products", type=Path)
    parser.add_argument("--agy", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="orchledger-packages-") as tmp:
        probe(args.products.resolve(), Path(tmp).resolve(), args.agy)
