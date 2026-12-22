"""Exercise incremental updates, their wire receipts and their accounting."""
import hashlib
import json

import pytest

from core import role_context, role_delta
from test_role_cli import READ, WRITE, client, scoped


OPTS = ("--delta-sync", "--sync-file", "guide.txt")
OLD = "".join(f"section {n} is unchanged\n" for n in range(120)).encode()
NEW = OLD.replace(b"section 42 is unchanged\n", "改动的部分\r\n新增行\n".encode())


def register(cli, run, code):
    path = run.workspace_root / run.load()["plan_path"]
    plan = json.loads(path.read_bytes())
    plan["steps"][0]["changes"] = "Decision: format=compact\nAnchor issue=" + code
    path.write_text(json.dumps(plan), encoding="utf-8")
    cli("scope", "--plan-path", str(path))


def message(calls, row):
    wire = calls("turn/start")[-1]["input"][0]["text"]
    assert row["request_bytes"] == len(wire.encode())
    if row.get("policy") and row["mode"] == "resume":
        assert row["policy"]["request_bytes"] == row["request_bytes"]
    context = wire[wire.index(role_delta.HEADER):].partition("\nCurrent request:\n")[0]
    context = context.partition("\nPinned facts:\n")[0].removesuffix(
        "\nThe following facts replace the previous plan facts.")
    assert row["sync"]["message_sha256"] == hashlib.sha256(context.encode()).hexdigest()
    return wire, role_delta.parts(context)


def test_delta_requires_explicit_synced_references(client):
    cli, calls, _ = client
    assert "--sync-file" in cli(*READ, "--delta-sync", code=1)["message"]
    assert not calls("thread/start")


def test_revised_automatic_memory_and_actual_pending_request_size(scoped):
    cli, calls, run, _ = scoped
    opts = (*READ, *OPTS, "--auto-memory", "--smart-compact")
    guide = run.workspace_root / "guide.txt"
    guide.write_bytes(OLD)
    register(cli, run, "PINE-71")
    initial = cli(*opts)
    assert "PINE-71" in message(calls, initial)[0]
    register(cli, run, "ASH-19")
    revised = cli(*opts)
    assert revised["checkpoint_verified"] and "ASH-19" in message(calls, revised)[0]
    guide.write_bytes(NEW)
    updated = cli(*opts)
    wire, parts = message(calls, updated)
    assert updated["mode"] == "resume" and updated["thread_id"] == initial["thread_id"]
    assert updated["request_bytes"] < initial["request_bytes"]
    assert updated["sync"]["delta_files"] == 1 and updated["sync"]["saved_bytes"] > 0
    assert role_delta.replay(OLD, parts[guide.name]) == NEW
    assert "ORCH_ACK" in wire and "PINE-71" not in wire and "ASH-19" not in wire
    assert updated["checkpoint_verified"] and updated["answer"] == "Fixture answer"
    unchanged = cli(*opts)
    assert unchanged["sync"]["reused_files"] == 1 and not unchanged.get("checkpoint_verified")
    assert "ORCH_ACK" not in message(calls, unchanged)[0]
    data = json.loads((run.run_dir / "roles.json").read_text())
    binding = data["bindings"]["planner"]
    assert binding["line_indexes"][guide.name]["sha256"] == hashlib.sha256(NEW).hexdigest()
    for text in ("section 42", "改动的部分", "ASH-19", "PINE-71"):
        assert text not in json.dumps(data, ensure_ascii=False)


