"""Offline audit of the 20-cycle coding trials.

The live observer verifies bytes before discarding the public source snapshots.
Here we check digest continuity, policy replay and availability of each reading.
Recall and revision booleans are observations, not assumed successes.
"""
import hashlib
import json
from pathlib import Path
import re

from core.role_delta import MAX_CHAIN
from core.role_policy import decide
from core.usage import normalize_usage, summarize
from live_role_endurance import BASELINE, NOTES, PROJECTS, ROTATE, SCENARIOS, TARGET, notes


ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "docs/evidence/role-040/endurance.json"


def digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def audit_policy(row, history, candidate):
    scheduled = row["step"] in ROTATE and not row["repair"]
    assert row["scheduled"] == scheduled
    if not history or scheduled:
        assert row["mode"] == ("compact" if scheduled else "start")
        assert "policy" not in row
    else:
        policy = row["policy"]
        size = policy["benefit"]["compact_bytes"] if candidate else None
        assert policy == decide(history, request_bytes=policy["request_bytes"], compact_bytes=size,
                                writing=row["role"] == "executor")
        assert row["mode"] == ("compact" if policy["compact"] else "resume")
        if row["mode"] == "resume":
            assert row["request_bytes"] == policy["request_bytes"]
        elif candidate:
            assert row["request_bytes"] == size
    if row["mode"] == "compact":
        assert row["checkpoint_verified"]


def audit_views(row, previous, depths, candidate):
    sync, inputs, proofs = row["sync"], row["inputs"], row["replayed"]
    assert re.fullmatch("[a-f0-9]{64}", sync["message_sha256"])
    if candidate:
        assert sync["source_sha256"] == inputs
        view = sync["view_sha256"]
        assert view.keys() == inputs.keys() and view[NOTES] == inputs[NOTES]
        assert sync["focused_files"] == sum(view[k] != v for k, v in inputs.items())
        assert bool(sync["focused_files"]) == (sync["omitted_bytes"] > 0)
        assert sync["source_bytes"] - sync["omitted_bytes"] == (
            sync["sent_bytes"] + sync["reused_bytes"] + sync["delta_source_bytes"])
    else:
        assert "view_sha256" not in sync and "source_sha256" not in sync
        view = inputs
    assert all(re.fullmatch("[a-f0-9]{64}", value) for value in view.values())
    reused = {path for path in view if view[path] == previous.get(path)}
    assert sync["reused_files"] == len(reused)
    assert sync["delta_files"] == len(proofs)
    assert sync["sent_files"] == len(view) - len(reused) - len(proofs)
    labels = sum(len(("Current reference " + json.dumps(path) + "\n").encode()) for path in proofs)
    assert sync["saved_bytes"] == sync["delta_source_bytes"] + labels - sync["delta_bytes"]
    if proofs:
        assert row["checkpoint_verified"] and sync["saved_bytes"] > 0
    for path, proof in proofs.items():
        assert proof["base"] == previous[path] != view[path] == proof["rebuilt"]
        assert re.fullmatch("[a-f0-9]{64}", proof["delta"])
        depths[path] += 1
        assert depths[path] <= MAX_CHAIN
    for path in view.keys() - reused - proofs.keys():
        depths[path] = 0
    return view


def audit_turns(report):
    name, rows = report["project"], report["turns"]
    end = report.get("milestones", 20)
    target = TARGET[name]
    source = rows[0]["inputs"][target]
    candidate = report["arm"] == "candidate"
    histories = {"planner": [], "executor": []}
    views, depths, seen = {}, {}, set()
    for row in rows:
        assert row["usage"] == normalize_usage(row["usage"])
        assert row["usage"]["cache_hit_pct"] is not None
        assert row["usage"]["total_tokens"] >= row["context_tokens"] > 0
        assert not row.get("rejected")
        assert row["auto_memory"] == rows[0]["auto_memory"] and row["auto_memory"]["counts"]["anchors"] == 2
        assert type(row["revision_ok"]) is bool
        assert len(row["recall"]) == 2 and all(type(answer) is bool for answer in row["recall"])
        step, role, thread = row["step"], row["role"], row["thread_id"]
        assert row["kind"] == ("review" if step == end + 1 else SCENARIOS[name].KINDS[step - 1])
        assert row["inputs"] == {target: source, NOTES: digest(notes(name, min(step, end)))}
        if role == "executor":
            assert row["access"] == "write" and row["patch_events"] and row["usage_updates"] >= 2
            assert row["changed"] and row["changed_files"] == row["write_files"] == [target]
            assert row["output"] != source and re.fullmatch("[a-f0-9]{64}", row["output"])
            source = row["output"]
        else:
            assert row["access"] == "read" and not row["patch_events"]
        history = histories[role]
        audit_policy(row, history, candidate)
        if row["mode"] == "resume":
            assert thread == history[-1]["thread_id"]
        else:
            assert thread not in seen
            seen.add(thread)
            history.clear()
        if not history or history[-1].get("host_compacted"):
            views[role], depths[role] = {}, {}
        views[role] = audit_views(row, views[role], depths[role], candidate)
        history.append(row)


