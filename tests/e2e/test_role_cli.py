"""Exercise role routing through real JSON-lines pipes without starting Codex."""
import hashlib
import json
import sys

import pytest

from conftest import stage_plan
from core import codex_rpc, guard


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


def test_archive_is_distinct_from_missing_and_keeps_the_previous_binding(client):
    cli, calls, _ = client
    first = cli(*READ)
    for fault in ("archived", "other-archived"):
        cli.fault = fault
        error = cli(*READ, "--compact-after", "1", code=1)["message"]
        assert ("archived" in error) == (fault == "archived")
        assert first["thread_id"] not in error
        assert len(calls("turn/start")) == len(calls("thread/start")) == 1
        assert not calls("thread/unarchive")
    cli.fault = ""
    assert cli(*READ)["thread_id"] == first["thread_id"]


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


@pytest.mark.parametrize("options", [
    ("--context-budget", "1000"), ("--smart-compact", "--context-budget", "0"),
    ("--smart-compact", "--context-budget", "-1"),
])
def test_incompatible_context_budget_fails_before_call(client, options):
    cli, calls, _ = client
    cli(*READ, *options, code=1)
    assert not calls("turn/start")


def test_smart_compaction_projects_growth_after_two_complete_turns(client):
    cli, _, _ = client
    options = ("--smart-compact", "--context-budget", "375")
    first, second, third = [cli(*READ, *options) for _ in range(3)]
    assert [r["mode"] for r in (first, second, third)] == ["start", "resume", "resume"]
    assert second["policy"]["reason"] == "warmup"
    assert (first["context_tokens"], second["context_tokens"]) == (110, 210)
    policy = third["policy"]
    assert policy["reason"] == "insufficient_samples" and policy["cache_hit_pct"] == 85
    assert policy["budget"] == 375 and policy["context_window"] == 4096
    assert policy["context_tokens"] == 210 and policy["projected_tokens"] == 310
    assert "checkpoint_verified" not in third and third["answer"] == "Fixture answer"


def test_smart_writes_use_final_request_and_avoid_repeated_cold_starts(scoped):
    cli, _, run, target = scoped
    run.transition_phase("EXECUTING")
    options = ("--smart-compact", "--context-budget", "300")
    first, second, third = [cli(*WRITE, *options) for _ in range(3)]
    # Each write has two requests. The second write uses 420 tokens across both,
    # yet only its final 210-token request contributes to the next pressure check.
    assert second["usage"]["total_tokens"] == 420 and second["context_tokens"] == 210
    assert first["thread_id"] == second["thread_id"] == third["thread_id"]
    assert third["policy"]["reason"] == "keep"
    low = ("--smart-compact", "--context-budget", "210")
    rotated, warm, steady = [cli(*WRITE, *low) for _ in range(3)]
    assert rotated["policy"]["reason"] == "hard_limit" and rotated["checkpoint_verified"]
    assert first["thread_id"] != rotated["thread_id"] == warm["thread_id"] == steady["thread_id"]
    assert warm["policy"]["reason"] == "warmup" and steady["policy"]["reason"] == "small_gain"
    assert target.read_text() == "value = 6\n"


def _memory(root, name="planner", code="CEDAR-872"):
    path = root / (name + ".json")
    facts = {"requirements": [name + " requirement"], "decisions": [name + " decision"],
             "pending": [name + " follow-up"], "anchors": {"design": code, "audit": "MAPLE-21"}}
    path.write_text(json.dumps(facts), encoding="utf-8")
    return path


def test_role_memory_is_pinned_separately_and_reloaded_only_for_rotation(scoped):
    cli, calls, run, _ = scoped
    reference = run.workspace_root / "context.txt"
    reference.write_text("entire baseline snapshot")
    notes = [_memory(run.workspace_root), _memory(run.workspace_root, "executor", "OAK-405")]
    options = ("--context-file", reference.name, "--smart-compact", "--context-budget", "210")
    rows = []
    for step in range(3):
        for i, request in enumerate((READ, WRITE)):
            if i:
                if step:
                    run.transition_phase("PLANNING")
                run.transition_phase("EXECUTING")
            pin = ("--memory-file", notes[i].name) if not step else ()
            rows.append(cli(*request, *options, *pin))
        run.transition_phase("REVIEWING")

    assert [r["mode"] for r in rows] == ["start"] * 2 + ["resume"] * 2 + ["compact"] * 2
    messages = [r["input"][0]["text"] for r in calls("turn/start")]
    assert [i for i, msg in enumerate(messages) if "entire baseline snapshot" in msg] == [0, 1]
    history = (run.run_dir / "roles.json").read_text(encoding="utf-8")
    for i, path in enumerate(notes):
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        assert all(r["memory_sha256"] == digest for r in rows[i::2])
        facts = json.loads(path.read_text())
        for value in facts["requirements"] + facts["decisions"] + facts["pending"] + [facts["anchors"]["design"]]:
            assert [j for j, msg in enumerate(messages) if value in msg] == [i, i + 4]
            assert value not in history
        assert rows[i + 4]["checkpoint_verified"] and rows[i + 4]["answer"] == "Fixture answer"
        assert "Exercise a planned run" in messages[i + 4] and "Implement" in messages[i + 4]


