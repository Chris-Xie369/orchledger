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
    assert err_resp["result"]["isError"] is True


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