def audit_checks(report):
    rows, checks = report["turns"], report["checks"]
    end = report.get("milestones", 20)
    kinds = SCENARIOS[report["project"]].KINDS
    assert report["original_failure"].startswith(f"{kinds.count('fix')} failed")
    assert len(rows) == 2 * len(checks) + 1
    step, repair = 1, False
    for i, check in enumerate(checks):
        planner, executor = rows[2 * i:2 * i + 2]
        assert (planner["role"], executor["role"]) == ("planner", "executor")
        assert step == planner["step"] == executor["step"] == check["step"]
        assert planner["repair"] == executor["repair"] == repair
        assert check["locked"] and check["output"] == executor["output"]
        if check["ok"]:
            passed = step if step < end else step + int(report["upstream"].split()[0])
            assert check["result"].startswith(f"{passed} passed")
            if step < end and kinds[step] == "fix":
                assert "failed" in check["red"]
            step += 1
        else:
            assert "failed" in check["result"] or "error" in check["result"]
        repair = not check["ok"]
    assert step == rows[-1]["step"] == end + 1 and rows[-1]["role"] == "planner"
    assert rows[-1]["phase"] == "REVIEWING" and report["approved"] and report["completed"]
    for role in ("planner", "executor"):
        assert [t["step"] for t in rows if t["role"] == role and t["scheduled"]] == [i for i in ROTATE if i <= end]


def test_paired_endurance():
    groups = json.loads(EVIDENCE.read_bytes())
    assert set(groups) == {"control", "candidate"}
    initial, model, questions = {}, {}, {}
    for arm, reports in groups.items():
        assert sorted(r["project"] for r in reports) == ["click", "packaging"]
        for report in reports:
            name, rows = report["project"], report["turns"]
            assert report["arm"] == arm and report["control"] == BASELINE
            assert (report["source"], report["archive_sha256"]) == PROJECTS[name][:2]
            contract = ROOT / f"tests/endurance_{name}.py"
            assert report["contract_sha256"] == digest(contract.read_text(encoding="utf-8"))
            first = rows[0]
            start = (report["cli"], first["inputs"], first["auto_memory"]["sha256"])
            assert initial.setdefault(name, start) == start
            for row in rows:
                settings = (row["provider"], row["model"], row["effort"], row["context_window"])
                assert model.setdefault(row["role"], settings) == settings
                # Repairs include real diagnostics. Executor prompts include independent planner answers.
                if row["role"] == "planner" and row["kind"] != "fix" and not row["repair"]:
                    question = row["question_sha256"]
                    assert questions.setdefault((name, row["step"]), question) == question
            audit_turns(report)
            audit_checks(report)
            stats = summarize(rows)
            assert stats["overall"] == report["overall"] and stats["by_access"]["write"] == report["writes"]
            assert stats["overall"]["measured_turns"] == stats["overall"]["cache_measured_turns"] == len(rows)


def metrics(rows):
    result = summarize(rows)["overall"]
    return result["cache_hit_pct"], result["total_tokens"], result["uncached_input_tokens"]


def test_initial_comparison_includes_cold_starts_and_rotations():
    groups = json.loads(EVIDENCE.read_bytes())
    for arm, expected in (("control", (87.76, 3729078, 454595)), ("candidate", (87.73, 3724463, 454969))):
        rows = [t for rep in groups[arm] for t in rep["turns"]]
        assert metrics(rows) == expected
        assert len(rows) == 82 and sum(t["mode"] == "compact" for t in rows) == 8
        assert sum(t["scheduled"] for t in rows) == 8
        assert sum(t["revision_ok"] and all(t["recall"]) for t in rows) == 82
        assert sum(t.get("checkpoint_verified", False) for t in rows) == 74
        assert sum(len(t["replayed"]) for t in rows) == 112


def test_click_traceback_short_comparison():
    groups = json.loads(EVIDENCE.with_name("refocus.json").read_bytes())
    for arm, expected in (("control", (81.39, 307986, 57065)), ("candidate", (82.83, 247640, 42292))):
        report, = groups[arm]
        assert report["project"] == "click" and report["milestones"] == 3
        audit_turns(report)
        audit_checks(report)
        assert summarize(report["turns"])["overall"] == report["overall"]
        assert metrics(report["turns"]) == expected
        if arm == "candidate":
            assert all(t["sync"]["focused_files"] == 1 for t in report["turns"])


