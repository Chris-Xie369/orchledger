"""Release layouts shared by the builder and isolated host probes."""
from __future__ import annotations

from pathlib import Path
import shutil

from scripts.gen_manifests import LOCAL, PLUGIN, SKILLS


STATIC_TARGETS = ("plugin", "skills", "antigravity")
TARGETS = STATIC_TARGETS + ("source", "local", "antigravity-ledger", "antigravity-full")


def assets(version):
    return {f"OrchLedger-{version}-{target}.zip" for target in TARGETS} | {"SHA256SUMS"}


def static_entries(target):
    if target not in STATIC_TARGETS:
        raise ValueError(target)
    entries = {"LICENSE": "LICENSE"}
    if target != "skills":
        entries.update({f"{PLUGIN}/README.md": "README.md", "assets/logo.svg": "assets/logo.svg",
                        "plugin.json" if target == "plugin" else "adapters/antigravity/skills.json": "plugin.json"})
    for skill in SKILLS:
        for file in ("SKILL.md", "agents/openai.yaml"):
            rel = f"{skill}/{file}"
            entries[f"skills/{rel}"] = rel if target == "skills" else f"skills/{rel}"
    return entries


def local_entries():
    # Only this explicit opt-in marketplace carries controller hooks and MCP.
    files = ("core", "schemas", "rules", "skills", "assets/logo.svg", "LICENSE",
             "adapters/codex/hooks.json", "adapters/claude-code/agents", "adapters/claude-code/hooks")
    entries = {rel: rel for rel in files}
    for rel in ("plugin.json", "mcp.json", ".agents/plugins/marketplace.json",
                ".claude-plugin/plugin.json", ".claude-plugin/marketplace.json", "README.md"):
        entries[f"{LOCAL}/{rel}"] = rel
    return entries


def stage_local(source: Path, destination: Path) -> None:
    """Create the enhanced marketplace in an empty, disposable test home."""
    destination.mkdir()
    for rel, key in local_entries().items():
        src, out = source / rel, destination / key
        if src.is_dir():
            shutil.copytree(src, out, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store"))
        else:
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, out)
