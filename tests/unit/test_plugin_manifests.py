"""Cross-check the same portable entry points that host clients load."""
from __future__ import annotations

import json
from pathlib import Path
import sys
import subprocess

from core import __version__, mcp_bridge
from scripts.gen_manifests import rendered_files

ROOT = Path(__file__).resolve().parents[2]


def read(path):
    return json.loads((ROOT / path).read_text(encoding="utf-8"))


def test_marketplace_and_manifests_share_identity():
    portable = read("plugin.json")
    claude = read(".claude-plugin/plugin.json")
    for obj in [portable, claude, read("adapters/antigravity/plugin.json"),
                read("adapters/hermes/config.json"), read("adapters/claude-desktop/manifest.json")]:
        assert obj["name"] == "orchledger" and obj["version"] == __version__
    for path in [".agents/plugins/marketplace.json", ".claude-plugin/marketplace.json"]:
        market = read(path)
        assert market["name"] == "orchledger-marketplace"
        entry, = market["plugins"]
        assert entry["name"] == portable["name"]
        assert entry["source"] in ("./", {"source": "local", "path": "./"})
    assert all((ROOT / name).is_file() for name in claude["agents"])
    assert len(claude["agents"]) == 2
    for manifest, host, variable in [(portable["extensions"]["com.openai"], "codex", "PLUGIN_ROOT"),
                                      (claude, "claude-code", "CLAUDE_PLUGIN_ROOT")]:
        root = "${" + variable + "}"
        hooks = read(manifest["hooks"])["hooks"]
        assert set(hooks) == {"PreToolUse", "PostToolUse", "UserPromptSubmit", "Stop"}
        for event, groups in hooks.items():
            group, = groups
            handler, = group["hooks"]
            assert f'"{root}/core/guard.py" --host {host} --event {event}' in handler["command"]
        args = (read("mcp.json") if host == "codex" else claude)["mcpServers"]["orchledger"]["args"]
        assert args == [f"{root}/core/mcp_bridge.py"]
    for path, expected in rendered_files().items():
        assert path.read_text(encoding="utf-8") == expected


def test_mcpb_tool_inventory_matches_server():
    desktop = read("adapters/claude-desktop/manifest.json")
    assert {tool["name"] for tool in desktop["tools"]} == set(mcp_bridge.TOOLS)
    server = desktop["server"]
    assert server["entry_point"] == "core/mcp_bridge.py"
    assert server["mcp_config"]["args"] == ["${__dirname}/" + server["entry_point"]]


def test_standalone_claude_bundle_resolves_from_its_own_root(tmp_path):
    dest = tmp_path / "local plugin"
    subprocess.run([sys.executable, ROOT / "scripts/install.py", "install",
                    "--host", "claude-code", "--dest", dest], capture_output=True, check=True)
    plugin = read(dest / ".claude-plugin/plugin.json")
    assert all((dest / name).is_file() for name in plugin["agents"])
    assert "hooks" not in plugin and (dest / "hooks/hooks.json").is_file()
    assert (dest / "core/mcp_bridge.py").is_file()
    assert not (dest / ".claude-plugin/marketplace.json").exists()


def test_plugin_build_includes_agent_instructions_and_ignores_bytecode(tmp_path):
    from core import build_info

    path = tmp_path / "adapters/claude-code/agents/agent.md"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"original")
    baseline = build_info(tmp_path)["build_id"]
    (path.parent / "unrelated.pyc").write_bytes(b"cache")
    assert build_info(tmp_path)["build_id"] == baseline
    path.write_bytes(b"updated")
    assert build_info(tmp_path)["build_id"] != baseline
