"""Offline integrity checks for the three independent 36-cycle comparisons."""
import json
from pathlib import Path
import re
import sysconfig

import pytest

from core import role_delta, role_policy, usage
from live_role_strategies import (END, NOTES, PROJECTS, STRATEGIES, TARGETS, contract, diagnostics, digest,
                                  kinds, notes, refs)
from strategy_results import EVIDENCE, metrics, slices
from test_role_endurance import forecast_errors


def test_reported_failures_preserve_public_frames_and_reject_unknown_paths():
    copy = Path(sysconfig.get_path("stdlib")).resolve() / "copy.py"
    assert diagnostics(f"{copy}:100: in copy") == "<stdlib>/copy.py:100: in copy"
    for value in ["/Users/test/file.py", "/home/owner/tmp.py", r"C:\local\file.py", "Bearer test"]:
        with pytest.raises(ValueError):
            diagnostics(f"{copy}:5: in copy\n{value}")


def audit_context(row, previous, depths, name, step, sources, *, references=refs, client_notes=notes, end=END):
    sync = row["sync"]
    mandatory, pool = references(name, step)
    sources[NOTES] = digest(client_notes(name, min(step, end)).encode())
    assert set(sources) == set(mandatory + pool)
    assert sync["source_sha256"] == sources
    view = sync["view_sha256"]
    assert set(mandatory) <= view.keys() <= sources.keys()
    assert view[NOTES] == sources[NOTES]
    assert sync["candidate_files"] == len(pool)
    assert sync["excluded_files"] == len(sources.keys() - view.keys())
    assert sync["excluded_bytes"] <= sync["omitted_bytes"]
    assert sync["focused_files"] == sum(sources[k] != v for k, v in view.items())
    assert sync["source_bytes"] - sync["omitted_bytes"] == (
        sync["sent_bytes"] + sync["reused_bytes"] + sync["delta_source_bytes"])
    assert sync["ambiguous_imports"] == 0
    edges = sync["import_edges"]
    assert all(a != b and a in view and b in view for a, b in edges)
    deps = set(sync["dependency_paths"])
    assert deps <= set(pool) and deps <= {b for a, b in edges}
    reachable = view.keys() - deps
    for _ in deps:
        reachable |= {b for a, b in edges if a in reachable}
    assert reachable == view.keys()
    assert all(re.fullmatch("[0-9a-f]{64}", v) for v in [*sources.values(), *view.values(), sync["message_sha256"]])
    patches = row["replayed"]
    same = {f for f in view if previous.get(f) == view[f]}
    assert sync["reused_files"] == len(same)
    assert sync["delta_files"] == len(patches)
    assert sync["sent_files"] == len(view) - len(patches) - len(same)
    for f, patch in patches.items():
        assert patch["base"] == previous[f] != view[f] == patch["rebuilt"]
        assert re.fullmatch("[0-9a-f]{64}", patch["delta"])
        depths[f] += 1
        assert depths[f] <= role_delta.MAX_CHAIN
    for f in view.keys() - same - patches.keys():
        depths[f] = 0
    if patches or row["mode"] == "compact":
        assert row["checkpoint_verified"]
    return view


def audit_dispatch(row, arm, history, openings, seen):
    if not history:
        expected = "start"
    elif arm == "fixed" and len(history) >= 8:
        expected = "compact"
    elif arm == "smart":
        policy = row["policy"]
        assert policy == role_policy.decide(
            history, request_bytes=policy["request_bytes"], writing=row["access"] == "write",
            compact_bytes=policy["benefit"]["compact_bytes"])
        expected = "compact" if policy["compact"] else "resume"
        assert row["request_bytes"] == (policy["benefit"]["compact_bytes"] if policy["compact"]
                                         else policy["request_bytes"])
        assert policy["budget"] == row["context_window"]
    else:
        expected = "resume"
    assert row["mode"] == expected
    assert ("policy" in row) == bool(arm == "smart" and history)
    if expected == "resume":
        assert "opening" not in row and row["thread_id"] == history[-1]["thread_id"]
    else:
        assert row["thread_id"] not in seen
        seen.add(row["thread_id"])
        first = row["opening"]
        assert 0 < first["prefix_bytes"] < row["request_bytes"]
        assert re.fullmatch("[0-9a-f]{64}", first["prefix_sha256"])
        assert row["sync"]["reused_files"] == row["sync"]["delta_files"] == 0
        if expected == "start":
            assert not openings and first["shared_prefix_bytes"] is None and first["checkpoint_bytes"] == 0
        else:
            assert first["checkpoint_bytes"] > 0
            assert 0 <= first["shared_prefix_bytes"] <= min(first["prefix_bytes"], openings[-1]["prefix_bytes"])
        history.clear()
        openings.append(first)


