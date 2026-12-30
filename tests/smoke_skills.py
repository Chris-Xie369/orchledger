"""Check actual instruction injection. A loopback response cannot assess answer quality."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import smoke_claude
from scripts import smoke_codex
from smoke_cross_host import endpoint
from smoke_market import LABEL, MARKET, SKILLS, stage


def probe(app, home):
    claude = app == "claude"
    project, market = home / "project", home / "market"
    project.mkdir()
    stage(market)
    config = home / ".codex"
    config.mkdir()
    env = dict(HOME=str(home), USERPROFILE=str(home), CODEX_HOME=str(config),
               PATH=os.environ["PATH"], CLAUDE_CONFIG_DIR=str(home / ".claude"),
               CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1", ANTHROPIC_API_KEY="local-fixture-only",
               GIT_CONFIG_NOSYSTEM="1", GIT_ALLOW_PROTOCOL="file", NO_PROXY="127.0.0.1",
               HTTPS_PROXY="http://127.0.0.1:1", HTTP_PROXY="http://127.0.0.1:1")

    def run(*cmd):
        result = subprocess.run([app, *cmd], cwd=project, env=env, capture_output=True,
                                stdin=subprocess.DEVNULL, text=True, timeout=60)
        if result.returncode:
            raise RuntimeError(result.stderr[-400:], result.stdout[-400:])
        return result.stdout

    with endpoint(smoke_claude.Fixture if claude else smoke_codex.ScriptedModel) as http:
        http.requests = []
        http.target = project / "unused.txt"
        http.text_only = True
        base = f"http://127.0.0.1:{http.server_port}"
        env["ANTHROPIC_BASE_URL"] = base
        (config / "config.toml").write_text(f'''[features]
remote_plugin = false
[model_providers.fixture]
name = "Fixture"
base_url = "{base}/v1"
wire_api = "responses"
request_max_retries = 0
stream_max_retries = 0
''', encoding="utf-8")
        run("plugin", "marketplace", "add", market)
        run("plugin", "install" if claude else "add", LABEL)
        for skill in SKILLS:
            http.requests.clear()
            http.calls.clear()
            if claude:
                run("-p", f"/orchledger:{skill} Inspect only.", "--no-session-persistence",
                    "--tools", "", "--permission-mode", "dontAsk", "--max-turns", "1",
                    "--model", "claude-sonnet-4-6")
                requests = http.requests
            else:
                run("exec", "--skip-git-repo-check", "--ephemeral", "--sandbox", "read-only",
                    "-c", 'model_provider="fixture"', "-m", smoke_codex.FIXTURE_MODEL,
                    f"$orchledger:{skill} Inspect only.")
                requests = http.calls
            source = (market / "plugins/orchledger/skills" / skill / "SKILL.md").read_text(encoding="utf-8")
            body = source.split("\n---\n", 1)[1].strip()
            assert any(body in text for r in requests for text in strings(r)), (app, skill, len(requests))
            assert not list(project.iterdir()), "unexpected project writes"
            print("PASS:", app, skill, "body reached loopback endpoint", flush=True)
        run("plugin", "uninstall" if claude else "remove", LABEL)
        run("plugin", "marketplace", "remove", MARKET)


def strings(obj):
    if isinstance(obj, dict):
        yield from strings(list(obj.values()))
    elif isinstance(obj, list):
        for item in obj:
            yield from strings(item)
    elif isinstance(obj, str):
        yield obj


if __name__ == "__main__":
    for client in ("claude", "codex"):
        with tempfile.TemporaryDirectory() as tmp:
            probe(client, Path(tmp).resolve())
