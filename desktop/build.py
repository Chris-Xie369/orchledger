"""Build the native engine, desktop setup and Claude binary extension from one checkout."""
from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import os
import platform
import plistlib
from pathlib import Path
import shutil
import subprocess
import sys
import sysconfig
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from core import __version__  # noqa: E402
from core.manifests import dump_json, hooks_for  # noqa: E402

WINDOWS = sys.platform == "win32"
MAC = sys.platform == "darwin"
BIN = "orchctl.exe" if WINDOWS else "orchctl"
SYSTEM = {"darwin": "macOS", "win32": "Windows", "linux": "Linux"}[sys.platform]
ARCH = {"amd64": "x64", "x86_64": "x64", "aarch64": "arm64"}.get(platform.machine().lower(), platform.machine().lower())
STEM = f"OrchLedger-{__version__}-{SYSTEM}-{ARCH}"


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))


def copy(src, dst):
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)


def legal(dst):
    copy(ROOT / "LICENSE", dst / "LICENSE")
    python = next(p for p in (Path(sysconfig.get_path("stdlib")) / "LICENSE.txt",
                              Path(sys.base_prefix) / "LICENSE.txt",
                              Path(sys.base_prefix) / "LICENSE") if p.is_file())
    copy(python, dst / "licenses/Python.txt")
    for name, filename in [("pyinstaller", "COPYING.txt"), ("pyyaml", "LICENSE")]:
        pkg = importlib.metadata.distribution(name)
        file = next(p for p in pkg.files if p.name == filename and ".dist-info" in str(p))
        copy(pkg.locate_file(file), dst / f"licenses/{name}.txt")
    copy(ROOT / "desktop/NOTICE.md", dst / "licenses/NOTICE.md")


def payload(dst, engine):
    legal(dst)
    shutil.copytree(engine.parent, dst, dirs_exist_ok=True)
    for file in ("plugin.json", ".agents/plugins/marketplace.json", ".claude-plugin/marketplace.json",
                 "adapters/antigravity/plugin.json", "assets/logo.svg", "adapters/opencode-v2/index.js"):
        copy(ROOT / file, dst / file)
    for folder in ("skills", "rules", "adapters/claude-code/agents", "schemas"):
        for path in (ROOT / folder).rglob("*"):
            if path.suffix not in (".md", ".json"):
                continue
            text = path.read_text(encoding="utf-8")
            text = text.replace('python3 "$ORCHCTL"', '"$ORCHCTL"').replace("core/orchctl.py", BIN)
            text = text.replace("orchctl.py", BIN)
            write(dst / path.relative_to(ROOT), text)
    v1 = (ROOT / "adapters/opencode/plugins/orch-guard.js").read_text(encoding="utf-8")
    v1 = v1[:v1.index("import { existsSync")] + (
        'import { fileURLToPath } from "node:url";\nconst guard = "guard";\n'
        f'const binary = fileURLToPath(new URL("../{BIN}", import.meta.url));\n\n'
    ) + v1[v1.index("function evaluate"):]
    v1 = v1[:v1.index("  const python =")] + "  const python = binary;\n" + v1[v1.index("  const payload"):]
    write(dst / "adapters/orch-guard.js", v1)
    for host, root, hooks in (
        ("codex", "${PLUGIN_ROOT}", "adapters/codex/hooks.json"),
        ("claude-code", "${CLAUDE_PLUGIN_ROOT}", "adapters/claude-code/hooks/hooks.json"),
    ):
        command = root + "/" + BIN
        # Windows Codex runs hooks in PowerShell. A quoted path alone is a
        # string expression, so invoke it with the call operator.
        invoke = '& ' if WINDOWS and host == "codex" else ''
        write(dst / hooks, dump_json(hooks_for(host, "guard", invoke + '"' + command + '"')))
        path = "mcp.json" if host == "codex" else ".claude-plugin/plugin.json"
        manifest = json.loads((ROOT / path).read_bytes())
        manifest["mcpServers"]["orchledger"].update(command=command, args=["mcp"])
        if host == "codex":
            # Codex requires a program name here. Put the expanded path in a
            # separate argument or environment value, never in shell code.
            server = manifest["mcpServers"]["orchledger"]
            if WINDOWS:
                server.update(command="powershell.exe", args=[
                    "-NoProfile", "-NonInteractive", "-Command",
                    "& $env:ORCHLEDGER_BIN mcp; exit $LASTEXITCODE"], env={"ORCHLEDGER_BIN": command})
            else:
                server.update(command="env", args=[command, "mcp"])
        write(dst / path, dump_json(manifest))


