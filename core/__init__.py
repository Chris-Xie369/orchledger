"""Shared deterministic core for OrchLedger."""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path
from typing import Dict

__display_name__ = "OrchLedger"
__version__ = "0.6.0"


def build_info(root: Path = Path(__file__).resolve().parent.parent) -> Dict[str, str]:
    """Identify installed contents independently of their absolute directory."""
    root = root.resolve()
    patterns = (
        "core/*.py", "schemas/*.json", "skills/**/*.md", "rules/*.md",
        "plugin.json", "mcp.json", "manifest.json", "agents/*.md", "AGENTS.md",
        "adapters/**/*.json", "adapters/**/*.js", "adapters/*/config.toml",
        "adapters/*/agents/*.md", "adapters/*/AGENTS.md", ".agents/plugins/marketplace.json",
        ".claude-plugin/marketplace.json", "hooks.json", "hooks/hooks.json", ".claude-plugin/plugin.json",
        "plugins/*.js", "plugins/orch-guard-v2/*.js", "opencode.json", "opencode-v2.json", "config.json", "config.toml", "config.fragment.yaml",
    )
    files = sorted({file for pattern in patterns for file in root.glob(pattern) if file.is_file()})
    digest = hashlib.sha256()
    for file in files:
        digest.update(file.relative_to(root).as_posix().encode("utf-8") + b"\0")
        digest.update(hashlib.sha256(file.read_bytes()).digest())
    if getattr(sys, "frozen", False) and root == Path(__file__).resolve().parent.parent:
        # The freezer extracts into a fresh temporary path on every invocation.
        root = Path(sys.executable).resolve().parent
    return {"name": __display_name__, "version": __version__, "build_id": digest.hexdigest(), "install_path": str(root)}
