"""Check the exact approved source and projected view across real CLI dispatches."""
import hashlib
import json

import pytest

from core import codex_rpc, role_delta
from test_role_cli import client, scoped
from test_role_delta_cli import message


FILE = "rules.py"
SYNC = ("--sync-file", FILE)
FOCUS = (*SYNC, "--on-demand")
SMART = (*FOCUS, "--delta-sync", "--smart-compact")
READ = ("role", "--prompt", "Inspect current_rule.")
WRITE = ("role", "--write-file", "src.py", "--prompt", "Apply current_rule.")
SOURCE = (
    b"LIMIT = 0\n"
    b"def current_rule():\n"
    + b"".join(f"    check_{i} = LIMIT + {i}\n".encode() for i in range(80))
    + b"    return check_79\n\n"
    b"def alternate_rule():\n    return 'other revision'\n\n"
    b"def unrelated():\n    return '" + b"omitted body " * 160 + b"'\n"
)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def view_in(wire):
    return wire.split('Current reference "rules.py"\n', 1)[1].split("\nCurrent ledger state:\n", 1)[0].encode()


def audit(row, source, view):
    stats = row["sync"]
    assert stats["source_sha256"] == {FILE: digest(source)}
    assert stats["view_sha256"] == {FILE: digest(view)}
    assert stats["focused_files"] == int(source != view)
    assert stats["source_bytes"] == len(source)
    assert stats["omitted_bytes"] == len(source) - len(view)
    assert stats["sent_bytes"] + stats["reused_bytes"] + stats.get("delta_source_bytes", 0) == len(view)


def test_on_demand_requires_explicit_approved_inputs_before_selecting(client):
    cli, calls, run = client
    assert "--sync-file" in cli(*READ, "--on-demand", code=1)["message"]
    (run.workspace_root.parent / FILE).write_bytes(SOURCE)
    cli(*READ, "--on-demand", "--sync-file", "../" + FILE, code=1)
    for extra in (b"\xff", b"\0", b"x" * (256 * 1024)):
        (run.workspace_root / FILE).write_bytes(SOURCE + b"#" + extra)
        cli(*READ, *FOCUS, code=1)
    assert not calls("thread/start") and not calls("turn/start")


def test_same_source_different_queries_and_unknown_symbol_fallback(client):
    cli, calls, run = client
    (run.workspace_root / FILE).write_bytes(SOURCE)
    initial = cli(*READ, *FOCUS)
    view = view_in(message(calls, initial)[0])
    assert b"Partial Python reference" in view and b"LIMIT = 0" in view and b"return check_79" in view
    assert b"other revision" not in view and b"omitted body" not in view
    audit(initial, SOURCE, view)
    other = cli("role", "--prompt", "Inspect alternate_rule.", *FOCUS)
    second = view_in(message(calls, other)[0])
    assert b"other revision" in second and b"current_rule" not in second
    audit(other, SOURCE, second)
    unknown = cli("role", "--prompt", "Inspect future_api.", *FOCUS)
    assert view_in(message(calls, unknown)[0]) == SOURCE
    audit(unknown, SOURCE, SOURCE)
    assert initial["thread_id"] == other["thread_id"] == unknown["thread_id"]
    assert "omitted body" not in (run.run_dir / "roles.json").read_text(encoding="utf-8")


def test_omitted_changes_reuse_the_view_and_relevant_edits_patch_it_until_refresh(client):
    cli, calls, run = client
    source = run.workspace_root / FILE
    source.write_bytes(SOURCE)
    first = cli(*READ, *SMART)
    view = view_in(message(calls, first)[0])
    raw = SOURCE.replace(b"omitted body", b"not in view")
    source.write_bytes(raw)
    same = cli(*READ, *SMART)
    assert same["sync"]["reused_files"] == 1 and not same["sync"]["delta_files"]
    assert "return check_79" not in message(calls, same)[0]
    audit(same, raw, view)
    previous = view
    for revision in range(1, role_delta.MAX_CHAIN + 2):
        value = f"LIMIT = {revision}".encode()
        current = raw.replace(b"LIMIT = 0", value)
        expected = view.replace(b"LIMIT = 0", value)
        source.write_bytes(current)
        row = cli(*READ, *SMART)
        assert row["mode"] == "resume" and row["thread_id"] == first["thread_id"]
        wire, parts = message(calls, row)
        audit(row, current, expected)
        if revision <= role_delta.MAX_CHAIN:
            assert row["checkpoint_verified"] and row["sync"]["delta_files"] == 1
            assert role_delta.replay(previous, parts[FILE]) == expected
        else:
            assert not parts and row["sync"]["sent_files"] == 1 and view_in(wire) == expected
        previous = expected


