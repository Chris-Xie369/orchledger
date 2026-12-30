"""Keep the bilingual install commands and current downloads in sync."""
from pathlib import Path
import re

from core import __version__

ROOT = Path(__file__).resolve().parents[2]


def test_current_installation_guides():
    tag = "v" + __version__
    base = "https://github.com/Chris-Xie369/orchledger/releases/download/" + tag + "/"
    archives = ("antigravity-full.zip", "antigravity-ledger.zip", "source.zip", "skills.zip",
                "plugin.zip", "claude-desktop.mcpb", "macOS-arm64.zip", "macOS-arm64.mcpb",
                "Windows-x64.exe", "Windows-x64.mcpb", "Linux-x64.zip")
    expected = {base + "OrchLedger-" + __version__ + "-" + tail for tail in archives}
    expected.add(base + "SHA256SUMS")
    commands = []
    for suffix in ("", ".zh-CN"):
        overview = (ROOT / ("README" + suffix + ".md")).read_text(encoding="utf-8")
        manual = ROOT / "docs" / ("guide" + suffix + ".md")
        guide = manual.read_text(encoding="utf-8")
        assert manual.relative_to(ROOT).as_posix() in overview
        assert "https://github.com/Chris-Xie369/orchledger.git" in overview
        for skill in ("route", "orchestrator", "boost", "swarm", "teamwork"):
            assert "skills/" + skill + "/SKILL.md" in overview
        changes = (ROOT / ("CHANGELOG" + suffix + ".md")).read_text(encoding="utf-8")
        assert "## [" + __version__ + "]" in changes
        assert "orch-suite" not in guide + overview and "ORCH_SUITE" not in guide + overview
        links = re.findall(r"\]\(([^)\s]+)\)", guide)
        assert {link for link in links if "/releases/download/" in link} == expected
        for location, content in ((ROOT, overview), (manual.parent, guide)):
            for link in re.findall(r"\]\(([^)\s]+)\)", content):
                if not link.startswith("https://"):
                    assert (location / link.split("#")[0]).is_file(), link
        blocks = re.findall(r"```sh\n(.*?)```", guide, re.S)
        assert any("Chris-Xie369/orchledger#" + tag in block for block in blocks)
        assert any("--ref " + tag in block and "codex plugin add orchledger@orchledger-marketplace" in block
                   for block in blocks)
        intro = guide.split("```sh", 1)[0]
        for asset in archives[-5:]:
            assert asset in intro and intro.index(asset) < intro.index("source.zip")
        assert "orch_version" in intro and "ChatGPT · Codex" in intro
        commands.append(blocks)
    assert commands[0] == commands[1]
