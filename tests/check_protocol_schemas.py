"""Opt-in external checks. Requires jsonschema and network. Runtime stays stdlib-only."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys
from urllib.request import urlopen

import jsonschema

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from core import mcp_bridge as bridge  # noqa: E402

PORTABLE = "https://agent-plugins.org/schemas/1.0.0/"
MCP = ("https://raw.githubusercontent.com/modelcontextprotocol/modelcontextprotocol/"
       "b01915d4bbce59b39f65a36a89282f40e72921a4/schema/2026-07-28/schema.json")


def fetch(url, digest):
    with urlopen(url, timeout=30) as response:
        data = response.read(2_000_000)
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"Review the changed schema before updating its digest: {url}")
    return json.loads(data)


def check():
    for name, digest in [
        ("plugin", "0a4aad95ce337878ad38802ebf0daa3fde76abe3f65400c86bcbb1ec0b3ab883"),
        ("mcp", "6539175bfcdf43085855183e86da40ea94b166547a72b47ae9a0a390516d3acb"),
    ]:
        schema = fetch(PORTABLE + name + ".schema.json", digest)
        jsonschema.validate(json.loads((ROOT / (name + ".json")).read_bytes()), schema)
        print("PASS: Agent Plugins 1.0.0", name)
    definitions = fetch(MCP, "5f1f428cc8902fd3c3ecacf35dba3c1befe968a37767cc5e25d035764981f039")["$defs"]
    for method, kind, params in [
        ("server/discover", "DiscoverResultResponse", {}),
        ("tools/list", "ListToolsResultResponse", {}),
        ("tools/call", "CallToolResultResponse", {"name": "orch_version"}),
        ("tools/call", "CallToolResultResponse", {"name": "orch_route", "arguments": {}}),
        ("tools/call", "JSONRPCErrorResponse", {"name": "missing"}),
        ("server/discover", "UnsupportedProtocolVersionError", {}),
        ("tools/list", "JSONRPCErrorResponse", {}),
    ]:
        version = "unsupported" if kind.startswith("Unsupported") else bridge.MCP_PROTOCOL_VERSION
        params["_meta"] = {bridge.NS + "protocolVersion": version, bridge.NS + "clientCapabilities": {}}
        key = None if method == "tools/list" and kind == "JSONRPCErrorResponse" else "check"
        request = dict(jsonrpc="2.0", id=key, method=method, params=params)
        result = bridge.handle_jsonrpc_request(request, legacy=False)
        jsonschema.validate(result, {"$defs": definitions, "$ref": "#/$defs/" + kind})
        print("PASS: MCP", method, kind)


if __name__ == "__main__":
    check()
