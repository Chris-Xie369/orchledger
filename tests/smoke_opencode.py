"""Run an installed OpenCode V1 or V2 CLI against a loopback chat fixture."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


class ScriptedModel(BaseHTTPRequestHandler):
    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        call = bool(request.get("tools")) and request["messages"][-1]["role"] == "user"
        if call:
            args = {"command": self.server.command, "description": "Test write"}
            function = {"name": self.server.tool, "arguments": json.dumps(args)}
            delta = {"role": "assistant", "tool_calls": [
                {"type": "function", "index": 0, "id": "call_1", "function": function}
            ]}
        else:
            delta = {"role": "assistant", "content": "Finished."}
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for content, reason in [(delta, None), ({}, "tool_calls" if call else "stop")]:
            chunk = {"id": "fixture", "object": "chat.completion.chunk", "model": "sample", "created": 1,
                     "choices": [{"index": 0, "delta": content, "finish_reason": reason}]}
            self.wfile.write(("data: " + json.dumps(chunk) + "\n\n").encode())
        self.wfile.write(b"data: [DONE]\n\n")

    def log_message(self, *args):
        pass


def probe(root, server, binary, sdk):
    project, dest = root / "project", root / "OrchLedger bundle"
    project.mkdir()
    env = {k: os.environ[k] for k in ("PATH", "SystemRoot", "PATHEXT", "COMSPEC") if k in os.environ}
    for name in ("HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "TMPDIR"):
        (root / name).mkdir()
        env[name] = str(root / name)
    env.update(USERPROFILE=env["HOME"], TMP=env["TMPDIR"], TEMP=env["TMPDIR"], ORCHLEDGER_PYTHON=sys.executable,
               NO_PROXY="127.0.0.1", HTTP_PROXY="http://127.0.0.1:1", HTTPS_PROXY="http://127.0.0.1:1",
               OPENCODE_DISABLE_AUTOUPDATE="1", OPENCODE_DISABLE_MODELS_FETCH="1",
               OPENCODE_DISABLE_DEFAULT_PLUGINS="1", OPENCODE_DISABLE_PROJECT_CONFIG="1",
               OPENCODE_DISABLE_LSP_DOWNLOAD="1", GIT_CONFIG_NOSYSTEM="1")

    def run(*cmd):
        return subprocess.run(cmd, cwd=project, env=env, capture_output=True, text=True,
                              stdin=subprocess.DEVNULL, check=True, timeout=45).stdout

    native = os.environ.get("ORCHLEDGER_DESKTOP_ARCHIVE")

    def ctl(*cmd):
        control = [dest / ("orchctl.exe" if os.name == "nt" else "orchctl")] if native else [
            sys.executable, dest / "core/orchctl.py"]
        return json.loads(run(*control, *cmd))

    version = run(binary, "--version").strip()
    print(version)
    v2 = version.startswith("opencode v2.") or version.startswith("2.")
    if not v2:
        if not sdk or not version.startswith("1."):
            raise ValueError("Use an OpenCode V2 binary or supply --v1-sdk for OpenCode V1.")
        plugin = sdk / "node_modules/@opencode-ai/plugin/package.json"
        if json.loads(plugin.read_text(encoding="utf-8"))["version"] != version:
            raise ValueError("The preinstalled V1 SDK must match the OpenCode CLI version.")
        config = Path(env["XDG_CONFIG_HOME"]) / "opencode"
        shutil.copytree(sdk / "node_modules", config / "node_modules")
        (config / "package.json").write_text(json.dumps({"dependencies": {"@opencode-ai/plugin": version}}))
        shutil.copyfile(sdk / "package-lock.json", config / "package-lock.json")

    run("git", "init")
    target = project / "value.txt"
    target.write_text("bad")
    (project / "check.py").write_text("from pathlib import Path\nassert Path('value.txt').read_text().strip() == 'good'\n")
    check_python = "python" if os.name == "nt" else "python3"
    failing = subprocess.run([check_python, "check.py"], cwd=project, env=env,
                             capture_output=True, text=True, timeout=10)
    assert failing.returncode == 1 and "AssertionError" in failing.stderr
    run("git", "add", ".")
    run("git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.org", "commit", "-m", "initial")
    if native:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from desktop.manager import Manager
        manager = Manager(root / "HOME", "opencode2" if v2 else "opencode1", native, sandbox=True)
        manager.apply("install")
        config, dest = manager.config, manager.dest
    else:
        run(sys.executable, Path(__file__).resolve().parents[1] / "scripts/install.py",
            "install", "--host", "opencode", "--all", "--dest", dest)
        config = dest / ("opencode-v2.json" if v2 else "opencode.json")
    cfg = json.loads(config.read_text(encoding="utf-8"))
    cfg.update(model="fixture/sample", small_model="fixture/sample", enabled_providers=["fixture"], autoupdate=False,
               provider={"fixture": {"name": "Fixture", "npm": "@ai-sdk/openai-compatible",
                         "options": {"baseURL": f"http://127.0.0.1:{server.server_port}/v1", "apiKey": "demo"},
                         "models": {"sample": {"name": "sample", "limit": {"context": 300000, "output": 6000}}}}},
               permission={"bash": {"*": "allow", "echo forbidden*": "deny"}})
    config.write_text(json.dumps(cfg), encoding="utf-8")
    env["OPENCODE_CONFIG"] = str(config)
    server.tool = "shell" if v2 else "bash"

    def write(value, expected_error=None):
        server.command = f"echo {value} > value.txt"
        args = ["--standalone"] if v2 else []
        output = run(binary, "run", *args, "--format", "json", "-m", "fixture/sample", "--title", "Fixture", "Test")
        state, = [e["part"]["state"] for e in map(json.loads, output.splitlines()) if e["type"] == "tool_use"]
        print(server.command, state["status"], state.get("error", "")[:90])
        if expected_error:
            assert state["status"] == "error" and expected_error in state["error"]
            assert target.read_text().strip() == "bad"
        else:
            assert state["status"] == "completed" and target.read_text().strip() == value

    initial = ctl("init", "--mode", "orch-loop", "--lock-test", "check.py", "--allow-write", "value.txt")
    write("good", "Blocked in read-only phase")
    plan = {
        "schema_version": "1.0.0", "plan_id": "smoke", "run_id": initial["run_id"],
        "goal": "Fix the fixture", "created_at": initial["created_at"],
        "scope": {"allowed_files": ["value.txt"], "forbidden_files": [], "locked_tests": ["check.py"]},
        "steps": [{"id": "1", "title": "Fix", "files": ["value.txt"], "changes": "Update", "verification": "Test"}],
        "verification_commands": [{"command": check_python + " check.py", "expected_exit_code": 0, "required": True}],
        "replan_conditions": [], "negative_constraints": [],
    }
    (project / "plan.json").write_text(json.dumps(plan))
    ctl("scope", "--plan-path", "plan.json")
    ctl("phase", "--to", "EXECUTING", "--reason", "fixture")
    write("forbidden", "Permission denied" if v2 else "specified a rule")
    write("good")
    review = ctl("phase", "--to", "REVIEWING", "--reason", "fixture")
    assert review["counters"]["execution_steps"] == 1
    evidence = ctl("verify", "--", check_python, "check.py")["evidence"]
    audit = ctl("audit-tests")
    assert evidence["passed"] and audit["ok"]
    result = ctl("close", "--status", "COMPLETED", "--reason", "verified")
    assert result["phase"] == "COMPLETED"
    print(result["phase"], result["run_id"], evidence["evidence_id"], "execution_steps=1")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path, help="Path to the native OpenCode executable")
    parser.add_argument("--v1-sdk", type=Path, help="Directory containing node_modules with @opencode-ai/plugin")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp, ThreadingHTTPServer(("127.0.0.1", 0), ScriptedModel) as http:
        threading.Thread(target=http.serve_forever, daemon=True).start()
        try:
            probe(Path(tmp).resolve(), http, args.binary.resolve(), args.v1_sdk)
        except subprocess.CalledProcessError as error:
            print(error.stdout[-1000:], error.stderr[-1000:], file=sys.stderr)
            raise
        finally:
            http.shutdown()
