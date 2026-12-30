"""User-scope installation with immutable sources and explicit ownership checks."""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

from core import __version__
from core.manifests import hooks_for, dump_json
from desktop.profiles import BIN, Problem, command, configure, conflict, profile, without_chat

MARKET = "orchledger-marketplace"
ID = "orchledger@" + MARKET
HOSTS = ("codex", "claude", "antigravity", "opencode2", "opencode1", "hermes") + (("claude-chat",) if sys.platform in ("win32", "darwin") else ())
CLIENTS = HOSTS[:2]


def client(host, home):
    paths = []
    if sys.platform == "darwin":
        if host == "codex":
            paths.append(Path("/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex"))
        else:
            top = home / "Library/Application Support/Claude/claude-code"
            paths.extend(sorted(top.glob("*/*/claude.app/Contents/MacOS/claude"),
                                key=lambda f: f.stat().st_mtime, reverse=True))
    if os.name == "nt":
        paths.extend([home / ".local/bin" / (host + ".exe"),
                      home / "AppData/Local/Programs/ChatGPT/resources/codex-cli/bin/codex.exe"
                      if host == "codex" else home / "AppData/Local/Programs/Claude/resources/claude.exe"])
    paths.append(home / ".local/bin" / host)
    found = shutil.which(host + (".exe" if os.name == "nt" else ""))
    if found and Path(found).is_absolute():
        paths.append(Path(found))
    for path in paths:
        if path.is_file() and os.access(path, os.X_OK):
            return path
    raise Problem("找不到本机配套程序。请先打开最新版客户端，进入本地编程模式后再试。",
                  "Local engine not found. Open the current desktop client in local coding mode first.")


def checked(home, path):
    if not path.is_absolute() or home not in path.parents or ".." in path.parts:
        raise conflict()
    for item in (path, *path.parents):
        if item == home:
            break
        if item.is_symlink() or getattr(item, "is_junction", lambda: False)():
            raise conflict()
    if path.resolve() != path:
        raise conflict()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def digest(folder):
    entries = {}
    for file in sorted(folder.rglob("*")):
        checked(folder, file)
        if file.is_file():
            entries[file.relative_to(folder).as_posix()] = sha(file.read_bytes())
        elif not file.is_dir():
            raise conflict()
    return sha(json.dumps(entries, sort_keys=True).encode())


def atomic(path, expected, data):
    """Compare immediately before replacing. Private by default, even for backup data."""
    if path.is_symlink() or (path.read_bytes() if path.exists() else None) != expected:
        raise conflict()
    if data is None:
        if path.exists():
            path.unlink()
        return
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as fp:
        temp = Path(fp.name)
        fp.write(data)
    try:
        if path.is_symlink() or (path.read_bytes() if path.exists() else None) != expected:
            raise conflict()
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def unpack(archive, target):
    names = set()
    with zipfile.ZipFile(archive) as package:
        for item in package.infolist():
            name = item.filename
            if (name.casefold() in names or item.orig_filename != name or ":" in name or "\\" in name
                    or set(name.split("/")) & {"", ".", ".."} or (item.external_attr >> 16) & 0o170000 == 0o120000):
                raise conflict()
            names.add(name.casefold())
            out = Path(package.extract(item, target))
            if out.name == BIN or (item.external_attr >> 16) & 0o111:
                out.chmod(0o755)


