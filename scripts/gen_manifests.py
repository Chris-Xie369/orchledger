"""Render host hook manifests and synchronize package versions."""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Dict

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import __version__, mcp_bridge
from core.manifests import dump_json, hooks_for


def rendered_files() -> Dict[Path, str]:
    identity = {
        "name": "orchledger", "version": __version__,
        "description": "Plan work, check locked tests and verify delivery across local coding agents.",
        "author": {"name": "OrchLedger contributors"}, "license": "MIT",
        "repository": "https://github.com/Chris-Xie369/orchledger",
    }
    marketplace = {"name": "orchledger-marketplace"}
    display = {"displayName": "OrchLedger"}
    schema = "https://agent-plugins.org/schemas/1.0.0/"
    portable = {
        "$schema": schema + "plugin.schema.json", **identity,
        "extensions": {"com.openai": {
            "hooks": "./adapters/codex/hooks.json",
            "interface": {**display, "shortDescription": "Plan, review and verify local development tasks",
                          "developerName": "OrchLedger contributors", "category": "Developer Tools"},
        }},
    }
    codex_market = {
        **marketplace, "interface": display,
        "plugins": [{"name": identity["name"], "source": {"source": "local", "path": "./"},
                     "policy": {"installation": "AVAILABLE", "authentication": "ON_INSTALL"},
                     "category": "Developer Tools"}],
    }
    claude_market = {
        **marketplace, "owner": {"name": "Chris-Xie369"},
        "metadata": {"description": "Project marketplace for OrchLedger."},
        "plugins": [{"name": identity["name"], "source": "./", "description": identity["description"],
                     "version": __version__}],
    }
    server = {"command": "python3", "args": ["${PLUGIN_ROOT}/core/mcp_bridge.py"]}
    claude = {
        **identity,
        "agents": [f"./adapters/claude-code/agents/orch-{role}.md" for role in ("planner", "executor")],
        "hooks": "./adapters/claude-code/hooks/hooks.json",
        "mcpServers": {"orchledger": {**server, "args": ["${CLAUDE_PLUGIN_ROOT}/core/mcp_bridge.py"]}},
    }
    desktop = {
        "manifest_version": "0.3", **identity, "display_name": "OrchLedger",
        "repository": {"type": "git", "url": identity["repository"]},
        "server": {"type": "python", "entry_point": "core/mcp_bridge.py", "mcp_config": {
            "command": "python3", "args": ["${__dirname}/core/mcp_bridge.py"],
            "platform_overrides": {"win32": {"command": "python"}},
        }},
        "compatibility": {"runtimes": {"python": ">=3.9"}},
        "tools": [{"name": t["name"], "description": t["description"]} for t in mcp_bridge.TOOL_DEFINITIONS],
    }
    outputs = {
        ROOT / "plugin.json": dump_json(portable),
        ROOT / "mcp.json": dump_json({"$schema": schema + "mcp.schema.json",
                                     "mcpServers": {"orchledger": {"type": "stdio", **server}}}),
        ROOT / ".agents/plugins/marketplace.json": dump_json(codex_market),
        ROOT / ".claude-plugin/marketplace.json": dump_json(claude_market),
        ROOT / ".claude-plugin/plugin.json": dump_json(claude),
        ROOT / "adapters/claude-desktop/manifest.json": dump_json(desktop),
        ROOT / "adapters/antigravity/hooks.json": dump_json(hooks_for("antigravity")),
        ROOT / "adapters/codex/hooks.json": dump_json(hooks_for("codex", '"${PLUGIN_ROOT}/core/guard.py"')),
        ROOT / "adapters/hermes/hooks.json": dump_json(hooks_for("hermes")),
        ROOT / "adapters/claude-code/hooks/hooks.json":
            dump_json(hooks_for("claude-code", '"${CLAUDE_PLUGIN_ROOT}/core/guard.py"')),
    }
    for rel in (
        "adapters/antigravity/plugin.json", "adapters/hermes/config.json",
        "pyproject.toml", *[str(path.relative_to(ROOT)) for path in sorted(ROOT.glob("skills/*/SKILL.md"))],
    ):
        path = ROOT / rel
        text = path.read_text(encoding="utf-8")
        payload, count = re.subn(
            r'(?m)^(\s*(?:"version"|version)\s*[:=]\s*")[^"]+(")',
            lambda match: match[1] + __version__ + match[2],
            text, count=1,
        )
        if count != 1:
            raise ValueError("Missing version declaration in " + rel)
        outputs[path] = payload
    return outputs


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    stale = []
    for path, desired in rendered_files().items():
        if path.is_file() and path.read_text(encoding="utf-8") == desired:
            continue
        if args.check:
            stale.append(str(path.relative_to(ROOT)))
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(desired, encoding="utf-8")
    if stale:
        print("Manifest files need regeneration: " + ", ".join(stale), file=sys.stderr)
    return int(bool(stale))


if __name__ == "__main__":
    sys.exit(main())
