"""Exercise role routing through real JSON-lines pipes without starting Codex."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import stage_plan
from core import codex_rpc, guard, ledger, orchctl


# Each CLI call opens a new server. Keep the request log and last turn IDs outside the project.
SERVER = """
import json
import sys
import uuid
from pathlib import Path

log = Path(sys.argv[1])
fault = sys.argv[2]
project = Path(sys.argv[3])
previous = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

def send(**message):
    print(json.dumps(message), flush=True)

def tokens(n):
    # The first turn is cold and each subsequent one reads a longer cached prefix.
    return dict(inputTokens=200*n-100, cachedInputTokens=170*n-160, outputTokens=10*n,
                reasoningOutputTokens=2*n, totalTokens=210*n-100)

def usage(ids, n):
    total = tokens(n)
    prior = tokens(n - 1) if n > 1 else {}
    last = {k: v - prior.get(k, 0) for k, v in total.items()}
    send(method="thread/tokenUsage/updated", params=dict(**ids, tokenUsage=dict(last=last, total=total)))

for line in sys.stdin:
    request = json.loads(line)
    with log.open("a", encoding="utf-8") as file:
        print(json.dumps(request), file=file)
    method = request.get("method")
    if "id" not in request:
        continue
    key = request["id"]
    params = request["params"]
    if method == "initialize":
        send(id=key, result={"userAgent": "fixture"})
    elif method in ("thread/start", "thread/resume"):
        thread = params.get("threadId") or str(uuid.uuid4())
        if method == "thread/resume" and fault in ("missing", "auth"):
            reason = "no rollout found for thread id " + thread if fault == "missing" else "login required"
            send(id=key, error={"code": -32600, "message": reason})
            continue
        if fault == "wrong-id":
            thread = str(uuid.uuid4())
        cwd = str(Path.cwd().parent if fault == "wrong-root" else Path.cwd())
        writing = params["sandbox"] == "workspace-write"
        sandbox = dict(type="readOnly", networkAccess=False)
        if (writing and fault != "read-only") or fault == "writable":
            sandbox.update(type="workspaceWrite", excludeSlashTmp=True, excludeTmpdirEnvVar=True,
                           writableRoots=[str(project)] if fault == "extra-root" else [])
        send(id=key, result=dict(
            thread=dict(id=thread, cwd=cwd, modelProvider="openai", ephemeral=False),
            cwd=cwd, sandbox=sandbox, approvalPolicy="never",
            model="different" if fault == "model" else "fixture-model", modelProvider="openai",
            reasoningEffort="low" if fault == "effort" else params["config"]["model_reasoning_effort"]))
    elif method == "thread/turns/list":
        assert params["itemsView"] == "notLoaded" and params["limit"] == 1
        tail = "external" if fault == "extra-turn" else (log.parent / thread).read_text()
        send(id=key, result={"data": [{"id": tail, "status": "completed"}]})
    elif method == "turn/start":
        if fault == "disconnect":
            break
        turn = str(uuid.uuid4())
        (log.parent / thread).write_text(turn)
        send(id=key, result={"turn": {"id": turn}})
        ids = dict(threadId=thread, turnId=turn)
        n = 1 + sum(m["method"] == "turn/start" and m["params"]["threadId"] == thread for m in previous)
        if writing:
            # One model request for the patch and another for the answer.
            n *= 2
            usage(ids, n - 1)
            target = Path.cwd() / "src.py"
            assert not target.samefile(project / "src.py")
            old = target.read_text().strip()
            new = "value = " + str(1 + int(old.split()[-1]))
            target.write_text(new + "\\n")
            change = dict(path=str(target), kind=dict(type="update"), diff="-" + old + "\\n+" + new)
            if fault == "wrong-patch":
                change["path"] = str(project / "src.py")
            if fault != "missing-patch":
                send(method="item/completed", params=dict(**ids, item=dict(
                    type="fileChange", status="completed", id="patch", changes=[change])))
            if fault == "lost-write":
                break
        send(method="item/completed", params=dict(**ids, item=dict(
            type="agentMessage", phase="final_answer", id="answer", text="Fixture answer")))
        usage(ids, n)
        # Interleaved events must not overwrite this turn's usage or answer.
        send(method="thread/tokenUsage/updated", params=dict(
            threadId=thread, turnId="stale", tokenUsage=dict(last=tokens(9), total=tokens(9))))
        send(method="item/completed", params=dict(
            threadId="other", turnId=turn, item=dict(type="agentMessage", text="unrelated")))
        send(method="turn/completed", params=dict(threadId=thread, turn=dict(id=turn, status="completed")))
    else:
        send(id=key, error=dict(code=-32601, message="Unknown method"))
