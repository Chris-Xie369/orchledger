"""Local plan extraction and merge boundaries, without a model or external state."""
import hashlib
import json

import pytest

from conftest import stage_plan
from core import ledger, role_memory


@pytest.fixture
def planned(tmp_path):
    run = ledger.init_run(str(tmp_path), "orch-loop", allowed_write_paths=["src/*"])
    stage_plan(run, ["checker", "--opaque", "never-share-command-line"])
    original = run.run_dir / "artifacts/plan.json"
    document = json.loads(original.read_bytes())
    document["goal"] = "Keep the original response."
    document["negative_constraints"] = ["Never edit tests.", "Never edit tests."]
    document["replan_conditions"] = [{"trigger": "scope_drift", "condition": "Another file is needed."}]
    path = tmp_path / "plan.json"

    def register(changes, verify="Run checks"):
        document["steps"][0].update(changes=changes, verification=verify)
        path.write_text(json.dumps(document), encoding="utf-8")
        return run.update_scope(plan_path="plan.json")

    return run, register, path


def test_extract_only_registered_facts_and_counts(planned):
    run, register, _ = planned
    state = register(
        "Keep the original response.\nAdd CLI.\nDecision: implementation=inline\n"
        "Update: implementation=shared helper\nWe decided to keep the long form.\n"
        "TODO: check API\nResolved: check API\n- [ ] check CLI\n- [x] check CLI\n"
        "Action: handle missing files\nAnchor design=CEDAR-872\nAnchor design=CEDAR-872"
    )
    state["latest_verification"] = {"stdout_summary": "never-share-logs"}
    reference, facts = role_memory.extract(run, state)
    assert facts["requirements"] == ["Keep the original response.", "Never edit tests.",
                                     "Replan (scope_drift): Another file is needed.", "Add CLI."]
    assert "implementation=shared helper" in facts["decisions"]
    assert "We decided to keep the long form." in facts["decisions"]
    assert "Resolved: check API" in facts["decisions"]
    assert "implementation=inline" not in str(facts)
    assert facts["pending"] == ["handle missing files", "Run checks"]
    assert facts["anchors"] == {"design": "CEDAR-872"}
    assert "never-share" not in str(facts)
    canonical = json.dumps(facts, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    assert reference == {"plan_sha256": state["planned_sha256"],
                         "sha256": hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
                         "counts": {key: len(values) for key, values in facts.items()}}
    assert role_memory.extract(run, state) == (reference, facts)


def test_chinese_notes_reopen_and_match_exactly(planned):
    run, register, _ = planned
    state = register(
        "支持中文\n我们决定使用共享函数。\n决策：输出=英文\n更新：输出=中文\n待办：检查旧版\n"
        "待办：检查旧版参数\n已完成：检查旧版\n待办：生成报告\n已解决：生成报告\n"
        "待办：生成报告\n锚点：design=MAPLE-316", verify="还需检查信号。"
    )
    _, facts = role_memory.extract(run, state)
    assert "支持中文" in facts["requirements"]
    assert "我们决定使用共享函数。" in facts["decisions"]
    assert "输出=中文" in facts["decisions"] and "输出=英文" not in facts["decisions"]
    assert "已解决：生成报告" not in facts["decisions"]
    assert facts["pending"] == ["检查旧版参数", "生成报告", "还需检查信号。"]
    assert facts["anchors"] == {"design": "MAPLE-316"}


def test_registration_and_replanning(planned):
    run, register, path = planned
    state = register("TODO: obsolete\nAnchor design=OLD-1")
    old, _ = role_memory.extract(run, state)
    path.write_text("not registered", encoding="utf-8")
    with pytest.raises(ledger.LedgerError, match="changed plan"):
        role_memory.extract(run, state)
    state = register("TODO: current\nAnchor design=NEW-1")
    new, facts = role_memory.extract(run, state)
    assert old["sha256"] != new["sha256"]
    assert "obsolete" not in str(facts) and facts["anchors"] == {"design": "NEW-1"}
    with pytest.raises(ledger.LedgerError, match="Register"):
        role_memory.extract(run, dict(state, planned_sha256=None))
    other = ledger.RunLedger(run.workspace_root, "another-run")
    with pytest.raises(ledger.LedgerError, match="different run"):
        role_memory.extract(other, state)


def test_independent_steps_and_command_changes(planned):
    run, register, path = planned
    register("Decision: mode=original\nTODO: verify all")
    plan = json.loads(path.read_bytes())
    step = dict(plan["steps"][0], id="2", title="Keep empty replies", changes="",
                verification="Update: mode=compact\nDone: verify all")
    plan["steps"].append(step)
    path.write_text(json.dumps(plan), encoding="utf-8")
    initial, facts = role_memory.extract(run, run.update_scope(plan_path=path.name))
    assert "Keep empty replies" in facts["requirements"]
    assert "mode=compact" in facts["decisions"] and "mode=original" not in str(facts)
    assert facts["pending"] == ["Run checks"]
    plan["verification_commands"][0]["command"] = "another-checker --private"
    path.write_text(json.dumps(plan), encoding="utf-8")
    revised, latest = role_memory.extract(run, run.update_scope(plan_path=path.name))
    assert initial["plan_sha256"] != revised["plan_sha256"] and initial["sha256"] == revised["sha256"]
    assert facts == latest


def test_ambiguous_duplicate_key_is_rejected_even_if_registered(planned):
    run, register, path = planned
    register("Anchor design=OLD-1")
    raw = path.read_text(encoding="utf-8").replace('"changes":', '"changes":"Anchor design=NEW-1","changes":')
    path.write_text(raw, encoding="utf-8")
    with pytest.raises(ledger.LedgerError, match="Duplicate key"):
        role_memory.extract(run, run.update_scope(plan_path=path.name))


@pytest.mark.parametrize("changes,reason", [
    ("Anchor design=OLD-1\nAnchor design=NEW-1", "Conflicting"),
    ("Anchor design=two words", "nonsecret"),
    ("Anchor design=", "nonsecret"),
    ("\n".join("Anchor a{}=CODE-1".format(i) for i in range(9)), "eight"),
    ("中" * 3000, "8 KiB"),
])
def test_extract_never_truncates_or_silently_replaces_anchors(planned, changes, reason):
    run, register, _ = planned
    with pytest.raises(ledger.LedgerError, match=reason):
        role_memory.extract(run, register(changes))


def test_merge_protects_pinned_memory(planned):
    run, register, _ = planned
    state = register("Resolved: needs review\nAnchor design=MAPLE-316")
    _, facts = role_memory.extract(run, state)
    pinned = {"pending": ["needs review", "Run checks"], "anchors": {"design": "MAPLE-316", "api": "B-2"}}
    merged = role_memory.merge(pinned, facts)
    assert merged["pending"] == ["needs review", "Run checks"]
    assert facts["anchors"] == {"design": "MAPLE-316"}
    assert merged["anchors"] == pinned["anchors"]
    with pytest.raises(ledger.LedgerError, match="Conflicting"):
        role_memory.merge({"anchors": {"design": "OTHER-1"}}, facts)
    with pytest.raises(ledger.LedgerError, match="8 KiB"):
        role_memory.merge({"decisions": ["x" * 8100]}, facts)


def test_repeated_edit_paths_are_losslessly_indexed_only_when_smaller(planned):
    run, register, _ = planned
    state = register("Preserve the original API.")
    a, b = "src/primary_business_rules.py", "src/validation_helpers.py"
    history = [a, b, b, a, a, b, a, a, b, a, a]
    rows = [dict(phase="EXECUTING", changed=True, changed_files=[name]) for name in history]
    message = role_memory.checkpoint(run, state, rows, detailed=True)
    summary = json.loads(message.splitlines()[-1])
    recent = summary["recent_edits_zero_based_into_modified_files"]
    assert [summary["modified_files"][i] for i in recent] == history[-8:]
    assert "recent_edits" not in summary and "never-share-command-line" not in message
    simple = role_memory.checkpoint(run, state, rows[:1], detailed=True)
    assert json.loads(simple.splitlines()[-1])["recent_edits"] == [a]


def test_shared_bytes_never_claim_the_different_or_partial_block():
    original = "π" * 129 + "suffix"
    data, blocks = role_memory.opening(original, {})
    assert data["prefix_bytes"] == len(original.encode()) and data["shared_prefix_bytes"] is None
    assert "suffix" not in json.dumps(blocks)
    for text, size in ((original, 264), (original + "x", 256), (original[1:], 256), ("x" + original, 0)):
        assert role_memory.opening(text, blocks)[0]["shared_prefix_bytes"] == size


def test_checkpoint_indexes_only_exact_facts_and_keeps_all_constraint_positions(planned):
    run, register, path = planned
    register("Implement the required behavior.")
    doc = json.loads(path.read_bytes())
    doc["goal"] = "守住与旧命令的兼容性。" * 30
    doc["negative_constraints"] = [f"Do not touch previously archived run {i}." for i in range(4)]
    path.write_text(json.dumps(doc), encoding="utf-8")
    state = run.update_scope(plan_path=path.name, negative_constraints=[])
    _, facts = role_memory.extract(run, state)
    full = role_memory.checkpoint(run, state, [], detailed=True)
    short = role_memory.checkpoint(run, state, [], detailed=True, facts=facts)
    assert len(short.encode()) < len(full.encode())
    summary = json.loads(short.splitlines()[-1])
    assert summary["goal_zero_based_into_pinned_requirements"] == [0]
    assert summary["constraints_zero_based_into_pinned_requirements"] == [1, 2, 3, 4]
    assert summary["planned_steps"] == ["Implement"]
    changed = dict(facts, requirements=[doc["goal"] + " new"])
    assert role_memory.checkpoint(run, state, [], detailed=True, facts=changed) == full
