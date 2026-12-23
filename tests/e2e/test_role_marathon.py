"""Reconstruct decisions, source history and actual counters from the 72-cycle trial."""
import json
from pathlib import Path
import re
import subprocess
import sys

from core import role_policy, role_notes, usage
from live_role_marathon import (END, JOURNAL, NOTES, REVISIONS, SCHEDULE, STRATEGIES, TARGETS, cases, contract,
                                digest, journal, kinds, markers, notes, refs, selection, sha)
from live_role_strategies import PROJECTS
from marathon_results import (EVIDENCE, PRIOR_EVIDENCE, combined, export_calls, forecast_replay, intervals, metrics,
                              payback, pre_host_end, read, reload_error, rows, shared_writes)
from test_role_strategies import audit_context


def dispatch(row, arm, history, prior, seen):
    if row.get("resynced"):
        expected = "resume"
        assert history[-1]["resync_allowed"] and history[-1]["rejected"]
        assert row["question_sha256"] == history[-1]["question_sha256"]
        for key in ("source_sha256", "view_sha256"):
            assert row["sync"][key] == history[-1]["sync"][key]
        assert row["sync"]["reused_files"] == row["sync"]["delta_files"] == 0
        assert row["step"] == history[-1]["step"] and row["notes"] == history[-1]["notes"]
        assert row["checkpoint_verified"]
    elif not history:
        expected = "start"
    elif arm == "fixed" and len(history) >= 8:
        expected = "compact"
    elif arm == "smart":
        policy = row["policy"]
        assert policy["budget"] == row["context_window"]
        # The measured controller used only request length and misses from
        # older openings. Evaluate full-context slopes separately below.
        samples = role_policy.openings(prior, history[-1])
        assert policy == role_policy.decide(
            history, request_bytes=policy["request_bytes"], writing=row["access"] == "write",
            compact_bytes=policy["benefit"]["compact_bytes"],
            rebuilds=[{k: s[k] for k in ("request_bytes", "usage")} for s in samples])
        expected = "compact" if policy["compact"] else "resume"
        assert row["request_bytes"] == (policy["benefit"]["compact_bytes"] if policy["compact"]
                                         else policy["request_bytes"])
    else:
        expected = "resume"
    assert row["mode"] == expected
    assert ("policy" in row) == bool(arm == "smart" and history and not row.get("resynced"))
    if expected == "resume":
        assert "opening" not in row and row["thread_id"] == history[-1]["thread_id"]
    else:
        assert row["thread_id"] not in seen
        seen.add(row["thread_id"])
        first = row["opening"]
        assert 0 < first["prefix_bytes"] < row["request_bytes"]
        assert re.fullmatch("[0-9a-f]{64}", first["prefix_sha256"])
        assert row["sync"]["reused_files"] == row["sync"]["delta_files"] == 0
        if history:
            assert row["checkpoint_verified"] and first["checkpoint_bytes"] > 0
            assert 0 <= first["shared_prefix_bytes"] <= min(first["prefix_bytes"], history[0]["opening"]["prefix_bytes"])
        else:
            assert first["shared_prefix_bytes"] is None and first["checkpoint_bytes"] == 0
        history.clear()


