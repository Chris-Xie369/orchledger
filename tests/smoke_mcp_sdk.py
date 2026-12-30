"""Call each tool via the official Python MCP SDK 2.3.0 on a reviewed desktop archive."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def probe(root, legacy):
    bundle = root / "installed extension"
    manifest = json.loads((bundle / "manifest.json").read_bytes())
    cfg = manifest["server"]["mcp_config"]
    project = root / ("legacy" if legacy else "modern")
    project.mkdir()
    env = dict(HOME=str(root), USERPROFILE=str(root), PATH=os.environ["PATH"],
               ORCHLEDGER_CONFIG_HOME=str(root / "settings"), PYTHONDONTWRITEBYTECODE="1")
    if os.name == "nt":
        for key in ("SystemRoot", "WINDIR", "TEMP", "TMP"):
            if key in os.environ:
                env[key] = os.environ[key]
    (project / "test_math.py").write_text("assert 1 + 1 == 2\n", encoding="utf-8")
    (project / "probe.py").write_text("import test_math\n", encoding="utf-8")
    command = cfg.get("platform_overrides", {}).get(sys.platform, {}).get("command", cfg["command"])
    command = command.replace("${__dirname}", str(bundle))
    if manifest["server"]["type"] == "binary":
        assert Path(command).parent == bundle
        Path(command).chmod(0o755)
        control = [command]
        env["PATH"] = str(root / "empty-path")
    else:
        control = [command, bundle / "core/orchctl.py"]
    run = json.loads(subprocess.check_output([*control, "init", "--mode",
                     "orch-loop", "--lock-test", "test_math.py"], cwd=project, env=env))
    params = StdioServerParameters(command=command, cwd=root, env=env,
                                  args=[arg.replace("${__dirname}", str(bundle)) for arg in cfg["args"]])
    async with stdio_client(params) as pipes, ClientSession(*pipes, read_timeout_seconds=15) as client:
        negotiated = await client.initialize() if legacy else await client.discover()
        if legacy:
            assert negotiated.protocol_version == "2025-11-25"
        else:
            assert "2026-07-28" in negotiated.supported_versions
        tools = {t.name for t in (await client.list_tools()).tools}
        assert len(tools) == 8 and tools == {t["name"] for t in manifest["tools"]}

        async def call(name, **kw):
            reply = await client.call_tool(name, arguments=kw)
            assert not reply.is_error, reply
            tools.remove(name)
            return json.loads(reply.content[0].text)

        ws = str(project)
        info = await call("orch_version")
        assert info["version"] == manifest["version"] and info["name"] == "orchledger"
        assert (await call("orch_route", prompt="Debug flaky race condition"))["target"] == "orch-boost"
        assert (await call("orch_status", workspace=ws))["phase"] == "PLANNING"
        assert (await call("orch_usage", workspace=ws))["run_id"] == run["run_id"]
        assert (await call("orch_audit_tests", workspace=ws))["ok"]
        graph = await call("orch_worktree_analyze", workspace=ws, files=["probe.py", "test_math.py"])
        assert graph["edges"]["probe.py"] == ["test_math.py"], graph
        db = str(project / "board.sqlite")
        await call("orch_board_post", db_path=db, sender="qa", body="@all ready")
        assert (await call("orch_board_read", db_path=db))["messages"][0]["body"] == "@all ready"
        assert not tools
        print("PASS: all eight tools via", "initialize" if legacy else "server/discover")


async def main(archive):
    with tempfile.TemporaryDirectory(prefix="orchledger-mcp-") as tmp:
        root = Path(tmp).resolve()
        with zipfile.ZipFile(archive) as package:
            package.extractall(root / "installed extension")
        await probe(root, False)
        await probe(root, True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path, help="A locally built, trusted .mcpb archive")
    options = parser.parse_args()
    if not __debug__:
        parser.error("Enable assertions to run the checks.")
    asyncio.run(main(options.bundle))