@pytest.mark.parametrize("invalid", [
    b"not JSON", b"\xff", b"{}", b'{"requirements":[""]}', b'{"decisions":"x"}', b'{"pending":[1]}',
    b'{"extra":["x"]}', b'{"anchors":{"design":"A","design":"B"}}', b'{"anchors":{"key":"two words"}}',
    b'{"anchors":{"bad key":"A"}}', b'{"anchors":{"x":false}}',
    json.dumps({"anchors": {"x": "A" * 65}}).encode(),
    json.dumps({"anchors": {str(n): "A" for n in range(9)}}).encode(),
    json.dumps({"requirements": ["A" * 8192]}).encode(),
])
def test_invalid_role_memory_is_never_submitted(client, invalid):
    cli, calls, run = client
    memory = run.workspace_root / "invalid.json"
    memory.write_bytes(invalid)
    cli(*READ, "--memory-file", memory.name, code=1)
    assert not calls("turn/start")


@pytest.mark.parametrize("mutation", ["missing", "changed", "symlink"])
def test_pinned_memory_is_checked_before_resume_and_can_be_explicitly_replaced(client, mutation):
    cli, calls, run = client
    path = _memory(run.workspace_root)
    first = cli(*READ, "--memory-file", path.name)
    replacement = _memory(run.workspace_root, "revision", "PINE-12")
    if mutation == "changed":
        path.write_bytes(replacement.read_bytes())
    elif mutation == "missing":
        path.unlink()
    else:
        # Keep identical bytes so only the path's new link status changes.
        copy = path.rename(path.with_name("copy.json"))
        try:
            path.symlink_to(copy)
        except OSError:
            pytest.skip("Symlinks unavailable on this runner")
    cli(*READ, code=1)
    cli(*READ, "--memory-file", replacement.name, code=1)
    assert len(calls("turn/start")) == 1
    new = cli(*READ, "--fresh", "--memory-file", replacement.name)
    assert new["thread_id"] != first["thread_id"] and new["memory_sha256"] != first["memory_sha256"]


@pytest.mark.parametrize("name", ["src.py", "SRC.PY"])
def test_execution_cannot_edit_its_own_memory_even_through_case_alias(scoped, name):
    cli, calls, run, target = scoped
    target.write_bytes(_memory(run.workspace_root).read_bytes())
    run.transition_phase("EXECUTING")
    cli(*WRITE, "--memory-file", name, code=1)
    assert not calls("turn/start")


def test_execution_cannot_edit_planner_memory(scoped):
    cli, calls, run, target = scoped
    target.write_bytes(_memory(run.workspace_root).read_bytes())
    cli(*READ, "--memory-file", target.name)
    run.transition_phase("EXECUTING")
    cli(*WRITE, code=1)
    assert len(calls("turn/start")) == 1


@pytest.mark.parametrize("fault", ["no-receipt", "bad-receipt", "bad-anchor", "memory-change"])
def test_unverified_compact_write_is_charged_but_not_applied(scoped, monkeypatch, fault):
    cli, calls, run, target = scoped
    run.transition_phase("EXECUTING")
    path = _memory(run.workspace_root, "executor")
    cli(*WRITE, "--memory-file", path.name)
    assert target.read_text() == "value = 1\n"
    cli.fault = fault
    if fault == "memory-change":
        original = codex_rpc.Codex.turn

        def race(self, identity, message):
            reply = original(self, identity, message)
            path.write_text('{"pending":["changed during execution"]}')
            return reply

        monkeypatch.setattr(codex_rpc.Codex, "turn", race)
    cli(*WRITE, "--compact-after", "1", code=1)
    assert target.read_text() == "value = 1\n"
    assert run.load()["counters"]["execution_steps"] == 1
    report = cli("usage", "--details")
    assert report["overall"]["total_tokens"] == 640 and report["unconfirmed_roles"] == ["executor"]
    rejected = report["turns"][-1]
    assert rejected["mode"] == "compact" and rejected["rejected"] and not rejected["changed"]
    assert rejected["patch_events"] == 1 and rejected["usage"]["total_tokens"] == 320
    if fault != "memory-change":
        assert rejected["checkpoint_verified"] is False
    cli(*WRITE, code=1)
    assert len(calls("turn/start")) == 2