"""


@pytest.fixture
def client(tmp_path, monkeypatch, capsys):
    project = tmp_path / "sample project"
    project.mkdir()
    monkeypatch.setenv("ORCH_SUITE_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex-home"))
    log = tmp_path / "requests.jsonl"
    which, popen = shutil.which, subprocess.Popen

    def find(name, *args, **kwargs):
        if Path(name).stem == "codex":
            return str(tmp_path / "codex")
        return which(name, *args, **kwargs)

    def launch(cmd, *args, **kwargs):
        if Path(cmd[0]).stem == "codex":
            assert "app-server" in cmd
            cmd = [sys.executable, "-u", "-c", SERVER, str(log), cli.fault, str(project)]
        return popen(cmd, *args, **kwargs)

    def cli(*args, code=0):
        rc = orchctl.main(["--workspace", str(project), *args])
        out = capsys.readouterr()
        assert rc == code, out
        return json.loads(out.out)

    def calls(method):
        if not log.exists():
            return []
        return [r["params"] for r in map(json.loads, log.read_text().splitlines()) if r["method"] == method]

    cli.fault = ""
    monkeypatch.setattr(shutil, "which", find)
    monkeypatch.setattr(subprocess, "Popen", launch)
    cli("init", "--mode", "orch-loop")
    return cli, calls, ledger.load_active_run(project)


def test_two_roles_resume_their_own_threads_and_count_turn_usage_once(client):
    cli, calls, run = client
    check = [sys.executable, "-c", "print('verified')"]
    stage_plan(run, check)
    turns = []
    for phase in ("PLANNING", "EXECUTING", "REVIEWING") * 2:
        if turns:
            cli("phase", "--to", phase)
        turns.append(cli("role", "--prompt", "Check the next step."))
    planner, executor = [r["thread_id"] for r in turns[:2]]
    assert planner != executor
    assert [r["role"] for r in turns] == ["planner", "executor", "planner"] * 2
    assert [r["mode"] for r in turns] == ["start", "start"] + ["resume"] * 4
    assert [r["threadId"] for r in calls("turn/start")] == [planner, executor, planner] * 2
    assert [r["effort"] for r in calls("turn/start")] == ["high", "medium", "high"] * 2
    assert all(r["answer"] == "Fixture answer" for r in turns)
    assert [r["usage"]["input_tokens"] for r in turns] == [100, 100, 200, 200, 200, 200]
    assert len(calls("thread/start")) == 2 and len(calls("thread/resume")) == 4
    for request in calls("thread/start") + calls("thread/resume"):
        assert request["sandbox"] == "read-only" and request["approvalPolicy"] == "never"
    assert run.load()["latest_verification"] is None
    cli("verify", "--", *check)
    cli("close")
    summary = cli("usage", "--run-id", run.run_id)
    assert summary["overall"]["input_tokens"] == 1000
    assert summary["overall"]["output_tokens"] == 60
    assert summary["overall"]["cache_hit_pct"] == 70
    assert summary["by_mode"]["resume"]["cached_input_tokens"] == 680
    assert summary["switched_resume"]["turns"] == 3
    assert summary["switched_resume"]["cached_input_tokens"] == 510
    assert summary["switched_resume"]["cache_hit_pct"] == 85
    assert summary["by_role"]["planner"]["turns"] == 4
    assert summary["by_role"]["executor"]["turns"] == 2


@pytest.mark.parametrize("mode", ["fresh", "rebuild"])
def test_replacing_one_binding_resends_context_only_to_the_new_thread(client, mode):
    cli, calls, run = client
    stage_plan(run)
    reference = run.workspace_root / "reference.txt"
    reference.write_text("unique fixture content")
    request = ("role", "--prompt", "unique question", "--context-file", reference.name)
    planner = cli(*request)
    cli("phase", "--to", "EXECUTING")
    old = cli(*request)
    assert cli(*request)["thread_id"] == old["thread_id"]
    reference.write_text("updated fixture content")
    if mode == "rebuild":
        cli.fault = "missing"
        new = cli(*request)
        cli.fault = ""
    else:
        new = cli(*request, "--fresh")
    assert new["mode"] == mode
    assert new["thread_id"] not in (old["thread_id"], planner["thread_id"])
    assert cli(*request)["thread_id"] == new["thread_id"]
    cli("phase", "--to", "REVIEWING")
    assert cli(*request)["thread_id"] == planner["thread_id"]

    assert len(calls("thread/start")) == 3
    prompts = [r["input"][0]["text"] for r in calls("turn/start")]
    assert ["fixture content" in text for text in prompts] == [True, True, False, True, False, False]
    assert "updated fixture content" in prompts[3]
    stored = (run.run_dir / "roles.json").read_text(encoding="utf-8")
    for text in ("fixture content", "unique question", "Fixture answer"):
        assert text not in stored


@pytest.mark.parametrize("fault", ["wrong-id", "extra-turn", "wrong-root", "writable", "model", "effort", "auth", "disconnect"])
def test_failed_resume_never_replays_prompt_or_starts_another_thread(client, fault):
    cli, calls, _ = client
    cli("role", "--prompt", "Plan.")
    cli.fault = fault
    assert cli("role", "--prompt", "Do this once.", code=1)["error"]
    assert len(calls("thread/start")) == 1
    assert len(calls("thread/resume")) == 1
    assert len(calls("turn/start")) == (2 if fault == "disconnect" else 1)


def test_lost_response_stays_unconfirmed_until_explicit_replacement(client):
    cli, calls, _ = client
    cli.fault = "disconnect"
    cli("role", "--prompt", "Plan once.", code=1)
    cli.fault = ""
    assert "--fresh" in cli("role", "--prompt", "Retry?", code=1)["message"]
    assert len(calls("turn/start")) == 1
    summary = cli("usage")
    assert summary["unconfirmed_roles"] == ["planner"]
    assert summary["overall"]["turns"] == 0
    assert cli("role", "--prompt", "Restart.", "--fresh")["mode"] == "fresh"
    assert cli("usage")["unconfirmed_roles"] == []


def test_phase_change_during_consultation_discards_stale_advice(client, monkeypatch):
    cli, calls, run = client
    stage_plan(run)
    original = codex_rpc.Codex.turn

    def race(self, identity, prompt):
        reply = original(self, identity, prompt)
        run.transition_phase("EXECUTING")
        return reply

    monkeypatch.setattr(codex_rpc.Codex, "turn", race)
    assert "stale" in cli("role", "--prompt", "Plan.", code=1)["message"]
    assert len(calls("turn/start")) == 1
    assert cli("usage", "--details")["turns"] == []
    assert run.load()["phase"] == "EXECUTING"


@pytest.mark.parametrize("phase", ["AWAITING_USER", "HALTED", "COMPLETED", "orch-boost"])
def test_ineligible_run_does_not_create_bindings(client, phase):
    cli, _, run = client
    state = run.load()
    state["active_mode" if phase == "orch-boost" else "phase"] = phase
    run._save(state)
    cli("role", "--prompt", "Plan.", code=1)
    assert not (run.run_dir / "roles.json").exists()


def test_role_cannot_access_history_or_inputs_outside_workspace(client):
    cli, calls, run = client
    assert "run directory" in cli("usage", "--run-id", "../external", code=1)["message"]
    (run.workspace_root.parent / "private.txt").write_text("secret")
    (run.workspace_root / "large.txt").write_bytes(b"x" * (256 * 1024 + 1))
    for name in ("../private.txt", ".orch/active_run.json", "large.txt"):
        cli("role", "--context-file", name, "--prompt", "Plan.", code=1)
    assert not calls("turn/start")


def test_guard_does_not_allow_unrelated_session_to_invoke_a_role(client):
    _, _, run = client
    run.set_session("antigravity:owner")

    def allowed(session, command):
        payload = {"cwd": str(run.workspace_root), "conversationId": session, "toolCall": {
            "name": "run_command", "args": {"CommandLine": "python3 core/orchctl.py " + command}}}
        return guard.process_hook_stdin("antigravity", "PreToolUse", json.dumps(payload))[1].allowed

    assert allowed("owner", "role --prompt Plan")
    assert allowed("other", "usage")
    assert not allowed("other", "role --prompt Plan")


def test_replan_returns_to_planner_and_a_new_run_starts_clean(client):
    cli, calls, run = client
    stage_plan(run)
    first = cli("role", "--prompt", "Plan.")
    run.transition_phase("EXECUTING")
    cli("role", "--prompt", "Consider the patch.")
    run.trigger_replan("scope_drift", reason="Changed scope")
    replanned = cli("role", "--prompt", "Reconsider.")
    assert replanned["thread_id"] == first["thread_id"]
    assert "scope_drift" in calls("turn/start")[-1]["input"][0]["text"]
    assert cli("usage")["switched_resume"]["turns"] == 1
    # A run ID can be supplied again after completion. Never adopt old bindings.
    state = run.load()
    state["phase"] = "COMPLETED"
    run._save(state)
    cli("init", "--mode", "orch-loop", "--run-id", run.run_id)
    assert cli("usage")["overall"]["turns"] == 0
    assert cli("role", "--prompt", "Next run.")["thread_id"] != first["thread_id"]


def test_changed_codex_home_does_not_silently_replace_a_thread(client, monkeypatch):
    cli, calls, run = client
    cli("role", "--prompt", "Plan.")
    monkeypatch.setenv("CODEX_HOME", str(run.workspace_root / "other-home"))
    assert "settings changed" in cli("role", "--prompt", "Plan again.", code=1)["message"]
    assert len(calls("turn/start")) == 1


WRITE = ("role", "--write-file", "src.py", "--prompt", "Increment the value.")
READ = ("role", "--prompt", "Review the change.")


@pytest.fixture
def scoped(client):
    cli, calls, run = client
    target = run.workspace_root / "src.py"
    target.write_text("value = 0\n")
    run.update_scope(allowed_write_paths=[target.name])
    stage_plan(run)
    return cli, calls, run, target


def test_write_executor_resumes_after_review_and_counts_both_requests(scoped):
    cli, calls, run, target = scoped
    cli(*WRITE, code=1)
    assert not calls("turn/start")
    planner = cli(*READ)
    run.transition_phase("EXECUTING")
    first = cli(*WRITE)
    assert target.read_text() == "value = 1\n"
    run.transition_phase("REVIEWING")
    cli(*WRITE, code=1)
    assert cli(*READ)["thread_id"] == planner["thread_id"]
    run.transition_phase("PLANNING")
    run.transition_phase("EXECUTING")
    second = cli(*WRITE)
    assert target.read_text() == "value = 2\n"
    assert first["thread_id"] == second["thread_id"] != planner["thread_id"]
    assert (first["mode"], second["mode"]) == ("start", "resume")
    for turn in (first, second):
        assert turn["access"] == "write" and turn["changed"] is True
        assert turn["patch_events"] == 1 and turn["usage_updates"] == 2
    assert [r["usage"]["input_tokens"] for r in (first, second)] == [300, 400]
    assert [r["sandbox"] for r in calls("thread/start")] == ["read-only", "workspace-write"]
    assert [r["sandbox"] for r in calls("thread/resume")] == ["read-only", "workspace-write"]
    assert len(calls("turn/start")) == 4
    usage = cli("usage")
    assert usage["by_access"]["read"]["input_tokens"] == 300
    assert usage["by_access"]["write"]["input_tokens"] == 700
    assert usage["by_access"]["write"]["cached_input_tokens"] == 520
    assert usage["switched_resume"]["input_tokens"] == 600
    assert usage["switched_resume"]["cache_hit_pct"] == 85
    assert usage["switched_write_resume"]["input_tokens"] == 400
    assert usage["switched_write_resume"]["turns"] == 1


def test_executor_access_changes_require_explicit_new_threads(scoped):
    cli, calls, run, target = scoped
    run.transition_phase("EXECUTING")
    readonly = cli(*READ)
    assert readonly["access"] == "read"
    cli(*WRITE, code=1)
    assert len(calls("turn/start")) == 1 and target.read_text() == "value = 0\n"
    writable = cli(*WRITE, "--fresh")
    cli(*READ, code=1)
    assert len(calls("turn/start")) == 2 and target.read_text() == "value = 1\n"
    reset = cli(*READ, "--fresh")
    assert reset["access"] == "read"
    assert len({t["thread_id"] for t in (readonly, writable, reset)}) == 3


@pytest.mark.parametrize("fault", ["read-only", "extra-root", "extra-turn"])
def test_writable_resume_checks_host_before_submission(scoped, fault):
    cli, calls, run, target = scoped
    run.transition_phase("EXECUTING")
    cli(*WRITE)
    cli.fault = fault
    cli(*WRITE, code=1)
    assert len(calls("turn/start")) == 1
    assert target.read_text() == "value = 1\n"


@pytest.mark.parametrize("fault", ["lost-write", "missing-patch", "wrong-patch"])
def test_unconfirmed_patch_does_not_change_workspace(scoped, fault):
    cli, calls, run, target = scoped
    run.transition_phase("EXECUTING")
    cli.fault = fault
    cli(*WRITE, code=1)
    assert len(calls("turn/start")) == 1
    assert target.read_text() == "value = 0\n"
    if fault == "missing-patch":
        report = cli("usage", "--details")
        assert report["unconfirmed_roles"] == ["executor"]
        assert report["turns"][0]["rejected"] and report["overall"]["input_tokens"] == 300


def test_phase_change_after_patch_discards_the_staged_edit(scoped, monkeypatch):
    cli, _, run, target = scoped
    run.transition_phase("EXECUTING")
    original = codex_rpc.Codex.turn

    def race(self, *args, **kwargs):
        reply = original(self, *args, **kwargs)
        run.transition_phase("REVIEWING")
        return reply

    monkeypatch.setattr(codex_rpc.Codex, "turn", race)
    cli(*WRITE, code=1)
    assert run.load()["phase"] == "REVIEWING"
    assert target.read_text() == "value = 0\n"


def test_compaction_rotates_each_role_once_and_resets_its_usage_baseline(scoped):
    cli, calls, run, target = scoped
    reference, handoff = run.workspace_root / "context.txt", run.workspace_root / "handoff.txt"
    reference.write_text("original reference text")
    handoff.write_text("current checkpoint summary")
    options = ("--compact-after", "2", "--context-file", reference.name, "--handoff-file", handoff.name)
    turns = []
    for step in range(4):
        turns.append(cli(*READ, *options))
        if step:
            run.transition_phase("PLANNING")
        run.transition_phase("EXECUTING")
        turns.append(cli(*WRITE, *options))
        run.transition_phase("REVIEWING")

    assert [row["mode"] for row in turns] == ["start"] * 2 + ["resume"] * 2 + ["compact"] * 2 + ["resume"] * 2
    ids = [row["thread_id"] for row in turns]
    assert ids[:2] == ids[2:4] and ids[4:6] == ids[6:8] and len(set(ids)) == 4
    assert target.read_text() == "value = 4\n"
    assert [row["usage"]["input_tokens"] for row in turns] == [100, 300, 200, 400] * 2
    messages = [turn["input"][0]["text"] for turn in calls("turn/start")]
    assert [i for i, text in enumerate(messages) if "original reference text" in text] == [0, 1]
    assert [i for i, text in enumerate(messages) if "current checkpoint summary" in text] == [4, 5]
    for i in (4, 5):
        assert run.run_id in messages[i] and turns[i]["phase"] in messages[i]
    assert "current checkpoint summary" not in (run.run_dir / "roles.json").read_text(encoding="utf-8")
    report = cli("usage")
    assert report["overall"]["input_tokens"] == 2000
    assert report["by_mode"]["compact"]["input_tokens"] == 400
    assert report["by_mode"]["compact"]["cached_input_tokens"] == 190
    assert report["switched_resume"]["input_tokens"] == 1200
    assert report["switched_resume"]["cache_hit_pct"] == 85


@pytest.mark.parametrize("fault", ["extra-turn", "wrong-id", "auth"])
def test_rotation_cannot_bypass_a_failed_resume(client, fault):
    cli, calls, _ = client
    options = ("--compact-after", "2")
    cli(*READ, *options)
    cli(*READ, *options)
    cli.fault = fault
    cli(*READ, *options, code=1)
    assert len(calls("thread/start")) == 1 and len(calls("turn/start")) == 2


def test_compacted_review_keeps_latest_verification_without_resending_logs(client):
    cli, calls, run = client
    check = [sys.executable, "-c", "print('verbose verification output')"]
    stage_plan(run, check)
    options = ("--compact-after", "2")
    cli(*READ, *options)
    cli(*READ, *options)
    state = run.transition_phase("EXECUTING")
    run.transition_phase("REVIEWING")
    evidence = cli("verify", "--", *check)["evidence"]
    assert cli(*READ, *options)["mode"] == "compact"
    message = calls("turn/start")[-1]["input"][0]["text"]
    assert state["planned_sha256"] in message and state["execution"]["id"] in message
    assert evidence["evidence_id"] in message and "verbose verification output" not in message


@pytest.mark.parametrize("name", [".orch/active_run.json", ".ORCH/active_run.json", "oversize.txt"])
def test_compaction_does_not_forward_ledger_or_oversized_handoffs(client, name):
    cli, calls, run = client
    (run.workspace_root / "oversize.txt").write_bytes(b"x" * (8192 + 1))
    cli(*READ)
    cli(*READ)
    cli(*READ, "--compact-after", "2", "--handoff-file", name, code=1)
    assert len(calls("turn/start")) == 2


def test_pending_executor_hook_is_bound_to_thread_directory_and_patch(scoped, monkeypatch):
    cli, _, run, _ = scoped
    run.set_session("codex:owner")
    run.transition_phase("EXECUTING")
    original = codex_rpc.Codex.turn

    def check(self, identity, message):
        patch = "*** Begin Patch\n*** Update File: src.py\n@@\n-value = 0\n+value = 1\n*** End Patch"
        script = "apply_patch <<'PATCH'\n" + patch + "\nPATCH"
        session = identity["thread_id"]

        def hook(name, tool_input, who=session, event="PreToolUse"):
            payload = {"cwd": str(self.root), "session_id": who, "tool_name": name, "tool_input": tool_input}
            return guard.process_hook_stdin("codex", event, json.dumps(payload))[1].allowed

        assert hook("apply_patch", {"input": patch})
        assert hook("Bash", {"command": script})
        assert not hook("apply_patch", {"input": patch}, "another")
        assert not hook("apply_patch", {"input": patch.replace("src.py", "other.py")})
        assert not hook("apply_patch", {"input": patch, "path": str(run.state_path)})
        assert not hook("apply_patch", {"input": patch, "cwd": str(run.workspace_root)})
        assert not hook("Bash", {"command": script + "\necho forbidden"})
        assert not hook("Bash", {"command": script.replace("'PATCH'", "PATCH")})
        assert not hook("Bash", {"command": "git status"})
        assert hook("apply_patch", {"input": patch}, event="PostToolUse")
        assert hook("", {}, event="Stop")
        assert run.load()["counters"]["execution_steps"] == 0
        return original(self, identity, message)

    monkeypatch.setattr(codex_rpc.Codex, "turn", check)
    cli(*WRITE)
    assert run.load()["counters"]["execution_steps"] == 1
    assert not run.load().get("delegate_sessions")


def test_compaction_marks_a_pre_edit_check_historical(scoped):
    cli, calls, run, _ = scoped
    run.transition_phase("EXECUTING")
    cli("verify", "--", sys.executable, "-c", "print('verified')")
    cli(*WRITE)
    cli(*WRITE, "--compact-after", "1")
    summary = calls("turn/start")[-1]["input"][0]["text"]
    assert '"historical_passed":true' in summary and '"evidence_current":false' in summary
