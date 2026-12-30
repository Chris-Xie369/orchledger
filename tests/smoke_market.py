"""Exercise the default plugin with two real managers and disposable profiles.

For a Git source pass --ref TAG_OR_BRANCH. Otherwise stage the repository
marketplace locally. No account, API calls or model requests are required.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from core import __version__
from core.codex_rpc import connect
from scripts.gen_manifests import PLUGIN, REPO, SKILLS

MARKET = "orchledger-marketplace"
LABEL = "orchledger@" + MARKET
EXPECTED = sorted("orchledger:" + s for s in SKILLS)


def files(root):
    return {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def stage(market):
    for item in (".agents/plugins/marketplace.json", ".claude-plugin/marketplace.json"):
        (market / item).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / item, market / item)
    shutil.copytree(ROOT / PLUGIN, market / PLUGIN)


def check_codex(project, env, enabled):
    # New app-server each time to check the persisted setting after a restart.
    with patch.dict(os.environ, env, clear=True), connect(project, 40) as client:
        skills = client.call("skills/list", cwds=[str(project)])["data"][0]["skills"]
        names = sorted(s["name"] for s in skills if s["enabled"] and s["name"].startswith("orchledger:"))
        assert names == (EXPECTED if enabled else []), names
        hooks = client.call("hooks/list", cwds=[str(project)])["data"][0]
        assert not hooks["errors"] and not any(h.get("pluginId") == LABEL for h in hooks["hooks"])
        assert all(s["name"] != "orchledger" for s in client.call("mcpServerStatus/list")["data"])


def source_args(home, market, claude, ref, old):
    if ref:
        args = [REPO + ".git#" + ref] if claude else [REPO + ".git", "--ref", ref]
    else:
        if old:
            archive = home / "old.zip"
            subprocess.run(["git", "archive", "--format=zip", "-o", archive, old], check=True, cwd=ROOT)
            with zipfile.ZipFile(archive) as package:
                package.extractall(market)
        else:
            stage(market)
        args = [market]
    return args


def check_toggle(claude, run, listing, installed, dest, project, env):
    if claude:
        details = run("details", LABEL)
        for skill in SKILLS:
            assert skill in details, details
        run("disable", LABEL)
        assert not listing()[0]["enabled"]
        run("enable", LABEL)
        assert installed(__version__) == dest
    else:
        check_codex(project, env, True)
        for enabled in (False, True):
            with patch.dict(os.environ, env, clear=True), connect(project, 40) as client:
                client.call("config/value/write", keyPath=f'plugins."{LABEL}".enabled',
                            value=enabled, mergeStrategy="replace")
            check_codex(project, env, enabled)


def exercise(app, home, ref=None, old=None, bare=False):
    project = home / "project"
    project.mkdir()
    root = home / ".codex"
    root.mkdir()
    settings = root / "config.toml"
    settings.write_text("[features]\nhooks = true\nremote_plugin = false\n", encoding="utf-8")
    env = dict(PATH=os.environ["PATH"], HOME=str(home), USERPROFILE=str(home), CODEX_HOME=str(root),
               CLAUDE_CONFIG_DIR=str(home / ".claude"), XDG_CONFIG_HOME=str(home / ".config"),
               GIT_CONFIG_NOSYSTEM="1", GIT_ALLOW_PROTOCOL="https" if ref else "file",
               GIT_TERMINAL_PROMPT="0", CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1",
               LANG="en_US.UTF-8", TERM="dumb", PYTHONDONTWRITEBYTECODE="1")
    if not ref:
        env.update(HTTP_PROXY="http://127.0.0.1:1", HTTPS_PROXY="http://127.0.0.1:1")
    claude = app == "claude"
    install, remove = ("install", "uninstall") if claude else ("add", "remove")
    market = home / "local market"

    def run(*args):
        proc = subprocess.run([app, "plugin", *args], env=env, cwd=project, timeout=150,
                              text=True, stdin=subprocess.DEVNULL, capture_output=True)
        if proc.returncode:
            raise RuntimeError(app, args, proc.stderr[-450:], proc.stdout[-450:])
        return proc.stdout

    def listing():
        data = json.loads(run("list", "--json"))
        return [p for p in (data if claude else data["installed"]) if p.get("id", p.get("pluginId")) == LABEL]

    def installed(version):
        obj, = listing()
        assert obj["version"] == version and obj["enabled"], obj
        path = Path(obj.get("installPath") or obj.get("installedPath") or
                    root / "plugins/cache" / MARKET / "orchledger" / version).resolve()
        assert home in path.parents
        return path

    args = source_args(home, market, claude, ref, old)
    run("marketplace", "add", *args)
    run(install, LABEL, "--json")
    if old:
        previous = json.loads((market / "plugin.json").read_bytes())["version"]
        assert (installed(previous) / "mcp.json").is_file()
        # Simulate a marketplace checkout advancing. Old controller files
        # stay at the old root and must not leak into the new installation.
        stage(market)
    if old or ref:
        if claude or ref:
            run("marketplace", "update" if claude else "upgrade", MARKET)
        if claude:
            run("update", LABEL)
        else:
            run(install, LABEL, "--json")
        if old:
            print(app, "upgraded", previous, "to", __version__)
    dest = installed(__version__)
    assert files(dest) == files(ROOT / PLUGIN), set(files(dest)) ^ set(files(ROOT / PLUGIN))
    print(app, "exact static files", __version__, flush=True)
    if bare:
        # Use only standalone host binaries for this leg, after any Git fetch.
        tools = home / "only-client"
        tools.mkdir()
        (tools / app).symlink_to(Path(shutil.which(app)).resolve())
        env["PATH"] = str(tools)
        assert not any(shutil.which(s, path=str(tools)) for s in ("git", "node", "python", "python3"))
    check_toggle(claude, run, listing, installed, dest, project, env)
    print(app, "five skills, disabled and re-enabled across processes", flush=True)
    env["PATH"] = os.environ["PATH"]
    run(remove, LABEL)
    run("marketplace", "remove", MARKET)
    assert not listing()
    if not claude:
        check_codex(project, env, False)
    print("PASS:", app, "removed", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", choices=("codex", "claude"))
    parser.add_argument("--bare", action="store_true", help="Native host binaries only, without Node, Git or Python")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--ref")
    source.add_argument("--upgrade-from", dest="old", help="Trusted earlier Git tag or commit")
    args = parser.parse_args()
    if not __debug__:
        parser.error("Assertions required")
    for app in ([args.app] if args.app else ["codex", "claude"]):
        with tempfile.TemporaryDirectory(prefix="orchledger-market-") as tmp:
            exercise(app, Path(tmp).resolve(), args.ref, args.old, args.bare)
