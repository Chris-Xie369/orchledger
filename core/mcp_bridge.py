"""Pure-stdlib JSON-RPC 2.0 stdio MCP server bridging hosts to OrchLedger core tools."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

_REPO_ROOT = str(Path(__file__).resolve().parent.parent)
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from core import __version__, board, ledger, router, worktree  # noqa: E402

MCP_PROTOCOL_VERSION = "2024-11-05"

TOOL_DEFINITIONS: List[Dict[str, Any]] = [
    {
        "name": "orch_route",
        "description": "Classify a prompt into direct, orch-loop, orch-boost, orch-swarm, or orch-teamwork.",
        "inputSchema": {
            "type": "object",
            "properties": {"prompt": {"type": "string"}},
            "required": ["prompt"],
        },
    },
    {
        "name": "orch_status",
        "description": "Read the active OrchLedger run ledger diagnostic status for a workspace.",
        "inputSchema": {
            "type": "object",
            "properties": {"workspace": {"type": "string"}},
        },
    },
    {
        "name": "orch_audit_tests",
        "description": "Run locked test anti-tampering audit for the active run in a workspace.",
        "inputSchema": {
            "type": "object",
            "properties": {"workspace": {"type": "string"}},
        },
    },
    {
        "name": "orch_worktree_analyze",
        "description": "Analyze static import dependencies to split shared_base vs parallel_leaves.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "workspace": {"type": "string"},
                "files": {"type": "array", "items": {"type": "string"}},
                "fan_in_threshold": {"type": "integer", "default": 2},
            },
            "required": ["workspace", "files"],
        },
    },
    {
        "name": "orch_board_post",
        "description": "Post an append-only @mention message onto the shared SQLite WAL board.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "db_path": {"type": "string"},
                "sender": {"type": "string"},
                "body": {"type": "string"},
                "recipient": {"type": "string"},
            },
            "required": ["db_path", "sender", "body"],
        },
    },
    {
        "name": "orch_board_read",
        "description": "Read messages from the shared SQLite WAL board addressed to a worker/group.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "db_path": {"type": "string"},
                "recipient": {"type": "string"},
                "group_name": {"type": "string"},
                "since_id": {"type": "integer", "default": 0},
            },
            "required": ["db_path"],
        },
    },
]


def _dispatch_tool(name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
    if name == "orch_route":
        return router.classify_intent(str(arguments.get("prompt") or ""))

    if name == "orch_status":
        ws = str(arguments.get("workspace") or ".")
        active = ledger.load_active_run(ws)
        if active is None:
            return {"active": False, "workspace": str(Path(ws).resolve())}
        report = active.get_diagnostic_report()
        report["active"] = True
        return report

    if name == "orch_audit_tests":
        ws = str(arguments.get("workspace") or ".")
        active = ledger.load_active_run(ws)
        if active is None:
            return {"ok": True, "checked_files": [], "violations": [], "note": "No active run."}
        return active.audit_locked_tests()

    if name == "orch_worktree_analyze":
        ws = Path(str(arguments.get("workspace") or "."))
        files = [str(f) for f in (arguments.get("files") or [])]
        threshold = int(arguments.get("fan_in_threshold") or 2)
        return worktree.analyze_dependencies(ws, files, fan_in_threshold=threshold)

    if name == "orch_board_post":
        db_path = Path(str(arguments["db_path"]))
        mb = board.MessageBoard(db_path)
        return mb.post(
            sender=str(arguments["sender"]),
            body=str(arguments["body"]),
            recipient=arguments.get("recipient"),
        )

    if name == "orch_board_read":
        db_path = Path(str(arguments["db_path"]))
        mb = board.MessageBoard(db_path)
        msgs = mb.read(
            recipient=arguments.get("recipient"),
            group_name=arguments.get("group_name"),
            since_id=int(arguments.get("since_id") or 0),
        )
        return {"messages": msgs}

    raise KeyError("Unknown MCP tool: {0}".format(name))


def handle_jsonrpc_request(request: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Handle a single JSON-RPC 2.0 MCP request; return None for notifications."""
    req_id = request.get("id")
    method = request.get("method")
    params = request.get("params") or {}

    if method == "notifications/initialized" or req_id is None:
        return None

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": MCP_PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "orchledger", "version": __version__},
            },
        }

    if method == "tools/list":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {"tools": TOOL_DEFINITIONS},
        }

    if method == "tools/call":
        tool_name = str(params.get("name") or "")
        arguments = params.get("arguments") or {}
        try:
            result = _dispatch_tool(tool_name, arguments)
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}],
                    "isError": False,
                },
            }
        except Exception as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [
                        {
                            "type": "text",
                            "text": json.dumps(
                                {"error": type(exc).__name__, "message": str(exc)},
                                ensure_ascii=False,
                            ),
                        }
                    ],
                    "isError": True,
                },
            }

    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": "Method not found: {0}".format(method)},
    }


def main() -> int:
    for line in sys.stdin:
        stripped = line.strip()
        if not stripped:
            continue
        try:
            req = json.loads(stripped)
            if not isinstance(req, dict):
                raise ValueError("JSON-RPC payload must be an object.")
        except Exception as exc:
            err_resp = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": "Parse error: {0}".format(exc)},
            }
            sys.stdout.write(json.dumps(err_resp) + "\n")
            sys.stdout.flush()
            continue

        resp = handle_jsonrpc_request(req)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
