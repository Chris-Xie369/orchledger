"""Keep the bilingual install commands and current downloads in sync."""
from pathlib import Path
import re

from core import __version__
from scripts.distribution import assets

ROOT = Path(__file__).resolve().parents[2]


def test_current_installation_guides():
    tag = "v" + __version__
    base = "https://github.com/Chris-Xie369/orchledger/releases/download/" + tag + "/"
    expected = {base + name for name in assets(__version__)}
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
        for retired in ("Windows-x64.exe", "macOS-arm64.zip", ".mcpb", "Linux-x64.zip", "PyInstaller"):
            assert retired not in guide + overview
        assert len(overview.splitlines()) <= 55
        # Most native client commands appear inline in the installation table.
        inline = [
            command for row in guide.splitlines() if row.startswith("|")
            for command in re.findall(r"`([^`\n]+)`", row)
        ]
        assert all(any(cmd.startswith(app + " ") for cmd in inline)
                   for app in ("hermes", "opencode", "muse", "droid", "gemini", "copilot", "qwen", "pi", "grok", "agy"))
        commands.append((blocks, inline))
    assert commands[0] == commands[1]