def audit_report(report, seen):
    name, arm = report["project"], report["arm"]
    rows = report["turns"]
    assert report["contract_sha256"] == digest(contract(name))
    assert report["flags"] == STRATEGIES[arm]
    assert (report["source"], report["archive_sha256"]) == PROJECTS[name][:2]
    assert report["original_failure"].startswith(f"{kinds(name).count('fix')} failed")
    assert report["completed"] and report["approved"]
    stats = usage.summarize(rows)
    assert report["overall"] == stats["overall"] and stats["by_access"]["write"] == report["writes"]
    assert len(rows) == 2 * len(report["checks"]) + 1
    histories = {"planner": [], "executor": []}
    openings = {"planner": [], "executor": []}
    views, depths = {}, {}
    sources = dict(rows[0]["sync"]["source_sha256"])
    for i, row in enumerate(rows):
        step = row["step"]
        role = row["role"]
        assert role == ("executor" if i % 2 else "planner")
        assert row["usage"] == usage.normalize_usage(row["usage"])
        assert row["context_window"] > row["context_tokens"] > 0
        assert not row.get("rejected") and not row.get("host_compacted")
        assert row["kind"] == ("review" if step == END + 1 else kinds(name)[step - 1])
        assert row["auto_memory"] == rows[0]["auto_memory"]
        assert row["auto_memory"]["counts"]["anchors"] == 2
        assert type(row["revision_ok"]) is type(row["queue_echo"]) is bool
        assert len(row["recall"]) == 2 and all(type(v) is bool for v in row["recall"])
        assert row["queue_probe"] == (step > END or (role == "executor" and step == END))
        audit_dispatch(row, arm, histories[role], openings[role], seen)
        if not histories[role]:
            views[role], depths[role] = {}, {}
        views[role] = audit_context(row, views[role], depths[role], name, step, sources)
        histories[role].append(row)
        if role == "executor":
            assert row["access"] == "write" and row["write_files"] == sorted(TARGETS[name])
            assert row["changed"] and row["patch_events"] and row["usage_updates"] >= 2
            assert set(row["output"]) == set(TARGETS[name])
            assert row["changed_files"] == sorted(p for p in TARGETS[name] if row["output"][p] != sources[p])
            sources.update(row["output"])
        else:
            assert row["access"] == "read" and not row["patch_events"]
    step, repair = 1, False
    for i, check in enumerate(report["checks"]):
        plan, edit = rows[2 * i:2 * i + 2]
        assert plan["step"] == edit["step"] == check["step"] == step
        assert plan["repair"] == edit["repair"] == repair
        assert check["locked"] and check["output"] == edit["output"]
        if check["ok"]:
            passed = step if step < END else step + int(report["upstream"].split()[0])
            assert check["result"].startswith(f"{passed} passed")
            if step < END and kinds(name)[step] == "fix":
                assert "1 failed" in check["red"]
            step += 1
        else:
            assert "failed" in check["result"] or "error" in check["result"]
        repair = not check["ok"]
    assert rows[-1]["step"] == step == END + 1 and rows[-1]["phase"] == "REVIEWING"


def test_same_inputs_and_complete_scored_results():
    reports = json.loads(EVIDENCE.read_bytes())
    assert len(reports) == 6 and len({r["core_sha256"] for r in reports}) == 1
    assert len({r["cli"] for r in reports}) == 1
    assert {(r["arm"], r["project"]) for r in reports} == {(a, p) for a in STRATEGIES for p in TARGETS}
    initial, settings, prompts, seen = {}, {}, {}, set()
    for report in reports:
        name = report["project"]
        first = report["turns"][0]
        pair = first["sync"]["source_sha256"], first["auto_memory"]["sha256"]
        assert initial.setdefault(name, pair) == pair
        for row in report["turns"]:
            config = (row["model"], row["provider"], row["effort"], row["context_window"])
            assert settings.setdefault(row["role"], config) == config
            if row["role"] == "planner" and row["kind"] != "fix" and not row["repair"]:
                query = row["question_sha256"]
                assert prompts.setdefault((name, row["step"]), query) == query
        audit_report(report, seen)


