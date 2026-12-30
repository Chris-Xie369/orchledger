"""Pure-stdlib JSON-RPC 2.0 stdio MCP server bridging hosts to OrchLedger core tools."""

from __future__ import annotations

import json
import queue
import sys
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

_REPO_ROOT = str(Path(__file__).resolve().parent.parent)
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from core import __version__, board, build_info, ledger, roles, router, worktree  # noqa: E402

MCP_PROTOCOL_VERSION = "2026-07-28"
LEGACY = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
SUPPORTED = [MCP_PROTOCOL_VERSION, *LEGACY]
NS = "io.modelcontextprotocol/"
INFO = {"name": "orchledger", "version": __version__}
CAPABILITIES: Dict[str, Any] = {"tools": {}}
CACHE = {"ttlMs": 60000, "cacheScope": "private"}

TOOL_DEFINITIONS: List[Dict[str, Any]] = [
    {
        "name": "orch_version",
        "description": "Identify the installed OrchLedger build and supported MCP versions.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "orch_usage",
        "description": "Summarize recorded role usage for the active run without invoking a model.",
        "inputSchema": {
            "type": "object",
            "properties": {"workspace": {"type": "string"}},
            "required": ["workspace"],
        },
    },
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
        "description": "Read active run status. Supply the absolute project root as workspace.",
        "inputSchema": {
            "type": "object",
            "properties": {"workspace": {"type": "string"}},
        },
    },
    {
        "name": "orch_audit_tests",
        "description": "Audit locked tests. Supply the absolute project root as workspace.",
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
                "fan_in_threshold": {"type": "integer", "minimum": 1, "default": 2},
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
        "description": "Read messages from an existing OrchLedger SQLite board. May create SQLite WAL files.",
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


TOOLS = {tool["name"]: tool for tool in TOOL_DEFINITIONS}
for definition in TOOL_DEFINITIONS:
    definition["inputSchema"]["additionalProperties"] = False
    definition["annotations"] = {"readOnlyHint": definition["name"] != "orch_board_post",
                                 "openWorldHint": False}


def _validate(tool: Dict[str, Any], args: Dict[str, Any]) -> None:
    """Validate the small subset used by our own tool declarations."""
    schema = tool["inputSchema"]
    for key in schema.get("required", []):
        if key not in args:
            raise ValueError(f"Missing argument: {key}")
    for key, value in args.items():
        field = schema["properties"].get(key)
        if field is None:
            raise ValueError(f"Unknown argument: {key}")
        kind = field["type"]
        if kind == "string" and (not isinstance(value, str) or not value.strip()):
            raise ValueError(f"Expected a nonempty string for {key}")
        if kind == "integer" and type(value) is not int:
            raise ValueError(f"Expected an integer for {key}")
        if kind == "array" and (not isinstance(value, list)
                               or not all(isinstance(item, str) and item.strip() for item in value)):
            raise ValueError(f"Expected a list of strings for {key}")


def _dispatch_tool(name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
    if name == "orch_version":
        info = build_info()
        return dict(INFO, build_id=info["build_id"], protocols=SUPPORTED)

    if name == "orch_usage":
        run = ledger.load_active_run(arguments["workspace"])
        return dict(roles.report(run, False), active=True) if run else {"active": False}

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
        threshold = arguments.get("fan_in_threshold", 2)
        if threshold < 1:
            raise ValueError("fan_in_threshold must be positive.")
        return worktree.analyze_dependencies(ws, files, fan_in_threshold=threshold)

    if name == "orch_board_post":
        db_path = Path(arguments["db_path"])
        if db_path.is_symlink() or db_path.suffix.lower() not in (".db", ".sqlite", ".sqlite3"):
            raise ValueError("Choose a dedicated board file (.sqlite, .sqlite3 or .db).")
        if db_path.exists():
            # Verify an existing board before opening a writable connection.
            board.MessageBoard(db_path, read_only=True).read(recipient="orchledger", limit=0)
        mb = board.MessageBoard(db_path)
        return mb.post(
            sender=str(arguments["sender"]),
            body=str(arguments["body"]),
            recipient=arguments.get("recipient"),
        )

    if name == "orch_board_read":
        db_path = Path(arguments["db_path"])
        if not db_path.is_file():
            raise ValueError("No board at the requested path.")
        mb = board.MessageBoard(db_path, read_only=True)
        msgs = mb.read(
            recipient=arguments.get("recipient"),
            group_name=arguments.get("group_name"),
            since_id=int(arguments.get("since_id") or 0),
        )
        return {"messages": msgs}

    raise KeyError("Unknown MCP tool: {0}".format(name))


def _error(req_id: Any, code: int, message: str, **data: Any) -> Dict[str, Any]:
    error: Dict[str, Any] = {"code": code, "message": message}
    if data:
        error["data"] = data
    # MCP omits an unidentifiable request ID. Its RequestId excludes null.
    response: Dict[str, Any] = {"jsonrpc": "2.0", "error": error}
    if req_id is not None:
        response["id"] = req_id
    return response


def handle_jsonrpc_request(request: Any, *, legacy: bool = True) -> Optional[Dict[str, Any]]:
    """Dispatch one request. Direct users default to an established legacy connection."""
    if not isinstance(request, dict):
        return _error(None, -32600, "Invalid Request")
    if request.get("jsonrpc") != "2.0" or not isinstance(request.get("method"), str):
        key = request.get("id")
        return _error(key if type(key) in (str, int) else None, -32600, "Invalid Request")
    if "id" not in request:
        return None
    req_id, method = request["id"], request["method"]
    if type(req_id) not in (str, int):
        return _error(None, -32600, "Invalid request id")
    params = request.get("params", {})
    if not isinstance(params, dict) or not isinstance(params.get("_meta", {}), dict):
        return _error(req_id, -32602, "Expected object parameters and metadata")
    meta = params.get("_meta", {})
    modern = NS + "protocolVersion" in meta or NS + "clientCapabilities" in meta
    if modern:
        version = meta.get(NS + "protocolVersion")
        if not isinstance(version, str):
            return _error(req_id, -32602, "Missing protocol version")
        if version != MCP_PROTOCOL_VERSION:
            return _error(req_id, -32022, "Unsupported protocol version", requested=version, supported=SUPPORTED)
        if not isinstance(meta.get(NS + "clientCapabilities"), dict):
            return _error(req_id, -32602, "Missing client capabilities")
    elif method == "server/discover" or (not legacy and method not in ("initialize", "ping")):
        return _error(req_id, -32602, "Expected MCP request metadata or a legacy handshake")

    result: Dict[str, Any]
    if method == "initialize" and not modern:
        requested = params.get("protocolVersion", LEGACY[0])
        if not isinstance(requested, str):
            return _error(req_id, -32602, "Invalid protocol version")
        result = {"protocolVersion": requested if requested in LEGACY else LEGACY[0],
                  "capabilities": CAPABILITIES, "serverInfo": INFO}
    elif method == "ping" and not modern:
        result = {}
    elif method == "server/discover":
        result = dict(CACHE, supportedVersions=SUPPORTED, capabilities=CAPABILITIES)
    elif method == "tools/list":
        if "cursor" in params:
            return _error(req_id, -32602, "Invalid cursor")
        result = {"tools": TOOL_DEFINITIONS}
        if modern:
            result.update(CACHE)
    elif method == "tools/call":
        name, args = params.get("name"), params.get("arguments", {})
        if not isinstance(name, str) or name not in TOOLS:
            return _error(req_id, -32602, "Unknown tool")
        if not isinstance(args, dict):
            return _error(req_id, -32602, "Expected arguments object")
        try:
            _validate(TOOLS[name], args)
            payload = _dispatch_tool(name, args)
            failed = False
        except Exception as exc:
            payload = {"error": type(exc).__name__, "message": str(exc)}
            failed = True
        result = {"isError": failed, "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}]}
    else:
        return _error(req_id, -32601, "Method not found")
    if modern:
        result["resultType"] = "complete"
        result["_meta"] = {NS + "serverInfo": INFO}
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _invalid_number(value: str) -> None:
    raise ValueError("Not a JSON number")


def main() -> int:
    """Keep reading cancellations while a single worker preserves ledger operation order."""
    pending: Dict[Any, threading.Event] = {}
    incoming: queue.Queue = queue.Queue(maxsize=64)
    lock = threading.Lock()

    def write(message: Dict[str, Any]) -> None:
        sys.stdout.buffer.write((json.dumps(message, allow_nan=False) + "\n").encode("utf-8"))
        sys.stdout.buffer.flush()

    def worker() -> None:
        legacy = False
        while True:
            item = incoming.get()
            if item is None:
                return
            request, key, cancelled = item
            try:
                response = None if cancelled.is_set() else handle_jsonrpc_request(request, legacy=legacy)
                if response and "result" in response and request.get("method") == "initialize":
                    legacy = True
            except Exception:
                response = _error(key, -32603, "Internal error")
            with lock:
                if pending.get(key) is cancelled:
                    del pending[key]
                if response is not None and not cancelled.is_set():
                    write(response)

    thread = threading.Thread(target=worker)
    thread.start()
    try:
        for line in sys.stdin.buffer:
            try:
                request = json.loads(line.decode("utf-8"), parse_constant=_invalid_number)
            except (ValueError, RecursionError):
                with lock:
                    write(_error(None, -32700, "Parse error"))
                continue
            key = request.get("id") if isinstance(request, dict) else None
            cancelled = threading.Event()
            with lock:
                if (isinstance(request, dict) and "id" not in request and request.get("jsonrpc") == "2.0"
                        and request.get("method") == "notifications/cancelled"):
                    params = request.get("params")
                    target = params.get("requestId") if isinstance(params, dict) else None
                    if type(target) in (int, str) and target in pending:
                        pending[target].set()
                    continue
                if type(key) in (int, str):
                    if key in pending:
                        write(_error(key, -32600, "Duplicate in-flight id"))
                        continue
                    pending[key] = cancelled
                else:
                    key = None
            incoming.put((request, key, cancelled))
    finally:
        incoming.put(None)
        thread.join()
    return 0


if __name__ == "__main__":
    sys.exit(main())
