"""Drive the installed OpenCode V2 callbacks against a disposable ledger."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import stage_plan
from core import ledger


def test_installed_opencode_v2_hooks(tmp_path):
    package = tmp_path / "installed bundle"
    project = tmp_path / "sample"
    project.mkdir()
    installer = Path(__file__).resolve().parents[2] / "scripts/install.py"
    subprocess.run([sys.executable, installer, "install", "--host", "opencode", "--all", "--dest", package],
                   check=True, capture_output=True)
    v1 = json.loads((package / "opencode.json").read_text(encoding="utf-8"))
    v2 = json.loads((package / "opencode-v2.json").read_text(encoding="utf-8"))
    assert "plugins" not in v1 and "plugin" not in v2
    plugin, = v2["plugins"]
    entry = Path(plugin) / "index.js"
    assert entry.is_file() and v1["plugin"] == [(package / "plugins/orch-guard.js").as_uri()]
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is unavailable")

    script = """
    import { writeFileSync } from "node:fs";
    const plugin = (await import(process.argv[1])).default;
    const hooks = {};
    await plugin.setup({location: {directory: process.cwd()}, tool: {
      hook: async (name, callback) => { hooks[name] = callback; },
    }});
    const event = { id: "call_1", sessionID: "test", tool: "shell",
                    input: { command: "echo value > app.txt" } };
    try {
      await hooks["execute.before"](event);
    } catch (err) {
      console.log(err.message);
      process.exit(0);
    }
    if (process.argv[2] === "deny") {
      await hooks["execute.after"]({...event, status: "error", error: {message: "Permission denied"}});
    } else {
      writeFileSync(process.argv[2], "value");
      const result = {content: [{type: "text", text: "original"}], metadata: {exit: 0}};
      await hooks["execute.after"]({...event, status: "completed", result});
      console.log(JSON.stringify(result.content));
    }
    """

    def call(action):
        return subprocess.run([node, "--input-type=module", "-e", script, entry.as_uri(), action],
                              cwd=project, env=dict(os.environ, ORCH_SUITE_PYTHON=sys.executable),
                              check=True, capture_output=True, text=True).stdout

    run = ledger.init_run(str(project), "orch-loop", allowed_write_paths=["app.txt"])
    assert "Blocked in read-only phase" in call("app.txt")
    assert not (project / "app.txt").exists()
    stage_plan(run)
    run.transition_phase("EXECUTING")
    call("deny")
    assert run.load()["counters"]["consecutive_failures"] == 1
    assert not list((run.run_dir / "snapshots").glob("*.json"))
    assert json.loads(call("app.txt")) == [{"type": "text", "text": "original"}]
    assert run.load()["counters"]["execution_steps"] == 1
    original, notice = json.loads(call("outside.txt"))
    assert original["text"] == "original" and "outside.txt" in notice["text"]
    assert run.load()["phase"] == "REPLAN_REQUIRED"
