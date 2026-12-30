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

from core import __version__
from core.manifests import dump_json, hooks_for


SKILLS = ("boost", "orchestrator", "route", "swarm", "teamwork")
SKILL_FILES = ("SKILL.md", "agents/openai.yaml")
PLUGIN = "plugins/orchledger"
LOCAL = "adapters/local"
REPO = "https://github.com/Chris-Xie369/orchledger"
PROMPTS = [
    "Plan a change and list the tests before editing.",
    "Read the project handoff and show what remains.",
    "Review this milestone against its acceptance criteria.",
]


def markets(source, description):
    key = {"name": "orchledger"}
    market = {"name": "orchledger-marketplace"}
    return {
        ".agents/plugins/marketplace.json": {
            **market, "interface": {"displayName": "OrchLedger"},
            "plugins": [{**key, "source": {"source": "local", "path": source},
                         "policy": {"installation": "AVAILABLE", "authentication": "ON_INSTALL"},
                         "category": "Developer Tools"}],
        },
        ".claude-plugin/marketplace.json": {
            **market, "owner": {"name": "Chris-Xie369"},
            "metadata": {"description": "Project marketplace for OrchLedger."},
            "plugins": [{**key, "source": source, "version": __version__, "description": description}],
        },
    }


def rendered_files() -> Dict[Path, str]:
    identity = {
        "name": "orchledger", "version": __version__,
        "description": "Plan coding tasks, resume from a handoff and check delivery against test results.",
        "author": {"name": "OrchLedger contributors"}, "license": "MIT",
        "repository": REPO, "homepage": REPO,
    }
    schema = "https://agent-plugins.org/schemas/1.0.0/"
    interface = {
        "displayName": "OrchLedger", "shortDescription": "Plan, resume and verify coding work",
        "longDescription": identity["description"], "developerName": "OrchLedger contributors",
        "category": "Developer Tools", "websiteURL": REPO, "defaultPrompt": PROMPTS,
        "logo": "./assets/logo.svg", "composerIcon": "./assets/logo.svg",
        "supportURL": REPO + "/issues",
        "privacyPolicyURL": REPO + "/blob/main/docs/privacy.md",
        "termsOfServiceURL": REPO + "/blob/main/LICENSE",
    }
    portable = {
        "$schema": schema + "plugin.schema.json", **identity,
        "extensions": {"com.openai": {"interface": interface}},
    }
    local = {**identity, "description": "Local controller, workflow skills, hooks and MCP tools."}
    enhanced = {
        **portable, **local,
        "extensions": {"com.openai": {
            "hooks": "./adapters/codex/hooks.json",
            "interface": {**interface, "longDescription": local["description"]},
        }},
    }
    server = {"command": "python3", "args": ["${PLUGIN_ROOT}/core/mcp_bridge.py"]}
    claude = {
        **local,
        "agents": [f"./adapters/claude-code/agents/orch-{role}.md" for role in ("planner", "executor")],
        "hooks": "./adapters/claude-code/hooks/hooks.json",
        "mcpServers": {"orchledger": {**server, "args": ["${CLAUDE_PLUGIN_ROOT}/core/mcp_bridge.py"]}},
    }
    # OpenCode's transform uses the same canonical metadata as the other
    # hosts, without requiring a YAML library in the installed package.
    descriptions = {}
    for name in SKILLS:
        skill = (ROOT / "skills" / name / "SKILL.md").read_text(encoding="utf-8")
        header = skill.split("---", 2)[1]
        match = re.search(r"(?m)^description: >-\n((?:  [^\n]+\n)+)", header)
        if not match:
            raise ValueError(f"Expected a folded description in {name}/SKILL.md")
        descriptions[name] = " ".join(match.group(1).split())
    outputs = {
        ROOT / "adapters/opencode/skills.json": dump_json(descriptions),
        ROOT / "plugin.json": dump_json(portable),
        ROOT / "kimi.plugin.json": dump_json({
            **{k: identity[k] for k in ("name", "description", "version", "homepage", "license")},
            "skills": "./skills/",
            "interface": {k: interface[k] for k in ("displayName", "shortDescription", "developerName")},
        }),
        ROOT / "gemini-extension.json": dump_json({k: identity[k] for k in ("name", "description", "version")}),
        ROOT / ".cursor-plugin/plugin.json": dump_json({**identity, "displayName": "OrchLedger",
                                                        "logo": "assets/logo.svg"}),
        ROOT / ".claude-plugin/plugin.json": dump_json(identity),
        ROOT / LOCAL / "plugin.json": dump_json(enhanced),
        ROOT / LOCAL / "mcp.json": dump_json({"$schema": schema + "mcp.schema.json",
                                             "mcpServers": {"orchledger": {"type": "stdio", **server}}}),
        ROOT / LOCAL / ".claude-plugin/plugin.json": dump_json(claude),
        ROOT / "adapters/antigravity/skills.json": dump_json({
            **identity, "displayName": "OrchLedger", "logo": "assets/logo.svg", "suggestedPrompts": PROMPTS,
        }),
        ROOT / "adapters/antigravity/hooks.json": dump_json(hooks_for("antigravity")),
        ROOT / "adapters/codex/hooks.json": dump_json(hooks_for("codex", '"${PLUGIN_ROOT}/core/guard.py"')),
        ROOT / "adapters/claude-code/hooks/hooks.json":
            dump_json(hooks_for("claude-code", '"${CLAUDE_PLUGIN_ROOT}/core/guard.py"')),
    }
    for rel in (
        "adapters/antigravity/plugin.json", "adapters/hermes/config.json",
        "pyproject.toml", "package.json", *[str(path.relative_to(ROOT)) for path in sorted(ROOT.glob("skills/*/SKILL.md"))],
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
    for base, source, metadata in ((ROOT, "./" + PLUGIN, identity), (ROOT / LOCAL, "./", local)):
        catalog = markets(source, metadata["description"])
        outputs.update({base / path: dump_json(data) for path, data in catalog.items()})

    # Git marketplaces install this directory verbatim. Keep the controller,
    # development files and user state out of the installed copy.
    for rel in ("plugin.json", ".claude-plugin/plugin.json", "LICENSE", "assets/logo.svg",
                *(f"skills/{skill}/{item}" for skill in SKILLS for item in SKILL_FILES)):
        path = ROOT / rel
        outputs[ROOT / PLUGIN / rel] = outputs[path] if path in outputs else path.read_text(encoding="utf-8")
    outputs[ROOT / PLUGIN / "README.md"] = (ROOT / "adapters/README.md").read_text(encoding="utf-8")
    return outputs


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    stale = []
    outputs = rendered_files()
    for path in (ROOT / PLUGIN).rglob("*"):
        if path.is_symlink() or (not path.is_dir() and path not in outputs):
            raise ValueError(f"Unexpected file in installable plugin: {path}")
    for path, desired in outputs.items():
        if path.is_symlink() or path.resolve() != path:
            raise ValueError(f"Refusing linked output: {path}")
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
