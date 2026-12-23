"""Reviewed, role-specific handoff notes and explicit host-compaction recovery."""
import hashlib
import json

import pytest

from core import codex_rpc
from test_role_cli import READ, WRITE, client, scoped
from test_role_auto_memory import facts, messages
from test_role_delta_cli import OLD, NEW, OPTS, message

NOTES = "handoff.txt"
INITIAL = "Anchor: queue=JUNE-31\n决定：channel=green\nTODO: inspect edge\nRequirement: preserve ordering\n"


def write_notes(cli, run, text=INITIAL):
    (run.workspace_root / NOTES).write_bytes(text.encode())
    preview = cli("notes", "--file", NOTES)
    assert preview["sha256"] == hashlib.sha256(text.encode()).hexdigest()
    return ("--notes-file", NOTES, "--approve-notes", preview["sha256"])


def test_preview_unregistered_and_outdated_marks_never_send(client):
    cli, calls, run = client
    flags = write_notes(cli, run)
    prompt = "One ordinary request.\n锚点：queue=JUNE-31\nDecision: channel=red\n已完成：inspect edge"
    preview = cli("notes", "--file", NOTES, "--prompt", prompt)
    assert preview["missing_lines"] == [3, 4]
    assert preview["facts"]["pending"] == ["inspect edge"]
    assert "--approve-notes" in cli(*READ, *flags[:2], code=1)["message"]
    assert "--approve-notes" in cli(*READ, *flags[:-1], "0" * 64, code=1)["message"]
    error = cli("role", "--prompt", prompt, *flags, code=1)["message"]
    assert "[3, 4]" in error and "inspect edge" not in error
    assert not calls("thread/start") and not calls("turn/start")


def test_append_updates_both_roles_without_carrying_stale_facts(scoped):
    cli, calls, run, _ = scoped
    flags = write_notes(cli, run)
    first = cli(*READ, "--auto-memory", *flags)
    assert first["checkpoint_verified"]
    assert "path" not in first["notes"]
    assert "Pinned facts" in messages(calls)[-1]
    assert not cli(*READ, "--auto-memory").get("checkpoint_verified")
    assert "Pinned facts" not in messages(calls)[-1]
    run.transition_phase("EXECUTING")
    writer = cli(*WRITE, *flags)
    assert writer["checkpoint_verified"]
    text = INITIAL + "更新：channel=blue\nDone: inspect edge\n待办：复查\n"
    changes = write_notes(cli, run, text)
    assert "--approve-notes" in cli(*WRITE, code=1)["message"]
    updated = cli(*WRITE, *changes)
    assert updated["thread_id"] == writer["thread_id"] and updated["checkpoint_verified"]
    active = facts(messages(calls)[-1])
    assert active["decisions"] == ["channel=blue", "Done: inspect edge"]
    assert active["pending"] == ["复查"]
    run.transition_phase("REVIEWING")
    assert "--approve-notes" in cli(*READ, "--auto-memory", code=1)["message"]
    revision = cli(*READ, "--auto-memory", *changes)
    assert revision["thread_id"] == first["thread_id"] and revision["checkpoint_verified"]
    for _ in range(3):
        rotated = cli(*READ, "--auto-memory", "--compact-after", "1")
        assert rotated["mode"] == "compact" and rotated["checkpoint_verified"]
        wire = messages(calls)[-1]
        assert facts(wire)["anchors"]["queue"] == "JUNE-31"
        assert "channel=blue" in wire and "channel=green" not in wire
    data = (run.run_dir / "roles.json").read_text(encoding="utf-8")
    assert not any(token in data for token in ("JUNE-31", "channel=", "inspect edge"))


@pytest.mark.parametrize("bad", [
    "Not a record", "TODO:", "Decision: no_key", "Anchor: a=b c",
    "更新：absent=value", "Done: untracked", INITIAL + "Decision: channel=red",
    INITIAL + "Anchor: queue=OTHER", "Requirement: " + "x" * 8192,
])
def test_invalid_or_overflow_never_silently_loses_marks(client, bad):
    cli, calls, run = client
    (run.workspace_root / NOTES).write_text(bad, encoding="utf-8")
    cli("notes", "--file", NOTES, code=1)
    assert not calls("turn/start")


def test_no_truncation_or_merging_the_tail_of_a_previous_line(client):
    cli, calls, run = client
    old = "Requirement: keep"
    cli(*READ, *write_notes(cli, run, old))
    for text in ("Requirement: drop", old + " deleted"):
        flags = write_notes(cli, run, text)
        assert "Append" in cli(*READ, *flags, code=1)["message"]
    approved = write_notes(cli, run, old + "\n待办：检查\n已完成：检查\nTODO: 检查\n")
    assert cli(*READ, *approved)["checkpoint_verified"]
    payload = facts(messages(calls)[-1])
    assert payload["pending"] == ["检查"] and "Done: 检查" not in payload.get("decisions", [])
    replacement = cli(*READ, *write_notes(cli, run, "Requirement: reviewed"), "--fresh")
    assert replacement["mode"] == "fresh" and replacement["checkpoint_verified"]


