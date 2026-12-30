"""Host-specific rendering of shared lifecycle hooks."""

from __future__ import annotations

import json
from typing import Any, Dict, Optional


def hooks_for(host: str, guard: Optional[str] = None, python: str = "python3") -> Dict[str, Any]:
    """Render lifecycle commands for the host's event and matcher layout."""
    if host not in ("antigravity", "codex", "claude-code"):
        raise ValueError(f"No JSON lifecycle hooks for {host}.")
    vendor = {}
    for event in ("PreToolUse", "PostToolUse", "UserPromptSubmit", "Stop"):
        tool_event = event in ("PreToolUse", "PostToolUse")
        actual = "PreInvocation" if host == "antigravity" and event == "UserPromptSubmit" else event
        command = "{} {} --host {} --event {}".format(python, guard or "core/guard.py", host, actual)
        if host == "codex" and tool_event:
            command += " --fail-closed-exit"
        handler = {"type": "command", "command": command, "timeout": 15}
        if host == "antigravity" and not tool_event:
            vendor[actual] = [handler]
        else:
            matcher: Dict[str, Any] = {"matcher": "*"} if tool_event else {}
            matcher["hooks"] = [handler]
            vendor[actual] = [matcher]
    return {"orch-guard": {"enabled": True, **vendor}} if host == "antigravity" else {"hooks": vendor}


def dump_json(data: Dict[str, Any]) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"