def archive(folder, target):
    with zipfile.ZipFile(target, "x", compression=zipfile.ZIP_DEFLATED) as z:
        for file in sorted(folder.rglob("*")):
            if file.is_symlink() and folder.resolve() not in file.resolve().parents:
                raise ValueError(file)
            if file.is_file():
                z.write(file, file.relative_to(folder).as_posix())


def extension(folder, engine, target):
    legal(folder)
    shutil.copytree(engine.parent, folder, dirs_exist_ok=True)
    obj = json.loads((ROOT / "adapters/claude-desktop/manifest.json").read_bytes())
    obj["server"] = {"type": "binary", "entry_point": BIN,
                     "mcp_config": {"command": "${__dirname}/" + BIN, "args": ["mcp"]}}
    obj["compatibility"] = {"platforms": [sys.platform]}
    write(folder / "manifest.json", dump_json(obj))
    archive(folder, target)


def freeze(work, name, script, *args):
    cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--noupx", "--name", name,
           "--distpath", str(work / "dist"), "--workpath", str(work / "work"), "--specpath", str(work),
           "--paths", str(ROOT), "--python-option", "X utf8", *args, str(ROOT / "desktop" / script)]
    subprocess.run(cmd, cwd=ROOT, check=True, env=dict(os.environ, PYINSTALLER_CONFIG_DIR=str(work / "cache")))


def mac_app(work, out):
    freeze(work, "setup-worker", "helper.py", "--onedir", "--add-data", f"{work}/payload.zip:.")
    app = work / "dist/OrchLedger.app"
    resources = app / "Contents/Resources"
    binary = app / "Contents/MacOS/OrchLedger"
    binary.parent.mkdir(parents=True)
    shutil.copytree(work / "dist/setup-worker", resources / "Worker")
    meta = dict(CFBundleIdentifier="org.orchledger.setup", CFBundleName="OrchLedger",
                CFBundleExecutable="OrchLedger", CFBundlePackageType="APPL",
                CFBundleShortVersionString=__version__, CFBundleVersion=__version__,
                LSMinimumSystemVersion="13.0", CFBundleIconFile="AppIcon", NSHighResolutionCapable=True)
    (app / "Contents/Info.plist").write_bytes(plistlib.dumps(meta))
    swift = ["swiftc", "-module-cache-path", str(work / "swift-cache")]
    subprocess.run(swift + ["-parse-as-library", "-O", "-target", platform.machine() + "-apple-macosx13.0",
                            str(ROOT / "desktop/MacSetup.swift"), "-o", binary], check=True)
    icons = work / "AppIcon.iconset"
    icons.mkdir()
    subprocess.run(swift + [str(ROOT / "desktop/icon.swift"), "-o", work / "icon"], check=True)
    subprocess.run([work / "icon", ROOT / "assets/logo.svg", icons], check=True)
    subprocess.run(["iconutil", "-c", "icns", icons, "-o", resources / "AppIcon.icns"], check=True)
    subprocess.run(["codesign", "-s", "-", "--force", str(app)], check=True)
    subprocess.run(["codesign", "--verify", "--deep", "--strict", str(app)], check=True)
    subprocess.run(["ditto", "-c", "-k", "--keepParent", "--norsrc", str(app),
                    str(out / (STEM + ".zip"))], check=True)


def build(work):
    out = work / "products"
    out.mkdir(parents=True)
    freeze(work, "orchctl", "engine.py", "--onedir", "--add-data", f"{ROOT}/core/*.py:core",
           "--add-data", f"{ROOT}/schemas:schemas")
    engine = work / "dist" / "orchctl" / BIN
    version = json.loads(subprocess.check_output([engine, "version"]))
    if version["version"] != __version__:
        raise ValueError("The controller version is stale")
    source = work / "payload"
    payload(source, engine)
    if MAC or WINDOWS:
        extension(work / "extension", engine, out / (STEM + ".mcpb"))
    archive(source, work / "payload.zip")
    if MAC:
        mac_app(work, out)
    else:
        freeze(work, "OrchLedger", "gui.py", "--windowed", "--onefile", "--add-data", f"{work}/payload.zip:.")
    if WINDOWS:
        copy(work / "dist/OrchLedger.exe", out / (STEM + ".exe"))
    elif not MAC:
        folder = work / "linux"
        folder.mkdir()
        shutil.copy2(work / "dist/OrchLedger", folder / "OrchLedger")
        archive(folder, out / (STEM + ".zip"))
    for p in sorted(out.iterdir()):
        print(hashlib.sha256(p.read_bytes()).hexdigest(), p.name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path, help="New build directory")
    build(parser.parse_args().work.resolve())