def test_query_changes_alone_can_extend_and_narrow_a_confirmed_view(client):
    cli, calls, run = client
    (run.workspace_root / FILE).write_bytes(SOURCE)
    first = cli(*READ, *SMART)
    narrow = view_in(message(calls, first)[0])
    both = cli("role", "--prompt", "Inspect current_rule and alternate_rule.", *SMART)
    assert both["checkpoint_verified"]
    wide = role_delta.replay(narrow, message(calls, both)[1][FILE])
    assert b"def current_rule" in wide and b"def alternate_rule" in wide and b"omitted body" not in wide
    audit(both, SOURCE, wide)
    again = cli(*READ, *SMART)
    assert again["checkpoint_verified"] and role_delta.replay(wide, message(calls, again)[1][FILE]) == narrow
    audit(again, SOURCE, narrow)


def test_stale_excerpt_index_refreshes_the_complete_current_view(client):
    cli, calls, run = client
    source = run.workspace_root / FILE
    source.write_bytes(SOURCE)
    initial = cli(*READ, *SMART)
    current = view_in(message(calls, initial)[0])
    path = run.run_dir / "roles.json"
    data = json.loads(path.read_bytes())
    index = data["bindings"]["planner"]["line_indexes"][FILE]
    assert index["sha256"] == digest(current) != digest(SOURCE)
    index["sha256"] = digest(SOURCE)
    path.write_text(json.dumps(data), encoding="utf-8")
    source.write_bytes(SOURCE.replace(b"LIMIT = 0", b"LIMIT = 7"))
    refreshed = cli(*READ, *SMART)
    wire, parts = message(calls, refreshed)
    assert refreshed["sync"]["sent_files"] == 1 and not parts
    assert view_in(wire) == current.replace(b"LIMIT = 0", b"LIMIT = 7")


def test_smart_rotation_sizes_both_messages_and_rebuilds_only_the_latest_view(client):
    cli, calls, run = client
    source = run.workspace_root / FILE
    source.write_bytes(SOURCE)
    first = cli(*READ, *SMART)
    initial = view_in(message(calls, first)[0])
    cli(*READ, *SMART)
    for limit in (1, 2):
        raw = SOURCE.replace(b"LIMIT = 0", f"LIMIT = {limit}".encode())
        source.write_bytes(raw)
        rotated = cli(*READ, *SMART, "--context-budget", "100")
        wire, parts = message(calls, rotated)
        assert rotated["mode"] == "compact" and rotated["checkpoint_verified"] and not parts
        assert rotated["thread_id"] != first["thread_id"]
        policy = rotated["policy"]
        assert policy["benefit"]["compact_bytes"] == rotated["request_bytes"] > policy["request_bytes"]
        current = view_in(wire)
        assert current == initial.replace(b"LIMIT = 0", f"LIMIT = {limit}".encode())
        audit(rotated, raw, current)
        warm = cli(*READ, *SMART)
        assert warm["thread_id"] == rotated["thread_id"] and warm["sync"]["reused_files"] == 1
        first = rotated


def test_legacy_full_file_indexes_are_never_used_as_an_excerpt_base(client):
    cli, calls, run = client
    (run.workspace_root / FILE).write_bytes(SOURCE)
    options = (*SYNC, "--delta-sync")
    # Both views happen to be identical. Switching modes must still reset the binding.
    request = ("role", "--prompt", "Inspect future_api.")
    old = cli(*request, *options)
    focused = cli(*request, *options, "--on-demand")
    audit(focused, SOURCE, SOURCE)
    normal = cli(*request, *options)
    assert old["thread_id"] == focused["thread_id"] == normal["thread_id"]
    for turn in (old, focused, normal):
        assert turn["sync"]["sent_files"] == 1 and not turn["sync"]["delta_files"]
    history = json.loads((run.run_dir / "roles.json").read_bytes())
    assert not history["bindings"]["planner"].get("on_demand")
    assert all(SOURCE.decode() in request["input"][0]["text"] for request in calls("turn/start"))


