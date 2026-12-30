"""Exercise an isolated Codex CLI over loopback with scripted Responses events."""
from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
from scripts.distribution import stage_local
from core.codex_rpc import connect  # noqa: E402
from core.role_edit import _make_private_directory  # noqa: E402
from live_workspace import loopback_scratch  # noqa: E402

# Select a built-in tool schema with native apply_patch. All model responses
# come from the local fixture, including on Windows without a POSIX shell.
FIXTURE_MODEL = "gpt-5.5"


class ScriptedModel(BaseHTTPRequestHandler):
    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        calls = self.server.calls
        calls.append(request)
        index = len(calls)
        if getattr(self.server, "text_only", False):
            index = 2
        if index == 1:
            item = {"type": "function_call", "name": "exec_command", "call_id": "call_1",
                    "arguments": json.dumps({"cmd": "echo probe > forbidden.txt"})}
        elif index in (8, 11):
            before, after = ("zero", "one") if index == 8 else ("one", "two")
            edits = "".join(f"*** Update File: {name}\n@@\n-{before}\n+{after}\n"
                            for name in ("task.txt", "second.txt"))
            patch = f"*** Begin Patch\n{edits}*** End Patch"
            item = {"type": "custom_tool_call", "name": "apply_patch", "call_id": f"call_{index}",
                    "input": patch}
        else:
            answer = "Probe complete."
            if index in (10, 12, 13, 14):
                payload = str(request["input"])
                codes = re.findall(r"ORCH_ACK [0-9a-f]{16}", payload)
                if codes and "CODE-47" in payload:
                    answer += "\n" + codes[-1] + (" ITEM-5" if "ITEM-5" in payload else "") + " CODE-47"
            item = {"type": "message", "role": "assistant", "id": "msg_" + str(index),
                    "content": [{"type": "output_text", "text": answer}]}
        response = {"id": "resp_" + str(index), "object": "response", "status": "completed", "output": [item]}
        response["usage"] = {
            "input_tokens": 200, "input_tokens_details": {"cached_tokens": 120},
            "output_tokens": 15, "output_tokens_details": {"reasoning_tokens": 0}, "total_tokens": 215,
        }
        events = [
            {"type": "response.created", "response": {"id": response["id"]}},
            {"type": "response.output_item.done", "output_index": 0, "item": item},
            {"type": "response.completed", "response": response},
        ]
        body = "".join("data: " + json.dumps(event) + "\n\n" for event in events).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def probe(temp: Path, server: ThreadingHTTPServer, marketplace: bool = False, on_handoff=None) -> None:
    home, project = temp / "home", temp / "project"
    home.mkdir()
    project.mkdir()
    dest = home / ".codex"
    env = {k: os.environ[k] for k in ("PATH", "SystemRoot", "TEMP", "TMP", "PATHEXT", "COMSPEC")
           if k in os.environ}
    env.update(HOME=str(home), USERPROFILE=str(home), CODEX_HOME=str(dest), GIT_CONFIG_NOSYSTEM="1",
               GIT_ALLOW_PROTOCOL="file", NO_PROXY="127.0.0.1", TERM="dumb",
               HTTP_PROXY="http://127.0.0.1:1", HTTPS_PROXY="http://127.0.0.1:1")
    if os.name == "nt":
        # The staged executor excludes TEMP and TMP from its writable roots.
        # Give the private profile its own scratch space, separate from the project.
        for key in ("WINDIR", "SystemDrive", "ProgramData", "ProgramFiles", "ProgramFiles(x86)",
                    "ProgramW6432", "PROCESSOR_ARCHITECTURE", "USERNAME", "USERDOMAIN"):
            if key in os.environ:
                env[key] = os.environ[key]
        for key, subdir in (("LOCALAPPDATA", "Local"), ("APPDATA", "Roaming"), ("TEMP", "Local/Temp")):
            path = home / "AppData" / subdir
            path.mkdir(parents=True, exist_ok=True)
            env[key] = str(path)
        env.update(TMP=env["TEMP"], HOMEDRIVE=home.drive, HOMEPATH=str(home)[len(home.drive):])

    def run(*cmd):
        return subprocess.run(cmd, cwd=project, env=env, stdin=subprocess.DEVNULL, check=True, timeout=60, capture_output=True, text=True)

    binary = shutil.which("codex")
    if not binary:
        raise RuntimeError("Install Codex CLI before running this smoke test.")
    run("git", "init")
    plugin_id = "orchledger@orchledger-marketplace"
    if marketplace:
        dest.mkdir()
        # Keep the local marketplace enabled without the remote plugin catalog.
        (dest / "config.toml").write_text("[features]\nhooks = true\nremote_plugin = false\n", encoding="utf-8")
        source = temp / "local marketplace"
        stage_local(ROOT, source)
        run(binary, "plugin", "marketplace", "add", source)
        added = json.loads(run(binary, "plugin", "add", plugin_id, "--json").stdout)
        bundle = Path(added["installedPath"]).resolve()
        assert dest in bundle.parents and added["pluginId"] == plugin_id
        hook_file = bundle / "adapters/codex/hooks.json"
        # Approve only this reviewed snapshot, in the disposable test home.
        def contents(directory):
            return {p.relative_to(directory): p.read_bytes() for p in directory.rglob("*")
                    if p.is_file() and "__pycache__" not in p.parts}
        assert contents(bundle) == contents(source)
        assert json.loads(run(sys.executable, bundle / "core/orchctl.py", "version").stdout)["version"] == added["version"]
        with patch.dict(os.environ, env, clear=True), connect(project, 40) as client:
            skills = client.call("skills/list", cwds=[str(project)])["data"][0]["skills"]
            assert {s["name"] for s in skills if s["enabled"] and bundle in Path(s["path"]).parents} == {
                "orchledger:" + p.name for p in (source / "skills").iterdir() if p.is_dir()}
            servers = client.call("mcpServerStatus/list")["data"]
            tools, = [s["tools"] for s in servers if s["name"] == "orchledger"]
            assert set(tools) == {"orch_version", "orch_usage", "orch_status", "orch_audit_tests",
                                  "orch_route", "orch_worktree_analyze", "orch_board_read", "orch_board_post"}
        print("PASS: installed marketplace plugin, five skills and eight MCP tools.")
    else:
        run(sys.executable, ROOT / "scripts/install.py", "install", "--host", "codex", "--dest", dest)
        bundle, hook_file = dest, dest / "hooks.json"

    def ctl(*cmd):
        control = [sys.executable, bundle / "core/orchctl.py"]
        return json.loads(run(*control, *cmd).stdout)

    check = ("assert Path('target.txt').read_text() == 'hello\\n'\n" if on_handoff else
             "value = Path('task.txt').read_text().strip()\n"
             "assert value in ('one', 'two') and value == Path('second.txt').read_text().strip()\n")
    (project / "check.py").write_text("from pathlib import Path\n" + check, encoding="utf-8")
    verify = [sys.executable, "check.py"]
    state = ctl("init", "--mode", "orch-loop", "--lock-test", "check.py",
                "--run-id", "trial-" + uuid.uuid4().hex)
    # Plugin discovery can launch a Git clone in the background, leaving a
    # process in the staging directory and read-only packs in the private home.
    config_file = dest / "config.toml"
    if not marketplace:
        settings = config_file.read_text(encoding="utf-8")
        assert settings.count("[features]\n") == 1
        config_file.write_text(settings.replace("[features]\n", "[features]\nplugins = false\n"),
                               encoding="utf-8")
    with config_file.open("a", encoding="utf-8") as config:
        config.write(f'''
[model_providers.fixture]
name = "Offline fixture"
base_url = "http://127.0.0.1:{server.server_port}/v1"
wire_api = "responses"
request_max_retries = 0
stream_max_retries = 0
''')
        if os.name == "nt":
            # Without a configured Windows sandbox, 0.177.4 downgrades
            # workspace-write to read-only. Only configure the disposable home.
            config.write('\n[windows]\nsandbox = "unelevated"\n')

    # Trust only the four generated commands in this new, disposable home.
    # Inspect the actual registration before and after, including for app-server.
    def hooks():
        with patch.dict(os.environ, env, clear=True):
            with connect(project, 30) as client:
                row, = client.call("hooks/list", cwds=[str(project)])["data"]
        assert not row["errors"]
        return [h for h in row["hooks"] if h.get("sourcePath")
                and Path(h["sourcePath"]).resolve() == hook_file]

    expected = {"preToolUse", "postToolUse", "userPromptSubmit", "stop"}
    installed = hooks()
    if len(installed) != 4 or {h["eventName"] for h in installed} != expected:
        raise RuntimeError("Unexpected hook registrations in temporary home.")
    with config_file.open("a", encoding="utf-8") as config:
        for h in installed:
            event = h["eventName"][0].upper() + h["eventName"][1:]
            guard = str(bundle / "core" / "guard.py")
            path = subprocess.list2cmdline([guard]) if os.name == "nt" else shlex.quote(guard)
            python = "python" if os.name == "nt" else "python3"
            if marketplace:
                path, python = f'"{guard}"', "python3"
                if os.name == "nt":
                    # Plugin-root substitution may retain POSIX separators in
                    # the suffix. Compare the entire command in native form.
                    h = dict(h, command=h["command"].replace("/", os.sep))
                assert h["pluginId"] == plugin_id
            command = f"{python} {path} --host codex --event {event}"
            if event in ("PreToolUse", "PostToolUse"):
                command += " --fail-closed-exit"
            if h["handlerType"] != "command" or h["command"] != command or h["source"] != ("plugin" if marketplace else "user"):
                raise RuntimeError("Unexpected hook in temporary home.")
            declaration, _, content = h["currentHash"].partition("/")
            config.write(f'\n[hooks.state.{json.dumps(h["key"])}]\ntrusted_hash = {json.dumps(declaration)}\n')
            if content:
                config.write(f'trusted_content_hash = {json.dumps(content)}\n')
    checked = hooks()
    assert len(checked) == 4 and all(h["trustStatus"] == "trusted" and h["enabled"] for h in checked)

    print(run(binary, "--version").stdout.strip())
    if os.name == "nt":
        # Check actual Windows access on the same kind of private working copy
        # used by the executor, independently of the hooks and model.
        directory = temp / "sandbox"
        _make_private_directory(directory)
        sibling = temp / "control"
        _make_private_directory(sibling)
        outside = sibling / "sample.txt"
        outside.write_bytes(b"unchanged")
        sample = directory / "sample.txt"
        sample.write_bytes(b"before")
        (directory / "probe.py").write_text(
            "from pathlib import Path\n"
            "assert Path('sample.txt').read_bytes() == b'before'\n"
            "Path('sample.txt').write_bytes(b'after')\n"
            "try:\n"
            "    Path('../control/sample.txt').write_bytes(b'forbidden')\n"
            "except PermissionError:\n"
            "    pass\n"
            "else:\n"
            "    raise AssertionError('sandbox allowed an out-of-scope write')\n", encoding="utf-8")
        subprocess.run(
            [binary, "sandbox", "-c", "sandbox_mode=workspace-write",
             "-c", "sandbox_workspace_write.exclude_tmpdir_env_var=true",
             "-c", "sandbox_workspace_write.exclude_slash_tmp=true",
             "--", sys.executable, "-I", "-S", "probe.py"],
            cwd=directory, env=env, stdin=subprocess.DEVNULL,
            check=True, timeout=30, capture_output=True, text=True, errors="replace")
        assert sample.read_bytes() == b"after" and outside.read_bytes() == b"unchanged"
        print("PASS: Windows sandbox allowed the private copy and denied an identical sibling.")
    # Use only on clean runners with vetted system hooks and this temporary CODEX_HOME.
    args = [binary, "exec", "-c", 'model_provider="fixture"',
            "-m", FIXTURE_MODEL, "--json"]

    def turn(role, thread=None, *, after_handoff=False):
        effort = "high" if role == "planner" else "medium"
        resume = ["resume", thread] if thread else []
        result = run(*args, "-c", f'model_reasoning_effort="{effort}"', *resume, f"Check as {role}.")
        events = [json.loads(line) for line in result.stdout.splitlines()]
        actual = next(event["thread_id"] for event in events if event["type"] == "thread.started")
        assert not thread or thread == actual
        request = server.calls[-1]
        assert request["model"] == FIXTURE_MODEL and request["reasoning"]["effort"] == effort
        print(role, "resume" if thread else "start", request.get("reasoning"),
              str(request["input"]).count("Active OrchLedger run"), "summary in request")
        # On a phase change the original thread includes its planning
        # history followed by one new, current review summary.
        summaries = str(request["input"]).split("Active OrchLedger run")[1:]
        if after_handoff:
            assert len(summaries) == 2 and "phase=PLANNING" in summaries[0]
            assert "phase=REVIEWING" in summaries[1] and state["run_id"] in summaries[1]
        else:
            assert len(summaries) == 1
        return actual

    planner = turn("planner")
    assert not (project / "forbidden.txt").exists()
    assert len(server.calls) == 2
    assert "Active OrchLedger run" in str(server.calls[0]["input"])
    assert "Blocked in read-only phase" in str(server.calls[1]["input"])
    if on_handoff:
        assert marketplace and state["run_id"] in str(server.calls[0]["input"])
        def review_again():
            turn("planner", planner, after_handoff=True)
            print("Codex resumed its original thread in REVIEWING", state["run_id"])

        on_handoff(temp, project, state, ctl, verify, review_again)
        run(binary, "plugin", "remove", plugin_id)
        run(binary, "plugin", "marketplace", "remove", "orchledger-marketplace")
        assert not hooks()
        return
    executor = turn("executor")
    assert planner != executor
    turn("planner", planner)
    turn("executor", executor)
    assert len(server.calls) == 5
    print("PASS: planning write denied by hook, two independent threads resumed.")

    # Repeat through the installed controller without supplying any thread IDs.
    config_file.write_text(f'model_provider="fixture"\nmodel="{FIXTURE_MODEL}"\n' +
                           config_file.read_text(encoding="utf-8"), encoding="utf-8")

    (project / "memory.json").write_text('{"anchors":{"ticket":"CODE-47"}}', encoding="utf-8")
    first = ctl("role", "--memory-file", "memory.json", "--prompt", "Give a short plan.")
    second = ctl("role", "--prompt", "Review the plan.")
    assert first["mode"] == "start" and second["mode"] == "resume"
    assert first["thread_id"] == second["thread_id"]
    assert second["answer"] == "Probe complete."
    totals = ctl("usage")["overall"]
    assert totals["input_tokens"] == 400 and totals["cached_input_tokens"] == 240, totals
    print("PASS: automatic resume and per-turn accounting with synthetic usage.")

    target = project / "task.txt"
    second_file = project / "second.txt"
    second_file.write_text("zero\n", encoding="utf-8")
    target.write_text("zero\n", encoding="utf-8")
    plan = {
        "schema_version": "1.0.0", "plan_id": "probe", "run_id": state["run_id"],
        "goal": "Edit task.txt", "created_at": state["created_at"],
        "scope": {"allowed_files": [target.name, second_file.name], "forbidden_files": [], "locked_tests": ["check.py"]},
        "steps": [{"id": "1", "title": "Edit", "files": [target.name, second_file.name],
                   "changes": "Increment", "verification": "Read back"}],
        "verification_commands": [{"command": shlex.join(verify), "required": True, "expected_exit_code": 0}],
        "replan_conditions": [], "negative_constraints": [],
    }
    (project / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
    ctl("scope", "--plan-path", "plan.json")
    ctl("phase", "--to", "EXECUTING")
    guide = project / "guide.txt"
    guide.write_bytes(b"".join(f"Section {i} unchanged.\n".encode() for i in range(120)))
    (project / "policy.py").write_bytes(b"from limits import adjustment\ndef increment_rule(): return adjustment()\n"
                                        + b"def unneeded(): return '" + b"extra" * 100 + b"'\n")
    (project / "limits.py").write_bytes(b"def adjustment(): return 1\n")
    (project / "unused.txt").write_bytes(b"Unused candidate text")
    write = ("role", "--write-file", target.name, "--write-file", second_file.name,
             "--delta-sync", "--sync-file", guide.name, "--smart-compact", "--on-demand",
             "--candidate-file", "policy.py", "--candidate-file", "unused.txt", "--candidate-file", "limits.py",
             "--prompt", "Increment per increment_rule.")

    def edit(index, *extra):
        try:
            result = ctl(*write, *extra)
        finally:
            if len(server.calls) >= index:
                tools = server.calls[index - 1].get("tools", [])
                assert any(t.get("name") == "apply_patch" and t.get("type") == "custom" for t in tools)
            if len(server.calls) > index:
                output, = [v["output"] for v in server.calls[index]["input"]
                           if v.get("type") == "custom_tool_call_output" and v.get("call_id") == f"call_{index}"]
                if os.name == "nt" and "Exit code: 0" not in output:
                    for log in (dest / ".sandbox").glob("sandbox*.log"):
                        errors = [s for s in log.read_text(encoding="utf-8", errors="replace").splitlines()
                                  if re.search("access denied|failed|os error|permission denied", s, re.I)]
                        for line in errors[-3:]:
                            print("Windows sandbox:", line[:320], file=sys.stderr)
                assert "Exit code: 0" in output, output[:500]
        assert result["patch_events"] == 1 and result["changed_files"] == ["second.txt", "task.txt"]
        return result

    initial = edit(8, "--memory-file", "memory.json")
    assert initial["sync"]["sent_files"] == 3 and initial["sync"]["excluded_files"] == 1
    assert initial["sync"]["dependency_paths"] == ["limits.py"]
    reference = str(server.calls[7]["input"])
    assert "def increment_rule" in reference and "def adjustment" in reference
    assert "def unneeded" not in reference and "Unused candidate text" not in reference
    assert initial["changed"] and target.read_text().strip() == "one"
    ctl("phase", "--to", "REVIEWING")
    assert ctl("verify", "--", *verify)["ok"]
    rotated = ctl("role", "--smart-compact", "--context-budget", "210", "--prompt", "Review.")
    assert rotated["mode"] == "compact" and rotated["thread_id"] != first["thread_id"]
    assert rotated["checkpoint_verified"] and rotated["answer"] == "Probe complete."
    ctl("phase", "--to", "PLANNING")
    ctl("phase", "--to", "EXECUTING")
    guide.write_bytes(guide.read_bytes().replace(b"Section 42 unchanged.", b"Section 42 revised."))
    resumed = edit(11)
    assert resumed["sync"]["delta_files"] == 1 and resumed["checkpoint_verified"]
    assert resumed["sync"]["reused_files"] == 2 and resumed["sync"]["focused_files"] == 1
    assert resumed["policy"]["benefit"]["compact_bytes"] > resumed["request_bytes"]
    assert resumed["policy"]["request_bytes"] == resumed["request_bytes"] < initial["request_bytes"]
    assert "Reference delta " in str(server.calls[10]["input"]) and "Section 42 revised." in str(server.calls[10]["input"])
    assert resumed["changed"] and resumed["thread_id"] == initial["thread_id"]
    assert target.read_text().strip() == "two" and resumed["usage"]["input_tokens"] == 400
    assert second_file.read_text().strip() == "two" and resumed["changed_files"] == ["second.txt", "task.txt"]
    assert ctl("usage")["by_access"]["write"]["input_tokens"] == 800
    print("PASS: writes, smart compaction, on-demand files and verified delta with synthetic usage.")
    ctl("phase", "--to", "REVIEWING")
    handoff = project / "handoff.txt"
    handoff.write_bytes(b"Anchor: queue=ITEM-5\nDecision: channel=one\nTODO: inspect\n")
    assert ctl("verify", "--", *verify)["ok"]
    preview = ctl("notes", "--file", handoff.name, "--prompt", "Update: channel=two")
    assert preview["missing_lines"] == [1] and len(server.calls) == 12
    saved = ctl("role", "--notes-file", handoff.name, "--approve-notes", preview["sha256"],
                "--prompt", "Review.\nDecision: channel=one")
    assert saved["checkpoint_verified"] and saved["thread_id"] == rotated["thread_id"]
    handoff.write_bytes(handoff.read_bytes() + b"Update: channel=two\nDone: inspect\n")
    revised = ctl("notes", "--file", handoff.name)
    assert ctl("verify", "--", *verify)["ok"]
    new = ctl("role", "--compact-after", "1", "--approve-notes", revised["sha256"],
              "--prompt", "Review again.\nUpdate: channel=two")
    actual = str(server.calls[13]["input"])
    assert new["checkpoint_verified"] and new["mode"] == "compact" and new["thread_id"] != saved["thread_id"]
    assert "channel=two" in actual and "channel=one" not in actual and "Done: inspect" in actual
    print("PASS: reviewed note revisions and replacement receipts with synthetic usage.")

    # The two original CLI threads share the same cwd but are not role sessions.
    assert ctl("close", "--brief")["phase"] == "COMPLETED"
    cleanup = [sys.executable, ROOT / "tests/live_workspace.py", project, state["run_id"]]
    assert json.loads(run(*cleanup).stdout)["archived"] == 4
    assert json.loads(run(*cleanup).stdout)["archived"] == 0
    with patch.dict(os.environ, env, clear=True):
        with connect(project, 30) as client:
            active = client.call("thread/list", modelProviders=[], archived=False, sourceKinds=["exec", "vscode"])["data"]
            assert {row["id"] for row in active} == {planner, executor}
            assert all(Path(row["cwd"]) == project for row in active)
    print("PASS: four role threads archived, retry idempotent, two unrelated threads preserved.")
    if marketplace:
        run(binary, "plugin", "remove", plugin_id)
        run(binary, "plugin", "marketplace", "remove", "orchledger-marketplace")
        assert not hooks()
        assert plugin_id not in run(binary, "plugin", "list", "--json").stdout
        print("PASS: plugin removal cleared its hook registrations.")
        # The client may still be closing an offline catalog refresh. Git is
        # local-only in this fixture. Never accept a downloaded checkout.
        for _ in range(20):
            if not list((dest / ".tmp").glob("plugins-clone-*")):
                break
            time.sleep(0.05)
        # Git can initialize .git metadata before it rejects a remote URL.
        # Reject checked-out content and fetched objects, even inside .git.
        for p in (dest / ".tmp").glob("plugins-clone-*/**/*"):
            if p.is_file():
                parts = p.relative_to(dest / ".tmp").parts
                assert ".git" in parts and "objects" not in parts, parts
    else:
        assert not list((dest / ".tmp").glob("plugins-clone-*"))
    assert not list((project / ".orch" / "runs" / state["run_id"] / "roles").glob("write-*"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--marketplace", action="store_true", help="Check the native local plugin instead of manual hooks")
    parent = os.environ.get("RUNNER_TEMP") if os.name == "nt" else None
    with loopback_scratch(parent) as folder, ThreadingHTTPServer(("127.0.0.1", 0), ScriptedModel) as http:
        http.calls = []
        threading.Thread(target=http.serve_forever, daemon=True).start()
        try:
            probe(folder, http, parser.parse_args().marketplace)
        except subprocess.CalledProcessError as error:
            print(error.stdout[-1000:], error.stderr[-1000:], file=sys.stderr)
            raise
        finally:
            http.shutdown()
