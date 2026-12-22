"""Check the facts actually sent through the role CLI's local JSON-lines fixture."""
import hashlib
import json

import pytest

from core import codex_rpc
from test_role_cli import READ, WRITE, client, scoped


def plan_file(run, changes):
    path = run.workspace_root / run.load()["plan_path"]
    doc = json.loads(path.read_bytes())
    doc["goal"] = "Preserve response shape"
    doc["negative_constraints"] = ["Keep the old flags"]
    doc["steps"][0].update(changes=changes, verification="Check legacy mode")
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


def messages(calls):
    return [request["input"][0]["text"] for request in calls("turn/start")]


def facts(message):
    return json.loads(message.split("\nPinned facts:\n")[1].split("\nCurrent request:\n")[0])


def test_requires_registered_plan_before_opening_a_thread(client):
    cli, calls, _ = client
    assert "Register" in cli(*READ, "--auto-memory", code=1)["message"]
    assert not calls("thread/start")


@pytest.mark.parametrize("mode", ["compact", "rebuild"])
def test_merge_and_replace_only_at_handoff(scoped, mode):
    cli, calls, run, _ = scoped
    path = plan_file(run, "Decision: api=private\nUpdate: api=shared\nTODO: stale\nDone: stale\n"
                          "Pending: exercise flags\nAnchor design=OAK-41")
    cli("scope", "--plan-path", str(path))
    manual = run.workspace_root / "facts.json"
    manual.write_text(json.dumps({"requirements": ["Preserve response shape"],
                                  "pending": ["pinned item"], "anchors": {"compat": "BIRCH-9"}}))
    first = cli("role", "--prompt", "Decision: unregistered idea", "--auto-memory", "--memory-file", manual.name)
    second = cli(*READ, "--auto-memory")
    if mode == "rebuild":
        cli.fault = "missing"
    third = cli(*READ, "--auto-memory", *(["--compact-after", "2"] if mode == "compact" else []))
    assert [r["mode"] for r in (first, second, third)] == ["start", "resume", mode]
    assert first["thread_id"] == second["thread_id"] != third["thread_id"]
    assert third["checkpoint_verified"] and third["answer"] == "Fixture answer"
    initial, resumed, replacement = messages(calls)
    assert "Pinned facts" not in resumed and "ORCH_ACK" not in resumed
    assert facts(initial) == facts(replacement) == {
        "requirements": ["Preserve response shape", "Keep the old flags"],
        "decisions": ["api=shared", "Done: stale"],
        "pending": ["pinned item", "exercise flags", "Check legacy mode"],
        "anchors": {"compat": "BIRCH-9", "design": "OAK-41"},
    }
    assert "unregistered idea" not in replacement
    assert first["auto_memory"] == second["auto_memory"] == third["auto_memory"]
    assert first["auto_memory"]["counts"] == {"requirements": 2, "decisions": 2, "pending": 2, "anchors": 1}
    assert first["auto_memory"]["plan_sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert first["memory_sha256"] == hashlib.sha256(manual.read_bytes()).hexdigest()
    history = (run.run_dir / "roles.json").read_text(encoding="utf-8")
    for text in ("Preserve response shape", "api=shared", "pinned item", "exercise flags", "OAK-41",
                 "BIRCH-9", "Fixture answer", "unregistered idea"):
        assert text not in history


def test_replan_replaces_facts_once_and_requires_receipt_on_resume(scoped):
    cli, calls, run, _ = scoped
    path = plan_file(run, "Decision: mode=legacy\nAnchor design=OLD-1")
    cli("scope", "--plan-path", str(path))
    old = cli(*READ, "--auto-memory")
    plan_file(run, "决定：mode=current\n锚点：design=NEW-2")
    assert "changed plan" in cli(*READ, "--auto-memory", code=1)["message"]
    assert len(calls("turn/start")) == 1
    cli("scope", "--plan-path", str(path))
    updated = cli(*READ, "--auto-memory")
    assert updated["thread_id"] == old["thread_id"] and updated["mode"] == "resume"
    assert updated["checkpoint_verified"] and updated["answer"] == "Fixture answer"
    assert updated["auto_memory"]["sha256"] != old["auto_memory"]["sha256"]
    assert updated["auto_memory"]["plan_sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    cli(*READ, "--auto-memory")
    _, revised, same = messages(calls)
    assert "replace the previous plan facts" in revised and "OLD-1" not in revised
    assert facts(revised)["decisions"] == ["mode=current"] and facts(revised)["anchors"] == {"design": "NEW-2"}
    assert "Pinned facts" not in same and "ORCH_ACK" not in same
    assert "--auto-memory" in cli(*READ, code=1)["message"]
    assert len(calls("turn/start")) == 3
    assert "auto_memory" not in cli(*READ, "--fresh")
    assert "Pinned facts" not in messages(calls)[-1]


def test_conflicting_manual_anchor_is_never_transmitted(scoped):
    cli, calls, run, _ = scoped
    path = plan_file(run, "Anchor ticket=PLAN-13")
    cli("scope", "--plan-path", str(path))
    manual = run.workspace_root / "facts.json"
    manual.write_text('{"anchors":{"ticket":"MANUAL-7"}}')
    error = cli(*READ, "--auto-memory", "--memory-file", manual.name, code=1)
    assert "Conflicting" in error["message"] and not calls("thread/start")


@pytest.mark.parametrize("fault", ["no-receipt", "bad-receipt", "bad-anchor"])
def test_revised_executor_facts_must_be_acknowledged_before_publication(scoped, fault):
    cli, calls, run, target = scoped
    cli("phase", "--to", "EXECUTING")
    cli(*WRITE, "--auto-memory")
    cli("phase", "--to", "REVIEWING")
    cli("phase", "--to", "PLANNING")
    path = plan_file(run, "Anchor design=RED-73")
    cli("scope", "--plan-path", str(path))
    cli("phase", "--to", "EXECUTING")
    cli.fault = fault
    error = cli(*WRITE, "--auto-memory", code=1)
    assert "receipt mismatch" in error["message"] and target.read_text() == "value = 1\n"
    assert facts(messages(calls)[-1])["anchors"] == {"design": "RED-73"}
    stats = cli("usage", "--details")
    assert stats["unconfirmed_roles"] == ["executor"] and stats["overall"]["total_tokens"] == 740
    rejected = stats["turns"][-1]
    assert rejected["mode"] == "resume" and rejected["rejected"] and not rejected["checkpoint_verified"]
    assert rejected["patch_events"] == 1 and not rejected["changed"]
    assert "RED-73" not in (run.run_dir / "roles.json").read_text(encoding="utf-8")
    cli(*WRITE, "--auto-memory", code=1)
    assert len(calls("turn/start")) == 2


def test_plan_changed_during_consultation_discards_response(scoped, monkeypatch):
    cli, calls, run, _ = scoped
    turn = codex_rpc.Codex.turn

    def modify_after_submission(self, identity, prompt):
        reply = turn(self, identity, prompt)
        plan_file(run, "Decision: introduced after submission")
        return reply

    monkeypatch.setattr(codex_rpc.Codex, "turn", modify_after_submission)
    assert "changed plan" in cli(*READ, "--auto-memory", code=1)["message"]
    assert len(calls("turn/start")) == 1
    stats = cli("usage", "--details")
    assert stats["turns"][0]["rejected"] and stats["overall"]["total_tokens"] == 110
    assert stats["unconfirmed_roles"] == ["planner"]


def test_frozen_plan_changed_during_edit_preserves_usage(scoped, monkeypatch):
    cli, _, run, target = scoped
    run.transition_phase("EXECUTING")
    turn = codex_rpc.Codex.turn

    def replace_plan(self, identity, prompt):
        reply = turn(self, identity, prompt)
        plan_file(run, "Decision: changed outside the run")
        return reply

    monkeypatch.setattr(codex_rpc.Codex, "turn", replace_plan)
    assert "Frozen plan changed" in cli(*WRITE, "--auto-memory", code=1)["message"]
    stats = cli("usage", "--details")
    assert stats["unconfirmed_roles"] == ["executor"]
    assert stats["turns"][0]["rejected"] and stats["overall"]["total_tokens"] == 320
    assert target.read_text() == "value = 0\n"


@pytest.mark.parametrize("options", [("--auto-memory",), ("--sync-file", "spec.txt")])
def test_host_compaction_cannot_publish_an_unverified_context_dependent_patch(scoped, options):
    cli, _, run, target = scoped
    (run.workspace_root / "spec.txt").write_text("Use the previous contract")
    run.transition_phase("EXECUTING")
    cli(*WRITE, *options)
    cli.fault = "host-compact"
    assert "Host compacted" in cli(*WRITE, *options, code=1)["message"]
    stats = cli("usage", "--details")
    assert stats["unconfirmed_roles"] == ["executor"] and stats["overall"]["total_tokens"] == 740
    assert stats["turns"][-1]["rejected"] and stats["turns"][-1]["host_compacted"]
    assert target.read_text() == "value = 1\n"
