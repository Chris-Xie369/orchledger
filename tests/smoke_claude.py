"""Real Claude Code in an isolated home, with a local scripted Messages endpoint."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = "orchledger@orchledger-marketplace"


class Fixture(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path.startswith("/v1/messages/count_tokens"):
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"input_tokens": 100}')
            return
        if not self.path.startswith("/v1/messages"):
            self.send_error(404)
            return
        tools = {t["name"] for t in data.get("tools", [])}
        call = False
        if "Write" in tools:
            history = self.server.history
            call = not history
            history.append(data["messages"][-1])
        message = {"type": "message", "id": "msg_test", "model": data["model"], "role": "assistant",
                   "content": [], "stop_reason": None, "stop_sequence": None,
                   "usage": {"input_tokens": 100, "output_tokens": 0}}
        block = ({"type": "tool_use", "id": "toolu_fixture", "name": "Write", "input": {}}
                 if call else {"type": "text", "text": ""})
        args = {"file_path": str(self.server.target), "content": "hello\n"}
        delta = ({"type": "input_json_delta", "partial_json": json.dumps(args)}
                 if call else {"type": "text_delta", "text": "Finished."})
        reason = "tool_use" if call else "end_turn"
        self.send_response(200)
        if not data.get("stream"):
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            block.update({"input": args} if call else {"text": "Finished."})
            self.wfile.write(json.dumps(dict(message, content=[block], stop_reason=reason)).encode())
            return
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for event in [
            {"type": "message_start", "message": message},
            {"type": "content_block_start", "index": 0, "content_block": block},
            {"type": "content_block_delta", "index": 0, "delta": delta},
            {"type": "content_block_stop", "index": 0},
            {"type": "message_delta", "delta": {"stop_reason": reason, "stop_sequence": None},
             "usage": {"output_tokens": 1}},
            {"type": "message_stop"},
        ]:
            self.wfile.write(f'event: {event["type"]}\ndata: {json.dumps(event)}\n\n'.encode())


def probe(root, server):
    project, source = root / "project", root / "plugin source"
    project.mkdir()
    native = os.getenv("ORCHLEDGER_TEST_PAYLOAD")
    if native:
        shutil.copytree(native, source)
    for rel in ([] if native else [".claude-plugin", "adapters/claude-code", "core", "schemas", "skills"]):
        shutil.copytree(ROOT / rel, source / rel, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    env = dict(PATH=os.environ["PATH"], HOME=str(root), USERPROFILE=str(root), CLAUDE_CONFIG_DIR=str(root / ".claude"),
               GIT_CONFIG_NOSYSTEM="1", GIT_ALLOW_PROTOCOL="file", CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1",
               ANTHROPIC_API_KEY="local-fixture-only", ANTHROPIC_BASE_URL=f"http://127.0.0.1:{server.server_port}",
               NO_PROXY="127.0.0.1", HTTP_PROXY="http://127.0.0.1:1", HTTPS_PROXY="http://127.0.0.1:1")

    def run(*cmd):
        proc = subprocess.run(cmd, cwd=project, env=env, capture_output=True, text=True, timeout=50)
        if proc.returncode:
            raise RuntimeError(f"{cmd[0]} failed: {proc.stderr[-550:]} {proc.stdout[-550:]}")
        return proc.stdout

    run("git", "init")
    print(run("claude", "--version").strip())
    run("claude", "plugin", "validate", source)
    run("claude", "plugin", "install", "orchledger", "--marketplace", source, "--json")
    plugin, = [p for p in json.loads(run("claude", "plugin", "list", "--json")) if p["id"] == PLUGIN]
    assert plugin["enabled"]
    print("PASS: installed and enabled", PLUGIN, plugin["version"])
    server.target = project / "target.txt"

    def write():
        server.history = []
        output = run("claude", "-p", "Write the test file.", "--no-session-persistence", "--tools", "Write",
                     "--allowedTools", "Write", "--permission-mode", "dontAsk", "--max-turns", "3",
                     "--output-format", "stream-json", "--verbose", "--model", "claude-sonnet-4-6")
        events = [json.loads(line) for line in output.splitlines()]
        info = next(e for e in events if e.get("subtype") == "init")
        assert len([s for s in info["skills"] if s.startswith("orchledger:")]) == 5, info["skills"]
        assert {"orchledger:orch-planner", "orchledger:orch-executor"} <= set(info["agents"])
        assert any(s["name"].endswith(":orchledger") and s["status"] == "connected"
                   for s in info["mcp_servers"]), info["mcp_servers"]
        assert len(server.history) >= 2, str(events)[-600:]
        return str(server.history[1])

    write()
    assert server.target.read_text() == "hello\n"
    server.target.unlink()
    control = [source / ("orchctl.exe" if os.name == "nt" else "orchctl")] if native else [
        sys.executable, source / "core/orchctl.py"]
    run(*control, "init", "--mode", "orch-loop")
    response = write()
    assert "Blocked in read-only phase" in response and not server.target.exists(), response[:350]
    print("PASS: five skills, two agents, connected MCP, idle Write and planning refusal via plugin.")
    run("claude", "plugin", "uninstall", PLUGIN, "--json")
    assert not any(p["id"] == PLUGIN for p in json.loads(run("claude", "plugin", "list", "--json")))
    print("PASS: isolated uninstall.")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp, ThreadingHTTPServer(("127.0.0.1", 0), Fixture) as http:
        threading.Thread(target=http.serve_forever, daemon=True).start()
        try:
            probe(Path(temp).resolve(), http)
        finally:
            http.shutdown()
