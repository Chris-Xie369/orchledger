"""Unit tests for core/mcp_bridge.py (JSON-RPC 2.0 MCP stdio bridge)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from core import mcp_bridge

REPO_ROOT = Path(__file__).resolve().parent.parent.parent


def test_mcp_bridge_initialize_list_and_tool_calls(tmp_path: Path) -> None:
    init_resp = mcp_bridge.handle_jsonrpc_request({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
    assert init_resp is not None
    assert init_resp["result"]["serverInfo"]["name"] == "orchledger"

    notif_resp = mcp_bridge.handle_jsonrpc_request(
        {"jsonrpc": "2.0", "method": "notifications/initialized"}
    )
    assert notif_resp is None

    list_resp = mcp_bridge.handle_jsonrpc_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    tool_names = {t["name"] for t in list_resp["result"]["tools"]}
    assert {
        "orch_route",
        "orch_status",
        "orch_audit_tests",
        "orch_worktree_analyze",
        "orch_board_post",
        "orch_board_read",
    }.issubset(tool_names)

    route_resp = mcp_bridge.handle_jsonrpc_request(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "orch_route", "arguments": {"prompt": "Debug flaky race condition"}},
        }
    )
    assert route_resp["result"]["isError"] is False
    route_data = json.loads(route_resp["result"]["content"][0]["text"])
    assert route_data["target"] == "orch-boost"
    assert route_data["boost_track"] == "DeepInvestigator"

    db_path = str(tmp_path / "board.sqlite")
    post_resp = mcp_bridge.handle_jsonrpc_request(
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {
                "name": "orch_board_post",
                "arguments": {"db_path": db_path, "sender": "cmd", "body": "@all Ready"},
            },
        }
    )
    assert post_resp["result"]["isError"] is False

    read_resp = mcp_bridge.handle_jsonrpc_request(
        {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {"name": "orch_board_read", "arguments": {"db_path": db_path}},
        }
    )
    msgs = json.loads(read_resp["result"]["content"][0]["text"])["messages"]
    assert len(msgs) == 1
    assert msgs[0]["body"] == "@all Ready"

    err_resp = mcp_bridge.handle_jsonrpc_request(
        {
            "jsonrpc": "2.0",
            "id": 6,
            "method": "tools/call",
            "params": {"name": "nonexistent_tool", "arguments": {}},
        }
    )
    assert err_resp["error"]["code"] == -32602


def test_mcp_bridge_stdio_subprocess() -> None:
    lines = "\n".join(
        [
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize"}),
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
            json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}),
        ]
    ) + "\n"

    proc = subprocess.run(
        [sys.executable, str(REPO_ROOT / "core" / "mcp_bridge.py")],
        input=lines,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    out_lines = [json.loads(line) for line in proc.stdout.strip().splitlines()]
    assert len(out_lines) == 2
    assert out_lines[0]["id"] == 1
    assert out_lines[1]["id"] == 2


def _rpc(method, params=None, version="2026-07-28"):
    payload = dict(params or {})
    if version:
        payload["_meta"] = {"io.modelcontextprotocol/protocolVersion": version,
                            "io.modelcontextprotocol/clientCapabilities": {}}
    return mcp_bridge.handle_jsonrpc_request(
        {"jsonrpc": "2.0", "id": "test", "method": method, "params": payload},
        legacy=not version,
    )


def test_modern_discovery_and_per_request_versions():
    discovery = _rpc("server/discover")["result"]
    assert discovery["resultType"] == "complete"
    assert discovery["supportedVersions"] == mcp_bridge.SUPPORTED
    assert discovery["capabilities"] == {"tools": {}}
    assert discovery["_meta"]["io.modelcontextprotocol/serverInfo"]["name"] == "orchledger"
    listing = _rpc("tools/list")["result"]
    for payload in (discovery, listing):
        assert payload["cacheScope"] == "private" and payload["ttlMs"] >= 0
    assert set(t["name"] for t in listing["tools"]) == set(mcp_bridge.TOOLS)
    assert _rpc("ping")["error"]["code"] == -32601
    unsupported = _rpc("tools/list", version="2099-01-01")["error"]
    assert unsupported["code"] == -32022
    assert unsupported["data"] == {"requested": "2099-01-01", "supported": mcp_bridge.SUPPORTED}
    assert _rpc("server/discover", version=None)["error"]["code"] == -32602
    assert _rpc("tools/list", {"cursor": "bad"})["error"]["code"] == -32602
    assert _rpc("tools/list", {"_meta": {mcp_bridge.NS + "protocolVersion": "2026-07-28"}},
                version=None)["error"]["code"] == -32602


def test_legacy_negotiation_and_ping():
    for version in mcp_bridge.LEGACY:
        result = _rpc("initialize", {"protocolVersion": version}, None)["result"]
        assert result["protocolVersion"] == version
        assert "resultType" not in result
    assert _rpc("initialize", {"protocolVersion": "unknown"}, None)["result"]["protocolVersion"] == "2025-11-25"
    assert _rpc("ping", version=None)["result"] == {}


def test_diagnostics_and_argument_validation(tmp_path):
    from core import ledger, __version__

    def call(name, **args):
        return _rpc("tools/call", {"name": name, "arguments": args})["result"]

    def read(name, **args):
        result = call(name, **args)
        assert not result["isError"] and result["resultType"] == "complete"
        return json.loads(result["content"][0]["text"])

    assert read("orch_version")["version"] == __version__
    assert read("orch_usage", workspace=str(tmp_path))["active"] is False
    run = ledger.init_run(str(tmp_path), "orch-loop")
    assert read("orch_usage", workspace=str(tmp_path))["run_id"] == run.run_id
    assert read("orch_status", workspace=str(tmp_path))["phase"] == "PLANNING"
    assert read("orch_audit_tests", workspace=str(tmp_path))["ok"]
    assert call("orch_board_post", db_path="unused")["isError"]
    assert call("orch_route", prompt={})["isError"]
    assert call("orch_route", prompt="x", unlisted=True)["isError"]
    assert call("orch_worktree_analyze", workspace=str(tmp_path), files=["x"], fan_in_threshold=True)["isError"]
    assert call("orch_worktree_analyze", workspace=str(tmp_path), files=[1])["isError"]
    assert _rpc("tools/call", {"name": "orch_usage", "arguments": []})["error"]["code"] == -32602


def test_board_errors_do_not_create_read_targets_or_modify_other_files(tmp_path):
    import sqlite3

    path = tmp_path / "other.db"
    args = {"db_path": str(path)}
    assert _rpc("tools/call", {"name": "orch_board_read", "arguments": args})["result"]["isError"]
    assert not path.exists()
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE other (id INTEGER)")
    conn.close()
    before = path.read_bytes()
    args.update(sender="a", body="message")
    assert _rpc("tools/call", {"name": "orch_board_post", "arguments": args})["result"]["isError"]
    assert path.read_bytes() == before


def test_stdio_recovers_from_malformed_data_and_ignores_notifications():
    lines = [b'{', b'[]', b'\xff', b'{"jsonrpc":"2.0","id":1,"method":"initialize"}',
             b'{"jsonrpc":"2.0","method":"notifications/initialized"}',
             b'{"jsonrpc":"2.0","id":2,"method":"ping"}',
             b'{"jsonrpc":"2.0","id":3,"method":"tools/list","params":false}',
             b'{"jsonrpc":"2.0","id":4,"method":"tools/list"}']
    result = subprocess.run([sys.executable, str(REPO_ROOT / "core/mcp_bridge.py")],
                            input=b"\n".join(lines) + b"\n", capture_output=True, timeout=15, check=True)
    rows = [json.loads(line) for line in result.stdout.splitlines()]
    assert sorted(row["error"]["code"] for row in rows if "id" not in row) == [-32700, -32700, -32600]
    known = {r["id"]: r for r in rows if "id" in r}
    assert len(rows) == 7 and known[2]["result"] == {}
    assert known[3]["error"]["code"] == -32602
    assert "tools" in known[4]["result"] and not result.stderr


def test_malformed_request_ids_are_omitted_and_known_ids_preserved():
    for invalid in (None, True, 0.5, [], {}):
        reply = mcp_bridge.handle_jsonrpc_request({"jsonrpc": "2.0", "id": invalid, "method": "tools/list"})
        assert "id" not in reply and reply["error"]["code"] == -32600
    assert mcp_bridge.handle_jsonrpc_request({"jsonrpc": "2.0", "id": 0})["id"] == 0
    args = {"workspace": ".", "files": ["test.py"], "fan_in_threshold": 0}
    assert _rpc("tools/call", {"name": "orch_worktree_analyze", "arguments": args})["result"]["isError"]


def test_stdio_cancellation_skips_queue_and_preserves_later_requests(monkeypatch):
    from io import BytesIO
    import threading
    from types import SimpleNamespace

    calls, output = [], BytesIO()
    started, resume = threading.Event(), threading.Event()
    meta = {mcp_bridge.NS + "protocolVersion": mcp_bridge.MCP_PROTOCOL_VERSION,
            mcp_bridge.NS + "clientCapabilities": {}}

    def fake_dispatch(name, args):
        calls.append(args["prompt"])
        if args["prompt"] == "running":
            started.set()
            assert resume.wait(5)
        return {"ok": True}

    def request(key, prompt):
        params = {"_meta": meta, "name": "orch_route", "arguments": {"prompt": prompt}}
        return json.dumps(dict(jsonrpc="2.0", id=key, method="tools/call", params=params)).encode() + b"\n"

    def inputs():
        yield request(1, "running")
        assert started.wait(5)
        yield request(2, "pending")
        for key in (1, 2, 99):
            yield json.dumps(dict(jsonrpc="2.0", method="notifications/cancelled",
                                  params={"requestId": key})).encode() + b"\n"
        yield request(3, "next")
        resume.set()

    monkeypatch.setattr(mcp_bridge, "_dispatch_tool", fake_dispatch)
    streams = SimpleNamespace(stdin=SimpleNamespace(buffer=inputs()), stdout=SimpleNamespace(buffer=output))
    monkeypatch.setattr(mcp_bridge, "sys", streams)
    assert mcp_bridge.main() == 0
    assert calls == ["running", "next"]
    reply, = [json.loads(line) for line in output.getvalue().splitlines()]
    assert reply["id"] == 3 and not reply["result"]["isError"]
