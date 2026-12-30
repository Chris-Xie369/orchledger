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


def rendered_files() -> Dict[Path, str]:
    outputs = {
        ROOT / "hooks.json": dump_json(hooks_for("antigravity")),
        ROOT / "adapters/codex/hooks.json": dump_json(hooks_for("codex")),
        ROOT / "adapters/hermes/hooks.json": dump_json(hooks_for("hermes")),
        ROOT / "adapters/claude-code/hooks/hooks.json":
            dump_json(hooks_for("claude-code", '"${CLAUDE_PLUGIN_ROOT}/../../core/guard.py"')),
        ROOT / "adapters/claude-code/hooks/hooks.marketplace.json":
            dump_json(hooks_for("claude-code", '"${CLAUDE_PLUGIN_ROOT}/core/guard.py"')),
    }
    marketplace_path = ROOT / ".claude-plugin/marketplace.json"
    marketplace = json.loads(marketplace_path.read_text(encoding="utf-8"))
    plugin = next(entry for entry in marketplace["plugins"] if entry["name"] == "orchledger")
    plugin["hooks"] = hooks_for("claude-code", '"${CLAUDE_PLUGIN_ROOT}/core/guard.py"')["hooks"]
    plugin["version"] = __version__
    outputs[marketplace_path] = dump_json(marketplace)
    for rel in (
        "plugin.json", "adapters/hermes/config.json", "adapters/claude-code/.claude-plugin/plugin.json",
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
            path.write_text(desired, encoding="utf-8")
    if stale:
        print("Manifest files need regeneration: " + ", ".join(stale), file=sys.stderr)
    return int(bool(stale))


if __name__ == "__main__":
    sys.exit(main())
