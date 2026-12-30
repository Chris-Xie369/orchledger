"""Cross-check the same portable entry points that host clients load."""
from __future__ import annotations

import json
from pathlib import Path
import sys
import subprocess

from core import __version__
from scripts.gen_manifests import LOCAL, PLUGIN, SKILLS, rendered_files

ROOT = Path(__file__).resolve().parents[2]


def read(path):
    return json.loads((ROOT / path).read_text(encoding="utf-8"))


def test_marketplace_and_manifests_share_identity():
    portable = read("plugin.json")
    claude = read(".claude-plugin/plugin.json")
    for obj in [portable, claude, read("kimi.plugin.json"), read(".cursor-plugin/plugin.json"),
                read("gemini-extension.json"), read("package.json"), read("adapters/antigravity/plugin.json"),
                read("adapters/hermes/config.json"), read("adapters/antigravity/skills.json")]:
        assert obj["name"] == "orchledger" and obj["version"] == __version__
    for base, rel in ((ROOT, "./" + PLUGIN), (ROOT / LOCAL, "./")):
        for path in [".agents/plugins/marketplace.json", ".claude-plugin/marketplace.json"]:
            market = read(base / path)
            assert market["name"] == "orchledger-marketplace"
            entry, = market["plugins"]
            assert entry["name"] == portable["name"]
            if path.startswith(".claude-plugin"):
                # The desktop catalog displays this before the plugin is added.
                assert entry["description"] == read(base / ".claude-plugin/plugin.json")["description"]
            assert entry["source"] in (rel, {"source": "local", "path": rel})
    assert set(portable["extensions"]["com.openai"]) == {"interface"}
    assert not set(claude).intersection({"agents", "hooks", "mcpServers"})
    assert read("kimi.plugin.json")["skills"] == "./skills/"
    assert not set(read("kimi.plugin.json")) & {"hooks", "mcpServers", "sessionStart"}
    assert not (ROOT / "mcp.json").exists()
    assert not (ROOT / ".codex-plugin/plugin.json").exists()
    for path, expected in rendered_files().items():
        assert path.read_text(encoding="utf-8") == expected


def test_portable_market_is_exact_and_static():
    directory = ROOT / PLUGIN
    files = {p.relative_to(directory).as_posix() for p in directory.rglob("*") if p.is_file()}
    common = {"plugin.json", ".claude-plugin/plugin.json", "assets/logo.svg", "LICENSE", "README.md"}
    expected = {f"skills/{skill}/{rel}" for skill in SKILLS for rel in ("SKILL.md", "agents/openai.yaml")}
    assert files == common | expected
    for rel in expected:
        assert (directory / rel).read_bytes() == (ROOT / rel).read_bytes()
    for skill in SKILLS:
        doc = (directory / "skills" / skill / "SKILL.md").read_text(encoding="utf-8")
        assert "allowed-tools:" not in doc and "orchctl" not in doc and "python3" not in doc
        assert "read-only" in doc and "Do not download" in doc
    assert set(p.name for p in (ROOT / "skills").iterdir() if p.is_dir()) == set(SKILLS)


def test_enhanced_manifests():
    portable = read(ROOT / LOCAL / "plugin.json")
    claude = read(ROOT / LOCAL / ".claude-plugin/plugin.json")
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
        args = (read(ROOT / LOCAL / "mcp.json") if host == "codex" else claude)["mcpServers"]["orchledger"]["args"]
        assert args == [f"{root}/core/mcp_bridge.py"]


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