def test_sync_files_follow_confirmed_content_and_forget_omitted_references(client):
    cli, calls, run = client
    a, b = run.workspace_root / "a.txt", run.workspace_root / "b.txt"
    a.write_bytes(b"first snapshot")
    b.write_bytes("共享资料".encode())
    opts = ("--sync-file", a.name, "--sync-file", b.name)
    first, reused = [cli(*READ, *opts) for _ in range(2)]
    a.write_bytes(b"changed snapshot")
    updated = cli(*READ, *opts)
    omitted = cli(*READ, "--sync-file", a.name)
    reselected = cli(*READ, *opts)
    assert len({r["thread_id"] for r in (first, reused, updated, omitted, reselected)}) == 1
    assert first["sync"]["sent_files"] == reused["sync"]["reused_files"] == 2
    assert updated["sync"] == dict(sent_files=1, reused_files=1, sent_bytes=len(a.read_bytes()),
                                  reused_bytes=len(b.read_bytes()))
    assert omitted["sync"]["sent_files"] == 0 and reselected["sync"]["sent_files"] == 1
    messages = [r["input"][0]["text"] for r in calls("turn/start")]
    history = (run.run_dir / "roles.json").read_text(encoding="utf-8")
    for text, indices in (("first snapshot", [0]), ("changed snapshot", [2]), ("共享资料", [0, 4])):
        assert [i for i, message in enumerate(messages) if text in message] == indices
        assert text not in json.dumps(json.loads(history), ensure_ascii=False)
    assert json.loads(history)["bindings"]["planner"]["synced"] == {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in (a, b)
    }


@pytest.mark.parametrize("mode", ["fresh", "compact", "rebuild"])
def test_synced_files_are_scoped_to_each_role_thread_and_resent_after_replacement(scoped, mode):
    cli, calls, run, _ = scoped
    source = run.workspace_root / "guide.txt"
    source.write_bytes(b"approved common guide")
    opts = ("--sync-file", source.name)
    planner = cli(*READ, *opts)
    run.transition_phase("EXECUTING")
    executor = cli(*WRITE, *opts)
    run.transition_phase("REVIEWING")
    assert cli(*READ, *opts)["thread_id"] == planner["thread_id"]
    run.transition_phase("PLANNING")
    run.transition_phase("EXECUTING")
    if mode == "rebuild":
        cli.fault = "missing"
    flags = {"fresh": ["--fresh"], "compact": ["--compact-after", "1"], "rebuild": []}[mode]
    replaced = cli(*WRITE, *opts, *flags)
    assert replaced["mode"] == mode and replaced["thread_id"] != executor["thread_id"]
    cli.fault = ""
    assert cli(*WRITE, *opts)["thread_id"] == replaced["thread_id"]
    messages = [r["input"][0]["text"] for r in calls("turn/start")]
    assert [i for i, msg in enumerate(messages) if "approved common guide" in msg] == [0, 1, 3]


def test_changed_reference_blocks_publication_and_keeps_consumed_usage(scoped, monkeypatch):
    cli, calls, run, target = scoped
    run.transition_phase("EXECUTING")
    reference = run.workspace_root / "settings.txt"
    reference.write_bytes(b"original settings")
    opts = ("--sync-file", reference.name)
    first = cli(*WRITE, *opts)
    original = codex_rpc.Codex.turn

    def race(self, identity, message):
        reply = original(self, identity, message)
        reference.write_bytes(b"new settings")
        return reply

    with monkeypatch.context() as patch:
        patch.setattr(codex_rpc.Codex, "turn", race)
        assert "Reference changed" in cli(*WRITE, *opts, code=1)["message"]
    assert target.read_text() == "value = 1\n"
    report = cli("usage", "--details")
    assert report["unconfirmed_roles"] == ["executor"]
    rejected = report["turns"][-1]
    assert rejected["rejected"] and not rejected["changed"] and rejected["sync"]["reused_files"] == 1
    assert rejected["usage"]["total_tokens"] == 420
    assert report["overall"]["total_tokens"] == first["usage"]["total_tokens"] + 420
    cli(*WRITE, *opts, code=1)
    assert len(calls("turn/start")) == 2
    fresh = cli(*WRITE, *opts, "--fresh")
    assert fresh["sync"]["sent_files"] == 1 and "new settings" in calls("turn/start")[-1]["input"][0]["text"]


@pytest.mark.parametrize("event", ["host-compact", "thread-compacted"])
def test_host_compaction_resends_synced_sources_and_rechecks_pinned_facts_once(client, event):
    cli, calls, run = client
    reference = run.workspace_root / "constraint.txt"
    reference.write_bytes(b"original constraint")
    opts = (*READ, "--sync-file", reference.name)
    first = cli(*opts, "--memory-file", _memory(run.workspace_root).name)
    cli.fault = event
    compacted = cli(*opts)
    assert compacted["host_compacted"] and compacted["sync"]["reused_files"] == 1
    cli.fault = "unrelated-compaction"
    refreshed, warm = cli(*opts), cli(*opts)
    assert refreshed["checkpoint_verified"] and refreshed["sync"]["sent_files"] == 1
    assert not refreshed.get("host_compacted") and not warm.get("checkpoint_verified")
    assert warm["sync"]["reused_files"] == 1
    for row in (compacted, refreshed, warm):
        assert row["thread_id"] == first["thread_id"] and row["mode"] == "resume"
    messages = [r["input"][0]["text"] for r in calls("turn/start")]
    for text in ("original constraint", "CEDAR-872"):
        assert [i for i, msg in enumerate(messages) if text in msg] == [0, 2]