class Manager:
    def __init__(self, home, host, archive, exe=None, sandbox=False):
        if host not in HOSTS:
            raise ValueError(host)
        self.home, self.host, self.archive = Path(home).resolve(), host, Path(archive)
        self.root = self.home / ".orchledger/desktop"
        self.dest = (self.home / ".gemini/config/plugins/orchledger" if host == "antigravity"
                     else self.root / host)
        self.record = self.root / (host + ".json")
        self.backup = self.root / (host + ".original")
        self.config = profile(self.home, host)
        self.exe = exe
        self.sandbox = sandbox
        for path in [self.dest, self.record, self.backup] + ([self.config] if self.config else []):
            checked(self.home, path)
        if host in CLIENTS:
            checked(self.home, self.home / (".codex" if host == "codex" else ".claude") / "plugins/cache")
        self.env = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1")
        if "LD_LIBRARY_PATH_ORIG" in self.env:
            self.env["LD_LIBRARY_PATH"] = self.env["LD_LIBRARY_PATH_ORIG"]
        elif getattr(sys, "frozen", False):
            self.env.pop("LD_LIBRARY_PATH", None)
        if sandbox:
            self.env = {k: self.env[k] for k in ("PATH", "SystemRoot", "WINDIR", "PATHEXT", "COMSPEC",
                        "TMP", "TEMP", "LANG", "PYINSTALLER_RESET_ENVIRONMENT") if k in self.env}
            self.env.update(HOME=str(self.home), USERPROFILE=str(self.home), CODEX_HOME=str(self.home / ".codex"),
                            CLAUDE_CONFIG_DIR=str(self.home / ".claude"), GIT_ALLOW_PROTOCOL="file",
                            GIT_CONFIG_NOSYSTEM="1", HTTP_PROXY="http://127.0.0.1:1",
                            HTTPS_PROXY="http://127.0.0.1:1", CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1",
                            APPDATA=str(self.home / "Roaming"), LOCALAPPDATA=str(self.home / "Local"))
        elif any(os.getenv(k) and Path(os.environ[k]).expanduser().resolve() != self.home / rel for k, rel in {
            "codex": [("CODEX_HOME", ".codex")], "claude": [("CLAUDE_CONFIG_DIR", ".claude")],
            "hermes": [("HERMES_HOME", ".hermes")], "opencode1": [("XDG_CONFIG_HOME", ".config")],
            "opencode2": [("XDG_CONFIG_HOME", ".config")]}.get(host, [])):
            raise conflict()
        if host == "claude-chat" and os.name == "nt" and not sandbox:
            if Path(os.getenv("APPDATA", "")).resolve() != self.home / "AppData/Roaming":
                raise conflict()
        if host.startswith("opencode") and not sandbox and os.getenv("OPENCODE_CONFIG"):
            raise conflict()

    @contextmanager
    def lock(self):
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        lock = self.root / "setup.lock"
        try:
            lock.mkdir()
        except FileExistsError:
            raise Problem("安装正在进行或上次被中断。请检查后再试。", "Setup is busy or was interrupted.")
        try:
            yield
        finally:
            lock.rmdir()

    def run(self, *cmd, stdin=""):
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        p = subprocess.run(cmd, input=stdin, text=True, encoding="utf-8", errors="replace",
                           capture_output=True, timeout=65, env=self.env, cwd=self.home, creationflags=flags)
        if p.returncode:
            raise Problem(f"执行失败（{Path(cmd[0]).name}，退出码 {p.returncode}）。请关闭旧会话并检查插件权限。",
                          f"{Path(cmd[0]).name} failed ({p.returncode}). Close old sessions and check plugin permissions.")
        return p.stdout

    def cli(self, *args):
        if self.host == "codex":
            directory = self.home / ".codex"
            checked(self.home, directory)
            directory.mkdir(mode=0o700, exist_ok=True)
        if self.exe is None:
            self.exe = client(self.host, Path.home())
        return self.run(self.exe, "plugin", *args)

    def registered(self):
        cc = self.host == "claude"
        listing = json.loads(self.cli("marketplace", "list", "--json"))
        markets = listing if cc else listing["marketplaces"]
        match = [m for m in markets if m["name"] == MARKET]
        if match:
            loc = match[0].get("path" if cc else "root")
            if not loc or Path(loc).resolve() != self.dest:
                raise conflict()
        items = json.loads(self.cli("list", "--json"))
        plugins = items if cc else items["installed"]
        own = []
        for item in plugins:
            key = item.get("id" if cc else "pluginId", "")
            if key.split("@")[0] in ("orchledger", "orch-suite"):
                if key != ID or item.get("scope", "user") != "user":
                    raise conflict()
                own.append(item)
        if len(own) > 1 or (own and not match):
            raise conflict()
        return bool(match), own[0] if own else None

    def register(self):
        self.cli("marketplace", "add", str(self.dest))
        self.cli("install" if self.host == "claude" else "add", ID, "--json")

    def detach(self):
        market, plugin = self.registered()
        if plugin:
            if self.host == "claude":
                self.cli("uninstall", ID, "--keep-data")
            else:
                self.cli("remove", ID)
        if market:
            self.cli("marketplace", "remove", MARKET)
        if self.registered() != (False, None):
            raise conflict()

    def inspect(self):
        if not self.record.exists():
            if self.dest.exists() or self.backup.exists():
                raise conflict()
            return None
        rec = json.loads(self.record.read_bytes())
        if (rec.get("owner") != "orchledger.desktop" or rec.get("host") != self.host
                or not self.dest.is_dir() or rec.get("files") != digest(self.dest)):
            raise conflict()
        if self.config:
            if (not self.config.is_file()
                    or (sha(self.backup.read_bytes()) if self.backup.exists() else None) != rec["original"]):
                raise conflict()
            current = self.config.read_bytes()
            if self.host == "claude-chat":
                without_chat(current, self.backup.read_bytes() if self.backup.exists() else None, self.dest)
            elif sha(current) != rec["config"]:
                raise conflict()
        return rec

    def verify(self, record, *, allow_disabled=False):
        path = self.dest
        if self.host in CLIENTS:
            _, obj = self.registered()
            if not obj or (not allow_disabled and not obj["enabled"]) or obj["version"] != record["version"]:
                raise conflict()
            if self.host == "claude":
                path = Path(obj["installPath"]).resolve()
            else:
                path = Path(obj.get("installedPath") or obj.get("installPath") or
                            self.home / ".codex/plugins/cache" / MARKET / "orchledger" / obj["version"]).resolve()
            if self.home not in path.parents or digest(path) != record["files"]:
                raise conflict()
        version = json.loads(self.run(path / BIN, "version"))
        if version["version"] != record["version"] or version["name"] != "OrchLedger":
            raise conflict()
        query = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                 "params": {"name": "orch_version", "arguments": {}, "_meta": {
                     "io.modelcontextprotocol/protocolVersion": "2026-07-28",
                     "io.modelcontextprotocol/clientCapabilities": {}}}}
        result = json.loads(self.run(path / BIN, "mcp", stdin=json.dumps(query) + "\n"))
        data = json.loads(result["result"]["content"][0]["text"])
        if data["version"] != record["version"] or data["build_id"] != version["build_id"]:
            raise conflict()
        return version["version"]

    def apply(self, action):
        if action not in ("install", "check", "remove"):
            raise ValueError(action)
        with self.lock():
            rec = self.inspect()
            if not rec and action != "install":
                raise Problem("未发现由本安装器管理的版本。", "No installation managed by this app.")
            if action == "check":
                return self.verify(rec)
            if self.host in CLIENTS:
                present, plugin = self.registered()
                if not rec and (present or plugin):
                    raise conflict()
                if plugin and rec:
                    self.verify(rec, allow_disabled=action == "remove")
            if self.host == "antigravity" and self.dest.with_name("orch-suite").exists():
                raise conflict()
            if self.host.startswith("opencode"):
                other = "opencode1" if self.host == "opencode2" else "opencode2"
                if (self.root / (other + ".json")).exists():
                    raise conflict()
            with tempfile.TemporaryDirectory(dir=self.dest.parent if self.dest.parent.exists()
                                             else self.root) as tmp:
                return self.change(Path(tmp), rec, action == "remove")

    def change(self, tmp, rec, remove):
        stage, previous = tmp / "new", self.root / (self.host + ".recovery")
        if previous.exists() or previous.is_symlink():
            raise conflict()
        initial_record = self.record.read_bytes() if rec else None
        old = self.config.read_bytes() if self.config and self.config.exists() else None
        original = (self.backup.read_bytes() if self.backup.exists() else None) if rec else old
        base = without_chat(old, original, self.dest) if rec and self.host == "claude-chat" else original
        new = base
        record = {"owner": "orchledger.desktop", "version": __version__, "host": self.host}
        if not remove:
            unpack(self.archive, stage)
            if self.host == "antigravity":
                shutil.copyfile(stage / "adapters/antigravity/plugin.json", stage / "plugin.json")
                (stage / "mcp.json").unlink()
                for folder in (".claude-plugin", ".agents", "adapters"):
                    shutil.rmtree(stage / folder)
                hooks = hooks_for("antigravity", "guard", command(self.dest / BIN))
                (stage / "hooks.json").write_text(dump_json(hooks), encoding="utf-8")
            if self.config:
                new = configure(base or b"", self.dest, self.host)
                record.update(config=sha(new), original=sha(original) if original is not None else None)
            record["files"] = digest(stage)
        moved = staged = configured = attached = backed = detached = False
        try:
            # Validate again after extraction, before changing any existing install.
            if self.inspect() != rec:
                raise conflict()
            if rec:
                if self.host in CLIENTS:
                    self.detach()
                    detached = True
                self.dest.rename(previous)
                moved = True
            if not remove:
                self.dest.parent.mkdir(parents=True, exist_ok=True)
                stage.rename(self.dest)
                staged = True
            if self.config:
                if not rec and original is not None:
                    atomic(self.backup, None, original)
                    backed = True
                atomic(self.config, old, new)
                configured = True
            if not remove:
                if self.host in CLIENTS:
                    attached = True
                    self.register()
                version = self.verify(record)
                atomic(self.record, initial_record, dump_json(record).encode())
            else:
                atomic(self.record, initial_record, None)
                version = rec["version"]
        except Exception:
            cleanup_error = None
            if attached:
                try:
                    self.detach()
                except Exception as err:
                    cleanup_error = err
            if configured:
                atomic(self.config, new, old)
            if backed:
                atomic(self.backup, original, None)
            if staged:
                self.dest.rename(stage)
            if moved:
                previous.rename(self.dest)
            if detached:
                self.register()
            if cleanup_error:
                raise Problem("未完成，请在客户端检查残留的本地市场。",
                              "Setup stopped. Check for a remaining local marketplace.") from cleanup_error
            raise
        if remove and self.backup.exists():
            atomic(self.backup, original, None)
        if moved:
            shutil.rmtree(previous)
        return version