def forecast_errors(reports):
    """Only compare a forecast if its entire horizon was observed on that thread."""
    samples = []
    for report in reports:
        for role in ("planner", "executor"):
            rows = [t for t in report["turns"] if t["role"] == role]
            for i, row in enumerate(rows):
                forecast = row.get("policy", {}).get("benefit", {})
                horizon = forecast.get("horizon", 0)
                window = rows[i:i+horizon]
                if not horizon or len(window) < horizon or any(
                        t["mode"] != "resume" or t["thread_id"] != row["thread_id"] for t in window):
                    continue
                actual = summarize(window)["overall"]
                samples.append((forecast["resume_total_tokens"], actual["total_tokens"],
                                forecast["resume_uncached_tokens"], actual["uncached_input_tokens"]))
    errors = [round(sum(abs(s[i] - s[i+1]) for s in samples) * 100 / sum(s[i+1] for s in samples), 2)
              for i in (0, 2)]
    return len(samples), *errors


def test_projection_error_does_not_mix_in_forced_replacements_or_missing_turns():
    assert forecast_errors(json.loads(EVIDENCE.read_bytes())["candidate"]) == (26, 5.71, 50.02)


def test_second_click_run_against_original_baseline():
    groups = json.loads(EVIDENCE.read_bytes())
    rerun, = json.loads(EVIDENCE.with_name("click-confirmation.json").read_bytes())["candidate"]
    assert rerun["project"] == "click" and rerun["arm"] == "candidate" and rerun["milestones"] == 20
    audit_turns(rerun)
    audit_checks(rerun)
    stats = summarize(rerun["turns"])
    assert stats["overall"] == rerun["overall"] and stats["by_access"]["write"] == rerun["writes"]
    for arm in groups.values():
        original = next(r for r in arm if r["project"] == "click")
        for key in ("control", "archive_sha256", "contract_sha256", "source", "cli"):
            assert original[key] == rerun[key]
        assert original["turns"][0]["inputs"] == rerun["turns"][0]["inputs"]
        assert original["turns"][0]["auto_memory"]["sha256"] == rerun["turns"][0]["auto_memory"]["sha256"]
        # Match the same requirements, independent of response and failure log text.
        def questions(report):
            return [(t["step"], t["question_sha256"]) for t in report["turns"]
                    if t["role"] == "planner" and not t["repair"] and t["kind"] != "fix"]
        assert questions(original) == questions(rerun)
    assert all(t["sync"]["focused_files"] == 1 for t in rerun["turns"] if t["step"] in (2, 12))


def test_combined_counts_separate_the_rerun_from_the_original_trials():
    first = json.loads(EVIDENCE.read_bytes())
    repeat, = json.loads(EVIDENCE.with_name("click-confirmation.json").read_bytes())["candidate"]
    short = json.loads(EVIDENCE.with_name("refocus.json").read_bytes())
    pair = [repeat, next(r for r in first["candidate"] if r["project"] == "packaging")]
    assert forecast_errors(pair) == (26, 4.61, 38.73)
    updated = [t for r in pair for t in r["turns"]]
    assert metrics(repeat["turns"]) == (88.88, 1919914, 212512)
    assert metrics(updated) == (88.38, 3461939, 400229)
    assert metrics([t for t in updated if t["kind"] == "fix"]) == (94.14, 655425, 38243)
    assert metrics([t for t in updated if t["kind"] == "change"]) == (86.67, 1330808, 176395)
    assert all(t["sync"]["focused_files"] == 1 for t in updated)
    assert sum(t["sync"]["delta_files"] for t in updated) == 112
    assert sum(t["mode"] == "compact" for t in updated) == 8
    assert sum(t.get("checkpoint_verified", False) for t in updated) == 74
    reports = first["control"] + first["candidate"] + short["control"] + short["candidate"] + [repeat]
    all_rows = [t for report in reports for t in report["turns"]]
    assert len(all_rows) == 219 and metrics(all_rows) == (87.64, 9929081, 1221433)
    assert sum(t["sync"]["delta_files"] for t in all_rows) == 291
    assert sum(t["mode"] == "compact" and t["scheduled"] for t in all_rows) == 20
    assert not any(t.get("host_compacted") for t in all_rows)
    assert all(t["revision_ok"] and all(t["recall"]) for t in all_rows)


def test_writable_resumes_and_late_regression_include_both_projects():
    first = json.loads(EVIDENCE.read_bytes())
    repeat, = json.loads(EVIDENCE.with_name("click-confirmation.json").read_bytes())["candidate"]
    updated = [repeat, next(r for r in first["candidate"] if r["project"] == "packaging")]
    for pair, writes, rotation, after in (
        (first["control"], (95.58, 2225678, 97995), (54.50, 148864, 67286), (95.10, 592649, 28871)),
        (updated, (95.79, 2066010, 86459), (33.80, 134375, 88260), (94.39, 536933, 29938)),
    ):
        rows = [t for report in pair for t in report["turns"]]
        resumed = [t for t in rows if t["mode"] == "resume" and t["access"] == "write"]
        assert len(resumed) == 34 and metrics(resumed) == writes
        assert metrics([t for t in rows if t["step"] == 17]) == rotation
        assert metrics([t for t in rows if t["step"] > 17]) == after