@pytest.mark.parametrize("delta", [True, False])
def test_edit_is_rejected_when_even_an_omitted_line_changes_during_the_turn(scoped, monkeypatch, delta):
    cli, calls, run, target = scoped
    source = run.workspace_root / FILE
    source.write_bytes(SOURCE)
    run.transition_phase("EXECUTING")
    first = cli(*WRITE, *SMART)
    before = SOURCE.replace(b"LIMIT = 0", b"LIMIT = 1") if delta else SOURCE
    source.write_bytes(before)
    original = codex_rpc.Codex.turn

    def race(self, identity, wire):
        result = original(self, identity, wire)
        source.write_bytes(before.replace(b"omitted body", b"omitted edit"))
        return result

    with monkeypatch.context() as patch:
        patch.setattr(codex_rpc.Codex, "turn", race)
        assert "Reference changed" in cli(*WRITE, *SMART, code=1)["message"]
    assert target.read_text() == "value = 1\n"
    report = cli("usage", "--details")
    assert report["unconfirmed_roles"] == ["executor"] and report["overall"]["total_tokens"] == 740
    rejected = report["turns"][-1]
    assert rejected["rejected"] and not rejected["changed"] and rejected["patch_events"] == 1
    assert rejected["sync"]["delta_files" if delta else "reused_files"] == 1
    assert rejected["sync"]["source_sha256"] == {FILE: digest(before)}
    cli(*WRITE, *SMART, code=1)
    assert len(calls("turn/start")) == 2
    fresh = cli(*WRITE, *SMART, "--fresh")
    assert fresh["thread_id"] != first["thread_id"] and target.read_text() == "value = 2\n"
    view = view_in(message(calls, fresh)[0])
    audit(fresh, source.read_bytes(), view)
    assert fresh["sync"]["view_sha256"] == rejected["sync"]["view_sha256"]


def test_candidate_only_selection_is_bounded_by_explicit_paths(client):
    cli, calls, run = client
    reference = run.workspace_root / FILE
    reference.write_bytes(SOURCE)
    (run.workspace_root / "other.txt").write_text("Another contract")
    (run.workspace_root / "unapproved.py").write_text("def current_rule(): return 'NOT-AUTHORIZED'")
    pool = ("--candidate-file", FILE, "--candidate-file", "other.txt")
    opts = (*pool, "--on-demand", "--delta-sync", "--smart-compact")
    assert "--on-demand" in cli(*READ, *pool, code=1)["message"]
    assert "No candidate" in cli("role", "--prompt", "hello", *opts, code=1)["message"]
    cli(*READ, *opts, "--sync-file", FILE, code=1)
    assert not calls("turn/start")
    first = cli(*READ, *opts)
    wire, _ = message(calls, first)
    assert "def current_rule" in wire and "Another contract" not in wire
    assert "NOT-AUTHORIZED" not in wire and "omitted body" not in wire
    stats = first["sync"]
    assert stats["candidate_files"] == 2 and stats["excluded_files"] == 1
    assert stats["excluded_bytes"] == len("Another contract")
    assert set(stats["view_sha256"]) == {FILE}
    assert stats["source_bytes"] == stats["sent_bytes"] + stats["omitted_bytes"]
    second = cli("role", "--prompt", "Read other.txt", *opts)
    wire, _ = message(calls, second)
    assert "Another contract" in wire and "current_rule" not in wire
    # Switching back may not silently reuse a dropped index.
    reference.write_bytes(SOURCE.replace(b"LIMIT = 0", b"LIMIT = 5"))
    third = cli(*READ, *opts)
    assert third["sync"]["sent_files"] == 1 and "LIMIT = 5" in message(calls, third)[0]


def test_required_file_survives_a_miss_and_invalid_candidates_fail_closed(client):
    cli, calls, run = client
    (run.workspace_root / FILE).write_bytes(SOURCE)
    (run.workspace_root / "contract.md").write_bytes(b"Important project rules")
    opts = ("--sync-file", "contract.md", "--on-demand", "--candidate-file", FILE)
    row = cli("role", "--prompt", "Project status?", *opts)
    assert row["sync"]["excluded_files"] == 1
    assert "Important project rules" in message(calls, row)[0]
    for name in ("../x", ".orch/state.json", ".git/config", "*.py", "absent"):
        cli(*READ, *opts, "--candidate-file", name, code=1)
    (run.workspace_root / FILE).write_bytes(b"x" * (256 * 1024))
    cli("role", "--prompt", "Skip all optional", *opts, code=1)
    assert len(calls("turn/start")) == 1