def test_counts_and_explicit_memory_versus_conversation_only_recall():
    reports = json.loads(EVIDENCE.read_bytes())
    groups = dict(slices(reports))
    assert metrics([t for r in reports for t in r["turns"]]) == (438, 95.24, 39026701, 1852076)
    for arm, expected, deltas, receipts in [
        ("none", (146, 96.75, 15734768, 510032), 247, 140),
        ("fixed", (146, 89.02, 7465453, 817019), 223, 132),
        ("smart", (146, 96.68, 15826480, 525025), 247, 140),
    ]:
        rows = groups[arm]["all"]
        assert metrics(rows) == expected
        assert sum(len(t["replayed"]) for t in rows) == deltas
        assert sum(t.get("checkpoint_verified", False) for t in rows) == receipts
        assert sum(bool(t["sync"]["dependency_paths"]) for t in rows) == 108
        assert all(t["revision_ok"] and all(t["recall"]) for t in rows)
        assert not any(t["queue_echo"] for t in rows if not t["queue_probe"])
        assert sum(t["queue_probe"] for t in rows) == 4
        assert sum(t["queue_echo"] for t in rows) == (0 if arm == "fixed" else 4)
        assert not any(t["repair"] for t in rows)
        for name in TARGETS:
            for role in ("planner", "executor"):
                rotations = [t["step"] for t in groups[arm][name] if t["role"] == role and t["mode"] == "compact"]
                assert rotations == ([9, 17, 25, 33] if arm == "fixed" else [])
    assert metrics(groups["fixed"]["compact"]) == (16, 42.94, 592331, 335900)
    for window in ("9-16", "17-24", "25-32", "33-37"):
        _, _, base_total, base_misses = metrics(groups["none"][window])
        _, _, total, misses = metrics(groups["fixed"][window])
        assert total < base_total and misses > base_misses


def test_matched_returns_rebuild_cost_and_complete_forecast_windows():
    reports = json.loads(EVIDENCE.read_bytes())
    groups = dict(slices(reports))
    assert forecast_errors([r for r in reports if r["arm"] == "smart"]) == (126, 3.03, 42.53)
    for arm, hit, misses in [("none", 97.92, 181960), ("fixed", 95.62, 196548), ("smart", 97.79, 199379)]:
        count, rate, _, cold = metrics(groups[arm]["matched_write"])
        assert (count, rate, cold) == (62, hit, misses)
    base, fixed = groups["none"], groups["fixed"]
    assert metrics(base["at_rotation"])[1::2] == (97.55, 45928)
    assert fixed["at_rotation"] == fixed["compact"]
    assert metrics(fixed["after_rotation"])[:2] == (16, 91.68)
    excess = metrics(fixed["at_rotation"])[3] - metrics(base["at_rotation"])[3]
    extra_all = metrics(fixed["all"])[3] - metrics(base["all"])[3]
    assert excess == 289972 and round(100 * excess / extra_all, 2) == 94.46


def test_host_usage_and_local_opening_measurements_are_distinct():
    groups = dict(slices(json.loads(EVIDENCE.read_bytes())))
    for step, shared, hit, total, uncached in [
        (9, 36864, 66.39, 141166, 47122),
        (17, 43264, 33.27, 142017, 94044),
        (25, 15360, 39.93, 146458, 87504),
        (33, 71424, 33.75, 162690, 107230),
    ]:
        turns = groups["fixed"][f"step{step}"]
        assert sum(t["opening"]["shared_prefix_bytes"] for t in turns) == shared
        assert metrics(turns) == (4, hit, total, uncached)
    for arm, expected in [("none", (144706, 137451)), ("fixed", (56031, 57307)), ("smart", (144730, 141369))]:
        assert tuple(max(t["context_tokens"] for t in groups[arm][role])
                     for role in ("planner", "executor")) == expected