@pytest.mark.parametrize("fault", ["no-receipt", "bad-receipt", "bad-anchor", "host-compact", "thread-compacted"])
def test_untrusted_delta_write_is_charged_and_never_published(scoped, fault):
    cli, calls, run, target = scoped
    register(cli, run, "CASE-14")
    run.transition_phase("EXECUTING")
    opts = (*WRITE, *OPTS, "--auto-memory", "--smart-compact")
    guide = run.workspace_root / "guide.txt"
    guide.write_bytes(OLD)
    first = cli(*opts)
    guide.write_bytes(NEW)
    cli.fault = fault
    cli(*opts, code=1)
    assert target.read_text() == "value = 1\n"
    report = cli("usage", "--details")
    assert report["unconfirmed_roles"] == ["executor"] and report["overall"]["total_tokens"] == 740
    rejected = report["turns"][-1]
    assert rejected["rejected"] and not rejected["changed"] and rejected["patch_events"] == 1
    assert rejected["usage"]["total_tokens"] == 420 and rejected["sync"]["delta_files"] == 1
    assert role_delta.replay(OLD, message(calls, rejected)[1][guide.name]) == NEW
    if fault in ("host-compact", "thread-compacted"):
        assert rejected["host_compacted"] and rejected["checkpoint_verified"]
    else:
        assert not rejected["checkpoint_verified"]
    cli.fault = ""
    cli(*opts, code=1)
    assert len(calls("turn/start")) == 2
    fresh = cli(*opts, "--fresh")
    assert fresh["thread_id"] != first["thread_id"] and target.read_text() == "value = 2\n"
    assert fresh["sync"]["sent_files"] == 1 and NEW.decode() in message(calls, fresh)[0]


@pytest.mark.parametrize("mode", ["compact", "fresh", "rebuild", "host_compacted"])
def test_new_or_host_compacted_context_reloads_current_bytes(scoped, mode):
    cli, calls, run, _ = scoped
    register(cli, run, "SEED-41")
    opts = (*READ, *OPTS, "--auto-memory")
    guide = run.workspace_root / "guide.txt"
    guide.write_bytes(OLD)
    if mode == "host_compacted":
        cli.fault = "host-compact"
    first = cli(*opts)
    cli.fault = "missing" if mode == "rebuild" else ""
    flags = {"compact": ["--compact-after", "1"], "fresh": ["--fresh"]}.get(mode, [])
    guide.write_bytes(NEW)
    row = cli(*opts, *flags)
    assert row["mode"] == ("resume" if mode == "host_compacted" else mode)
    assert (row["thread_id"] == first["thread_id"]) == (mode == "host_compacted")
    assert row["sync"]["sent_files"] == 1 and not row["sync"]["delta_files"]
    wire, parts = message(calls, row)
    assert NEW.decode() in wire and not parts and "SEED-41" in wire
    if mode != "fresh":
        assert row["checkpoint_verified"]


def test_prediction_compares_resume_bytes_then_rebuilds_full_wire_on_rotation(scoped):
    cli, calls, run, _ = scoped
    opts = (*READ, *OPTS, "--smart-compact")
    guide = run.workspace_root / "guide.txt"
    guide.write_bytes(OLD)
    cli(*opts)
    cli(*opts)
    guide.write_bytes(NEW)
    row = cli(*opts, "--context-budget", "100")
    assert row["mode"] == "compact" and row["policy"]["compact"]
    assert row["policy"]["request_bytes"] < row["request_bytes"]
    wire, parts = message(calls, row)
    assert not parts and NEW.decode() in wire and row["checkpoint_verified"]


def test_two_roles_with_different_anchors_keep_independent_confirmed_bases(scoped):
    cli, calls, run, target = scoped
    guide = run.workspace_root / "guide.txt"
    guide.write_bytes(OLD)
    for role in ("planner", "executor"):
        (run.workspace_root / role).write_text(json.dumps({"anchors": {"ticket": role + "-41"}}))
    planner = cli(*READ, *OPTS, "--memory-file", "planner")
    run.transition_phase("EXECUTING")
    guide.write_bytes(NEW)
    executor = cli(*WRITE, *OPTS, "--memory-file", "executor")
    assert executor["sync"]["sent_files"] == 1 and NEW.decode() in message(calls, executor)[0]
    run.transition_phase("REVIEWING")
    final = NEW + b"# final\n"
    guide.write_bytes(final)
    plan = cli(*READ, *OPTS)
    assert plan["thread_id"] == planner["thread_id"] and plan["checkpoint_verified"]
    assert role_delta.replay(OLD, message(calls, plan)[1][guide.name]) == final
    run.transition_phase("PLANNING")
    run.transition_phase("EXECUTING")
    write = cli(*WRITE, *OPTS)
    assert write["thread_id"] == executor["thread_id"] and write["checkpoint_verified"]
    assert role_delta.replay(NEW, message(calls, write)[1][guide.name]) == final
    assert target.read_text() == "value = 2\n"