def test_repeated_compaction_keeps_dependencies_in_a_stable_prefix(scoped):
    cli, calls, run, _ = scoped
    source = run.workspace_root / FILE
    source.write_bytes(b"from limits import weight\ndef current_rule(): return weight()\n"
                       + b"def unused(): return '" + b"noise" * 200 + b"'\n")
    limits = run.workspace_root / "limits.py"
    original = b"def weight():\n" + b"".join(f"    n = {i}\n".encode() for i in range(100)) + b"    return n\n"
    limits.write_bytes(original)
    opts = (*FOCUS, "--candidate-file", "limits.py", "--delta-sync", "--auto-memory", "--compact-after", "2")
    first = cli(*READ, *opts)
    prefix = message(calls, first)[0].split("\nCurrent ledger state:\n")[0]
    assert first["opening"]["shared_prefix_bytes"] is None
    assert first["sync"]["dependency_paths"] == ["limits.py"]
    assert prefix.index("Pinned facts") < prefix.index("def weight") < prefix.index("def current_rule")
    ids = {first["thread_id"]}
    for i in range(3):
        warm = cli(*READ, *opts)
        assert "opening" not in warm and warm["sync"]["reused_files"] == 2
        replaced = cli(*READ, *opts)
        assert replaced["mode"] == "compact" and replaced["checkpoint_verified"]
        assert replaced["thread_id"] not in ids
        ids.add(replaced["thread_id"])
        wire, patches = message(calls, replaced)
        opening = replaced["opening"]
        assert not patches and replaced["sync"]["sent_files"] == 2
        assert wire.split("\nCurrent ledger state:\n")[0] == prefix
        assert opening["shared_prefix_bytes"] == opening["prefix_bytes"] == len(prefix.encode())
        assert opening["prefix_sha256"] == digest(prefix.encode()) and opening["checkpoint_bytes"] > 0
        assert f'"prior_turns":{2 * (i + 1)}' in wire
    limits.write_bytes(original.replace(b"n = 92", b"n = 922"))
    updated = cli(*READ, *opts)
    assert updated["sync"]["delta_files"] == 1
    assert role_delta.replay(original, message(calls, updated)[1]["limits.py"]) == limits.read_bytes()
    replaced = cli(*READ, *opts)
    assert 0 < replaced["opening"]["shared_prefix_bytes"] < len(prefix.encode())
    assert b"n = 922" in message(calls, replaced)[0].encode()
    assert "def weight" not in (run.run_dir / "roles.json").read_text(encoding="utf-8")


def test_dropped_dependency_rebuilds_on_return_and_never_reads_unapproved_files(client):
    cli, calls, run = client
    path = run.workspace_root / FILE
    code = b"from dep import work\nfrom other import helper\ndef current_rule(): return work() + helper()"
    path.write_bytes(code)
    dep = run.workspace_root / "dep.py"
    dep.write_bytes(b"def work(): return 1")
    (run.workspace_root / "other.py").write_bytes(b"def helper(): return 'PRIVATE'")
    opts = (*SMART, "--candidate-file", "dep.py")
    first = cli(*READ, *opts)
    assert first["sync"]["dependency_paths"] == ["dep.py"]
    assert "PRIVATE" not in message(calls, first)[0]
    path.write_bytes(code.replace(b"work() + ", b""))
    dropped = cli(*READ, *opts)
    assert dropped["sync"]["excluded_files"] == 1
    dep.write_bytes(b"def work(): return 2")
    path.write_bytes(code)
    restored = cli(*READ, *opts)
    assert "def work(): return 2" in message(calls, restored)[0]
    assert restored["sync"]["sent_files"] == 2


def test_two_required_files_keep_the_import_even_if_the_prompt_names_another_symbol(client):
    cli, calls, run = client
    (run.workspace_root / FILE).write_bytes(
        b"from limits import weight\ndef current_rule(): return weight()\n")
    (run.workspace_root / "limits.py").write_bytes(
        b"def weight(): return 32\ndef cutoff(): return 6\ndef ignore(): return '" + b"x" * 500 + b"'\n")
    row = cli("role", "--prompt", "Check current_rule and cutoff", *FOCUS, "--sync-file", "limits.py")
    wire = message(calls, row)[0]
    assert "def cutoff()" in wire and "def weight()" in wire and "def ignore()" not in wire
    assert row["sync"]["import_edges"] == [[FILE, "limits.py"]]
    assert row["sync"]["dependency_paths"] == []
