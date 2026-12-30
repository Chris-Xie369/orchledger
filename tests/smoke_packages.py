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


def probe(products, scratch, agy):
    version = json.loads((ROOT / "plugin.json").read_bytes())["version"]
    prefix = f"OrchLedger-{version}-"
    assets = {prefix + part for part in ("antigravity-full.zip", "antigravity-ledger.zip", "source.zip",
                                         "skills.zip", "plugin.zip", "claude-desktop.mcpb")}
    assert {p.name for p in products.iterdir()} == assets | {"SHA256SUMS"}
    expected = [hashlib.sha256((products / name).read_bytes()).hexdigest() + "  " + name for name in sorted(assets)]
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

    plugin, desktop = scratch / "plugin root", scratch / "desktop extension"
    with zipfile.ZipFile(products / (prefix + "plugin.zip")) as archive:
        archive.extractall(plugin)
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
    bundle = products / (prefix + "claude-desktop.mcpb")
    run("mcpb", "info", bundle)
    run("mcpb", "unpack", bundle, desktop)
    run("mcpb", "validate", desktop / "manifest.json")
    manifest = json.loads((desktop / "manifest.json").read_bytes())
    cfg = manifest["server"]["mcp_config"]
    assert cfg["platform_overrides"]["win32"]["command"] == "python"
    cmd = [cfg["command"]] + [arg.replace("${__dirname}", str(desktop)) for arg in cfg["args"]]
    meta = {"io.modelcontextprotocol/protocolVersion": "2026-07-28",
            "io.modelcontextprotocol/clientCapabilities": {}}
    rows = [("server/discover", {"_meta": meta}), ("tools/list", {"_meta": meta}),
            ("tools/call", {"_meta": meta, "name": "orch_version"}),
            ("initialize", {"protocolVersion": "2025-11-25", "capabilities": {},
                            "clientInfo": {"name": "smoke", "version": "1"}}),
            ("tools/call", {"name": "orch_version"})]
    payload = "".join(json.dumps(dict(jsonrpc="2.0", id=i, method=method, params=params)) + "\n"
                      for i, (method, params) in enumerate(rows))
    replies = [json.loads(s) for s in run(*cmd, stdin=payload).splitlines()]
    assert [r["id"] for r in replies] == list(range(len(rows)))
    results = [r["result"] for r in replies]
    assert "2026-07-28" in results[0]["supportedVersions"] and results[3]["protocolVersion"] == "2025-11-25"
    assert len(results[1]["tools"]) == len(manifest["tools"]) == 8
    for index in (2, 4):
        info = json.loads(results[index]["content"][0]["text"])
        assert info["name"] == "orchledger" and info["version"] == manifest["version"] == version
    print("PASS: mcpb info, unpack, validate, Python launch, discovery, eight tools and legacy handshake.")
    if agy:
        assert "orchledger" not in run("agy", "plugin", "list", "--json")
        for kind in ("ledger", "full"):
            path = products / (prefix + "antigravity-" + kind + ".zip")
            run("agy", "plugin", "validate", "--strict", path)
            folder = scratch / kind / "orchledger"
            with zipfile.ZipFile(path) as archive:
                archive.extractall(folder)
            run("agy", "plugin", "install", folder)
            assert "orchledger" in run("agy", "plugin", "list", "--json")
            installed = home / ".gemini/config/plugins/orchledger"
            assert (installed / "hooks.json").is_file() and (installed / "skills").exists() == (kind == "full")
            assert json.loads(run(sys.executable, installed / "core/orchctl.py", "version"))["version"] == version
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