def audit(report, seen, previews, partial=False):
    name, arm = report["project"], report["arm"]
    assert (report["source"], report["archive_sha256"]) == PROJECTS[name][:2]
    assert report["contract_sha256"] == digest(contract(name))
    assert report["schedule_sha256"] == sha(json.dumps(cases(name)))
    assert report["flags"] == STRATEGIES[arm]
    assert report["original_failure"].startswith(f"{kinds(name).count('fix')} failed")
    state = dict(report["initial"])
    series = report["turns"]
    histories = {"planner": [], "executor": []}
    views, depths, reviewed = {}, {}, {}
    for index, row in enumerate(series):
        step, role = row["step"], row["role"]
        assert row["usage"] == usage.normalize_usage(row["usage"])
        assert row["context_tokens"] > 0 and row["context_window"] > 0
        assert row["auto_memory"] == series[0]["auto_memory"]
        assert row["auto_memory"]["counts"]["anchors"] == 2
        assert row["kind"] == ("review" if step > END else kinds(name)[step-1])
        assert row["track"] == ("review" if step > END else SCHEDULE[step-1][0])
        assert row["notes"] == previews[name, max(i for i in REVISIONS if i <= step)]
        if reviewed.get(role) != row["notes"]:
            assert row["checkpoint_verified"]
        history = histories[role]
        dispatch(row, arm, history, series[:index], seen)
        if not history or history[-1].get("host_compacted"):
            views[role], depths[role] = {}, {}
        required, optional = refs(name, step)
        selected = {k: state[k] for k in required + optional if k != NOTES}
        views[role] = audit_context(row, views[role], depths[role], name, step, selected,
                                    references=refs, client_notes=notes, end=END)
        history.append(row)
        if row.get("rejected"):
            assert not row.get("changed") and "output" not in row
            assert row["host_compacted"] and row["resync_allowed"]
            assert row["sync"]["reused_files"] or row["sync"]["delta_files"]
            if not partial or index + 1 < len(series):
                assert series[index + 1]["resynced"] and series[index + 1]["role"] == role
            continue
        reviewed[role] = row["notes"]
        assert row["probe"] == (step > END or (role == "executor" and step == END))
        assert len(row["recall"]) == 4 and all(type(v) is bool for v in row["recall"])
        if role == "executor":
            assert row["access"] == "write" and row["write_files"] == sorted(TARGETS[name])
            assert row["changed"] and row["patch_events"] and row["usage_updates"] >= 2
            assert set(row["output"]) == set(TARGETS[name])
            assert row["changed_files"] == sorted(p for p in TARGETS[name] if state[p] != row["output"][p])
            assert row["changed_files"] == selection(name, step)[0]
            state.update(row["output"])
        else:
            assert row["access"] == "read" and not row["patch_events"] and not row.get("changed")
    accepted = [r for r in series if not r.get("rejected")]
    step, repair = 1, False
    for i, check in enumerate(report["checks"]):
        plan, edit = accepted[2*i:2*i+2]
        assert plan["step"] == edit["step"] == check["step"] == step
        assert plan["role"] == "planner" and edit["role"] == "executor"
        assert plan["repair"] == edit["repair"] == repair
        assert check["locked"] and check["output"] == edit["output"]
        if check["ok"]:
            passed = step if step < END else step + int(report["upstream"].split()[0])
            assert check["result"].startswith(f"{passed} passed")
            if step < END and kinds(name)[step] == "fix":
                assert "1 failed" in check["red"]
            step += 1
        repair = not check["ok"]
    if partial:
        return
    assert step == END + 1 and not repair
    assert len(accepted) == 2*len(report["checks"]) + 1
    assert accepted[-1]["step"] == step and accepted[-1]["phase"] == "REVIEWING"
    assert report["completed"] and report["approved"]
    stats = usage.summarize(series)
    assert stats["overall"] == report["overall"] and stats["by_access"]["write"] == report["writes"]


def expected_notes(tmp_path):
    previews = {}
    for name in TARGETS:
        for step in REVISIONS:
            (tmp_path / JOURNAL).write_bytes(journal(name, step).encode())
            ref, active = role_notes.review(tmp_path, JOURNAL)
            channel, todo = markers(name, step)
            assert active["pending"] == [todo] and active["decisions"][0] == "channel=" + channel
            del ref["path"]
            previews[name, step] = ref
    return previews