@pytest.mark.parametrize("reset", ["omit", "disable", "damaged"])
def test_absent_or_untrusted_baseline_forces_full_refresh(client, reset):
    cli, calls, run = client
    guide = run.workspace_root / "guide.txt"
    guide.write_bytes(OLD)
    first = cli(*READ, *OPTS)
    if reset == "omit":
        cli(*READ)
    elif reset == "disable":
        cli(*READ, "--sync-file", guide.name)
    else:
        path = run.run_dir / "roles.json"
        data = json.loads(path.read_bytes())
        data["bindings"]["planner"]["line_indexes"][guide.name]["lines"].reverse()
        path.write_text(json.dumps(data), encoding="utf-8")
    guide.write_bytes(NEW)
    updated = cli(*READ, *OPTS)
    assert updated["thread_id"] == first["thread_id"] and updated["sync"]["sent_files"] == 1
    assert not updated["sync"]["delta_files"] and NEW.decode() in message(calls, updated)[0]


@pytest.mark.parametrize("changed", [True, False])
def test_planner_cannot_approve_a_delta_after_losing_its_base(client, changed):
    cli, calls, run = client
    guide = run.workspace_root / "guide.txt"
    guide.write_bytes(OLD)
    cli(*READ, *OPTS)
    if changed:
        guide.write_bytes(NEW)
    cli.fault = "host-compact"
    assert "Host compacted" in cli(*READ, *OPTS, code=1)["message"]
    stats = cli("usage", "--details")
    assert stats["unconfirmed_roles"] == ["planner"] and stats["overall"]["measured_turns"] == 2
    failed = stats["turns"][-1]
    assert failed["host_compacted"] and failed["rejected"]
    assert bool(failed.get("checkpoint_verified")) == changed
    assert failed["sync"]["delta_files" if changed else "reused_files"] == 1
    cli.fault = ""
    fresh = cli(*READ, *OPTS, "--fresh")
    assert fresh["sync"]["sent_files"] == 1 and (NEW if changed else OLD).decode() in message(calls, fresh)[0]


def test_small_patch_must_cover_extra_receipt_cost(scoped):
    cli, calls, run, _ = scoped
    register(cli, run, "ASH-19")
    guide = run.workspace_root / "guide.txt"
    opts = (*READ, *OPTS, "--auto-memory")
    before = b"".join(f"x{i:02}=0\n".encode() for i in range(85))
    guide.write_bytes(before)
    cli(*opts)
    after = before.replace(b"x42=0", b"x42=1")
    guide.write_bytes(after)
    # The patch qualifies on its own, but adding a receipt costs more.
    data = json.loads((run.run_dir / "roles.json").read_bytes())["bindings"]["planner"]
    stats = role_context.incremental(run.workspace_root, [guide.name], data["synced"], data["line_indexes"])[2]
    assert stats["delta_files"] == 1
    actual = cli(*opts)
    assert actual["sync"]["sent_files"] == 1 and not actual.get("checkpoint_verified")
    assert after.decode() in message(calls, actual)[0]
    data = json.loads((run.run_dir / "roles.json").read_bytes())["bindings"]["planner"]
    assert data["line_indexes"][guide.name]["depth"] == 0