def test_never_override_a_pinned_decision_or_stage_a_notes_file(scoped):
    cli, calls, run, target = scoped
    manual = run.workspace_root / "facts.json"
    manual.write_text(json.dumps({"decisions": ["channel=public"]}))
    flags = write_notes(cli, run)
    assert "conflict" in cli(*READ, *flags, "--memory-file", manual.name, code=1)["message"]
    target.write_bytes(INITIAL.encode())
    run.transition_phase("EXECUTING")
    assert "pinned" in cli(*WRITE, "--notes-file", target.name, *flags[-2:], code=1)["message"]
    assert not calls("turn/start")


def test_changed_notes_during_write_are_rejected_and_charged(scoped, monkeypatch):
    cli, calls, run, target = scoped
    flags = write_notes(cli, run)
    original = codex_rpc.Codex.turn

    def change(self, binding, wire):
        reply = original(self, binding, wire)
        (run.workspace_root / NOTES).write_bytes((INITIAL + "Update: channel=red\n").encode())
        return reply

    monkeypatch.setattr(codex_rpc.Codex, "turn", change)
    run.transition_phase("EXECUTING")
    assert "notes changed" in cli(*WRITE, *flags, code=1)["message"]
    assert target.read_text().strip() == "value = 0"
    report = cli("usage", "--details")
    assert report["turns"][-1]["rejected"] and report["overall"]["total_tokens"] == 320


@pytest.mark.parametrize("write", [True, False])
def test_confirmed_host_rejection_retries_same_request_with_complete_inputs(scoped, write):
    cli, calls, run, target = scoped
    flags = write_notes(cli, run)
    if write:
        run.transition_phase("EXECUTING")
    opts = (*(WRITE if write else READ), *OPTS, "--smart-compact")
    guide = run.workspace_root / "guide.txt"
    guide.write_bytes(OLD)
    assert "--resync" in cli(*opts, "--resync", code=1)["message"]
    first = cli(*opts, *flags)
    guide.write_bytes(NEW)
    cli.fault = "host-compact"
    assert "Host compacted" in cli(*opts, code=1)["message"]
    cli.fault = ""
    assert "unknown" in cli(*opts, code=1)["message"]
    cli(*opts, "--resync", "--prompt", "different", code=1)
    guide.write_bytes(OLD)
    cli(*opts, "--resync", code=1)
    guide.write_bytes(NEW)
    assert len(calls("turn/start")) == 2
    retry = cli(*opts, "--resync")
    assert retry["thread_id"] == first["thread_id"] and retry["resynced"] and retry["checkpoint_verified"]
    wire, parts = message(calls, retry)
    assert NEW.decode() in wire and not parts and "JUNE-31" in wire
    report = cli("usage", "--details")
    assert not report["unconfirmed_roles"] and report["overall"]["turns"] == 3
    assert report["turns"][1]["rejected"] and not report["turns"][1].get("changed")
    assert target.read_text().strip() == ("value = 2" if write else "value = 0")
    assert retry["usage"]["total_tokens"] == (420 if write else 210)
    assert report["overall"]["total_tokens"] == (1160 if write else 530)
    cli(*opts, "--resync", code=1)


def test_resync_cannot_rescue_bad_receipts_disconnects_or_unknown_threads(scoped):
    cli, calls, run, _ = scoped
    (run.workspace_root / "guide.txt").write_bytes(OLD)
    cli(*READ, *OPTS)
    cli.fault = "bad-receipt"
    (run.workspace_root / "guide.txt").write_bytes(NEW)
    cli(*READ, *OPTS, code=1)
    cli.fault = ""
    cli(*READ, *OPTS, "--resync", code=1)
    assert len(calls("turn/start")) == 2


def test_resync_cannot_follow_a_different_handoff_or_unsynchronized_write(scoped):
    cli, calls, run, target = scoped
    flags = write_notes(cli, run)
    guide = run.workspace_root / "guide.txt"
    guide.write_bytes(OLD)
    run.transition_phase("EXECUTING")
    cli(*WRITE, *OPTS, *flags)
    guide.write_bytes(NEW)
    cli.fault = "host-compact"
    assert "Host compacted" in cli(*WRITE, *OPTS, code=1)["message"]
    cli.fault = ""
    retry = (*WRITE, *OPTS, "--resync")
    revision = write_notes(cli, run, INITIAL + "Update: channel=blue\n")
    assert "--resync" in cli(*retry, *revision, code=1)["message"]
    write_notes(cli, run)
    original = target.read_bytes()
    target.write_bytes(b"value = 45\n")
    assert "--resync" in cli(*retry, code=1)["message"]
    assert len(calls("turn/start")) == 2 and target.read_bytes() == b"value = 45\n"
    target.write_bytes(original)
    assert cli(*retry)["resynced"]