def audit_all(data, tmp_path, *, partial=False):
    settings, initial, tasks, seen = {}, {}, {}, set()
    previews = expected_notes(tmp_path)
    assert len(data) == len(TARGETS) * len(STRATEGIES)
    assert {(r["arm"], r["project"]) for r in data} == {(a, n) for a in STRATEGIES for n in TARGETS}
    assert len({r["cli"] for r in data}) == 1
    for report in data:
        name = report["project"]
        assert initial.setdefault(name, report["initial"]) == report["initial"]
        assert all(re.fullmatch("[0-9a-f]{64}", v) for v in report["initial"].values())
        for row in report["turns"]:
            config = tuple(row[k] for k in ("model", "effort", "provider", "context_window"))
            assert settings.setdefault(row["role"], config) == config
            if row["role"] == "planner" and row["kind"] != "fix" and not row["repair"]:
                key = (name, row["step"])
                assert tasks.setdefault(key, row["question_sha256"]) == row["question_sha256"]
        audit(report, seen, previews, partial=partial)


def test_six_isolated_workloads_and_exact_policy_replay(tmp_path):
    data = read()
    # Core modules of 0fc25ae0a86c, installed independently in all three arms.
    assert {r["core_sha256"] for r in data} == {"da44a9f85fbb460cd9aceec20c477d8e34b48113a33cfec23a0836d18e4968c6"}
    audit_all(data, tmp_path)


def test_per_call_table_matches_archive(tmp_path):
    target = tmp_path / "marathon.csv"
    export_calls(read(), target)
    assert target.read_text(encoding="utf-8") == EVIDENCE.with_name(target.name).read_text(encoding="utf-8")


def test_offline_statistics_need_no_installed_test_packages(tmp_path):
    for script, expected in (("marathon_results.py", "all smart 290 94.84 55289273 2846864"),
                             ("strategy_results.py", "smart all 146 96.68 15826480 525025")):
        result = subprocess.run([sys.executable, "-S", Path(__file__).resolve().parents[1] / script],
                                cwd=tmp_path, capture_output=True, text=True, check=True, timeout=30)
        assert expected in result.stdout.splitlines()


def test_payback_counts_retries_and_requires_both_savings_to_last():
    def turn(step, total, misses):
        return dict(step=step, usage=dict(total_tokens=total, uncached_input_tokens=misses))

    sample = {"smart": [turn(i, 10, 4) for i in range(1, 5)],
              "none": [turn(1, 20, 5), turn(2, 5, 1), turn(3, 10, 3), turn(4, 5, 5)]}
    assert payback(sample, "none") is None
    sample["none"].insert(2, turn(3, 7, 4))
    assert payback(sample, "none") == 3


def test_no_overlap_or_lost_attempts_in_matched_cycles():
    data = read()
    assert pre_host_end(data) == 30
    by_role = {}
    for name, role, i, start, end, kind, matched in intervals(data):
        if kind != "cycle":
            continue
        assert matched["smart"][0]["mode"] == "compact"
        prior = by_role.setdefault((name, role), [])
        assert i == len(prior) + 1
        if prior:
            assert prior[-1][1] + 1 == start
        prior.append((start, end))
        for a in STRATEGIES:
            assert matched[a] == rows(data, a, name, role, start, end)
    assert set(by_role) == {(name, role) for name in TARGETS for role in ("planner", "executor")}
    for ordinal in (1, 2):
        collected = combined(data, "cycle", ordinal)
        for a in STRATEGIES:
            expected = []
            for (name, role), spans in by_role.items():
                assert spans[-1][1] == END + int(role == "planner")
                if len(spans) >= ordinal:
                    expected += rows(data, a, name, role, low=spans[ordinal-1][0])
            assert expected and collected[a] == expected
            assert len(set(map(id, expected))) == len(expected)
    matched = shared_writes(data)
    assert {len(series) for series in matched.values()} == {115}
    for attempt in zip(*matched.values()):
        assert len({t["step"] for t in attempt}) == 1
        assert all(t["access"] == "write" and t["mode"] == "resume" and not t.get("rejected")
                   and not t.get("host_compacted") and not t.get("resynced") for t in attempt)


