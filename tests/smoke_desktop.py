"""Exercise the frozen distribution with an empty PATH and a disposable user."""
import argparse
import json
import os
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import __version__
from desktop.manager import BIN, CLIENTS, HOSTS, Manager, Problem


def probe(build, clients, agy):
    with tempfile.TemporaryDirectory(prefix="OrchLedger 安装 ") as tmp:
        root = Path(tmp).resolve()
        for host in HOSTS:
            if host in CLIENTS and not clients or host == "hermes" and os.name == "nt":
                continue
            home = root / host
            home.mkdir()
            manager = Manager(home, host, build / "payload.zip", sandbox=True)
            manager.env["PATH"] = str(home / "empty")
            if manager.config:
                manager.config.parent.mkdir(parents=True)
                saved = b"model: test\n" if host == "hermes" else b'{"instructions":["notes.md"]}\n'
                manager.config.write_bytes(saved)
            if host == "antigravity":
                # Run the unmodified distribution once with a Unicode installation path.
                # Unlike the GUI, this disposable test may show the launch diagnostic.
                test_dir = home / "客户端"
                shutil.copytree(build / "payload", test_dir)
                raw = subprocess.check_output([test_dir / BIN, "version"], cwd=home, env=manager.env)
                assert Path(json.loads(raw.decode("utf-8"))["install_path"]) == test_dir
            for action in ("install", "check", "install"):
                assert manager.apply(action) == __version__
            if host == "antigravity":
                if agy:
                    subprocess.run([agy, "plugin", "validate", "--strict", manager.dest],
                                   check=True, cwd=home, env=manager.env)
                binary = manager.dest / BIN
                (home / "test.py").write_bytes(b"assert True\n")
                request = json.dumps(dict(cwd=str(home), hook_event_name="PreToolUse",
                                          tool_name="Write", tool_input={"file_path": str(home / "edit")}))
                guard = [binary, "guard", "--host", "codex", "--event", "PreToolUse", "--fail-closed-exit"]
                def write_check():
                    return subprocess.run(guard, input=request, capture_output=True, text=True, encoding="utf-8",
                                          cwd=home, env=manager.env)
                assert write_check().returncode == 0
                manager.run(binary, "init", "--mode", "orch-loop", "--lock-test", "test.py")
                blocked = write_check()
                assert blocked.returncode == 2 and "PLANNING" in blocked.stderr, blocked
            if manager.config:
                assert str(manager.dest.name) in manager.config.read_text(encoding="utf-8")
                assert manager.backup.read_bytes() == saved
            if host == "claude-chat":
                current = json.loads(manager.config.read_bytes())
                entry = current["mcpServers"]["orchledger"]
                assert entry == {"command": str(manager.dest / BIN), "args": ["mcp"]}
                current["locale"] = "zh"
                manager.config.write_text(json.dumps(current), encoding="utf-8")
                assert manager.apply("install") == __version__
                saved = (json.dumps(dict(json.loads(saved), locale="zh"), indent=2) + "\n").encode()
            assert manager.apply("remove") == __version__
            assert not manager.dest.exists() and not manager.record.exists()
            if host in CLIENTS:
                assert manager.registered() == (False, None)
            if manager.config:
                assert manager.config.read_bytes() == saved
            if host == "antigravity":
                assert (home / ".orch").is_dir()
            try:
                manager.apply("check")
            except Problem as err:
                assert "No installation" in err.en
            else:
                raise AssertionError(host)
            print("PASS:", host, "install / check / reinstall / remove / absence")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("--clients", action="store_true", help="Use installed Codex and Claude engines")
    parser.add_argument("--agy", type=Path)
    args = parser.parse_args()
    if not __debug__:
        parser.error("Assertions required")
    probe(args.build.resolve(), args.clients, args.agy)
