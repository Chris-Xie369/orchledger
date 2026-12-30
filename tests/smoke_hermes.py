"""Run using the Python in a Hermes Agent checkout with its pinned dependencies."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def probe(root):
    home = root / "home"
    home.mkdir()
    os.environ.update(HOME=str(home), USERPROFILE=str(home), HERMES_HOME=str(home / ".hermes"))
    import hermes_yaml as yaml
    from agent.shell_hooks import iter_configured_hooks, run_once

    dest, project = root / "bundle with spaces", root / "project"
    project.mkdir()
    os.chdir(project)

    def run(*args):
        return subprocess.check_output(args, text=True, timeout=30)

    native = os.environ.get("ORCHLEDGER_DESKTOP_ARCHIVE")
    if native:
        sys.path.insert(0, str(ROOT))
        from desktop.manager import Manager
        manager = Manager(home, "hermes", native, sandbox=True)
        manager.apply("install")
        dest = manager.dest
        config = yaml.safe_load(manager.config.read_text(encoding="utf-8"))
    else:
        run(sys.executable, ROOT / "scripts/install.py", "install", "--host", "hermes", "--dest", dest)
        config = yaml.safe_load((dest / "config.fragment.yaml").read_text(encoding="utf-8"))
    hooks = {h.event: h for h in iter_configured_hooks(config)}
    assert set(hooks) == {"pre_tool_call", "post_tool_call"}
    assert hooks["pre_tool_call"].fail_closed and config["skills"]["external_dirs"] == [str(dest / "skills")]
    mcp = config["mcp_servers"]["orchledger"]
    assert Path(mcp["command"] if native else mcp["args"][0]).is_file()

    def invoke(tool, args, event="pre_tool_call"):
        result = run_once(hooks[event], {"tool_name": tool, "args": args, "tool_call_id": "trial"})
        assert result["returncode"] == 0, result
        return result["parsed"]

    write = {"command": "echo test > target.txt"}
    assert not invoke("terminal", write)
    control = [dest / "orchctl"] if native else [sys.executable, dest / "core/orchctl.py"]
    state = json.loads(run(*control, "init", "--mode", "orch-loop"))
    assert state["phase"] == "PLANNING"
    assert not invoke("terminal", {"command": "pwd"})
    assert not invoke("terminal", {"command": "pwd"}, "post_tool_call")
    for tool, args in (("terminal", write), ("write_file", {"path": "target.txt"}), ("patch", {"path": "x"})):
        result = invoke(tool, args)
        assert result["action"] == "block" and "read-only phase" in result["message"], result
    print("PASS: Hermes config parser and shell hook runner, idle, planning reads, three blocked mutations.")


if __name__ == "__main__":
    previous = Path.cwd()
    with tempfile.TemporaryDirectory() as temp:
        try:
            probe(Path(temp).resolve())
        finally:
            os.chdir(previous)