def test_reported_costs_include_all_attempts_and_separate_repeat_rotations():
    data = read()
    assert {a: metrics(rows(data, a)) for a in STRATEGIES} == {
        "none": (304, 94.3, 70_401_970, 4_008_779),
        "fixed": (290, 88.14, 29_131_383, 3_447_453),
        "smart": (290, 94.84, 55_289_273, 2_846_864),
    }
    repeat = combined(data, "cycle", 2)
    assert {a: metrics(group) for a, group in repeat.items()} == {
        "none": (77, 93.17, 20_486_762, 1_398_724),
        "fixed": (71, 88.61, 8_887_531, 1_010_085),
        "smart": (71, 91.60, 11_289_409, 947_051),
    }
    assert metrics([t for t in repeat["none"] if not t.get("rejected")]) == (71, 95.37, 19_224_104, 888_486)
    assert metrics([t for t in rows(data, "none") if not t.get("rejected")]) == (290, 95.87, 67_441_766, 2_782_385)
    for arm, rotations, hosts, deltas, receipts, unpinned in [
        ("none", 0, 14, 562, 299, 3), ("fixed", 34, 0, 521, 288, 0), ("smart", 10, 0, 536, 284, 0)
    ]:
        group = rows(data, arm)
        assert sum(t["mode"] == "compact" for t in group) == rotations
        for field in ("rejected", "host_compacted", "resynced"):
            assert sum(bool(t.get(field)) for t in group) == hosts
        assert sum(len(t["replayed"]) for t in group) == deltas
        assert sum(bool(t.get("checkpoint_verified")) for t in group) == receipts
        accepted = [t for t in group if not t.get("rejected")]
        assert len(accepted) == 290
        assert all(t["revision_ok"] and all(t["recall"]) and not t["stale_echo"] for t in accepted)
        probes = [t for t in accepted if t["probe"]]
        assert len(probes) == 4 and all(t["queue_echo"] for t in probes)
        assert sum(t["desk_echo"] for t in probes) == unpinned
        assert not any(t["desk_echo"] for t in accepted if not t["probe"])


def test_post_trial_repricing_keeps_online_forecasts_and_actual_decisions_separate():
    data = read()
    switches = [t for t in rows(data, "smart") if t["mode"] == "compact"]
    assert all(t["policy"]["reason"] == "host_limit" for t in switches)
    assert reload_error(data) == (10, 414_489, 7.15, 7.39)
    assert reload_error(data, 1) == (6, 253_214, 9.28, 9.67)
    assert forecast_replay(data, "smart") == dict(openings=10, revised=1, error_pct=[7.39, 5.7],
                                                   smart_decisions=286, decisions_changed=0)
    assert forecast_replay(data, "fixed")["error_pct"] == [11.79, 10.68]
    assert forecast_replay(json.loads(PRIOR_EVIDENCE.read_bytes()), "fixed")["error_pct"] == [21.61, 21.23]


def test_every_new_client_check_is_numbered_and_the_next_fix_is_independent():
    assert len(SCHEDULE) == END == 72 and len(set(SCHEDULE)) == END
    for name in TARGETS:
        code = contract(name)
        assert sorted(map(int, re.findall(rb"def test_step(\d+)_", code))) == list(range(1, END + 1))
        assert kinds(name).count("fix") == 12
        assert {selection(name, i)[0][0] for i in range(1, END + 1)} == set(TARGETS[name])
        assert all(kinds(name)[i-1] != "fix" for i,k in enumerate(kinds(name)) if k == "fix")
        assert all(journal(name, i+1).startswith(journal(name, i)) for i in range(1,END))


def test_failure_only_allows_redacted_project_frames(tmp_path):
    import pytest
    from live_role_marathon import failure_text
    project = tmp_path.resolve() / "packaging"
    assert failure_text(project, f"<module 'version' from '{project}/src/packaging/version.py'>") == (
        "<module 'version' from '<project>/src/packaging/version.py'>")
    with pytest.raises(ValueError):
        failure_text(project, f"{project}/src/public.py\n/private/other/local.py")
    assert failure_text(project, "<function f at 0x123aa>") == "<function f>"
