"""Recalculate the documented online results offline, from redacted counters."""
import hashlib
import json
from pathlib import Path

from core.role_policy import decide
from core.usage import summarize


def test_online_role_measurements():
    evidence = Path(__file__).resolve().parents[2] / "docs/evidence/role-040"
    samples = []
    for trial, expected in ((1, 97.79), (2, 97.41)):
        data = json.loads((evidence / f"trial-{trial}.json").read_text(encoding="utf-8"))
        rows = data["turns"]
        assert len(rows) == 8 and not data["unconfirmed_roles"]
        assert data["test_result"].startswith("180 passed")
        ids = [row["thread_id"] for row in rows]
        assert ids[0] == ids[2] == ids[3] == ids[6] and ids[1] == ids[4] and len(set(ids)) == 4
        calculated = summarize(rows)
        assert data["overall"] == calculated["overall"]
        assert calculated["overall"]["measured_turns"] == calculated["overall"]["cache_measured_turns"] == 8
        switched = calculated["switched_resume"]
        assert switched == summarize([rows[2], rows[4], rows[6]])["overall"]
        assert switched["cache_hit_pct"] == expected
        if trial == 2:
            assert data["switched_resume"] == switched and data["executor_condition_matched"]
        samples.append(rows)

    def total(*turns):
        return summarize([rows[i - 1] for rows in samples for i in turns])["overall"]

    assert total(3, 5, 7)["cache_hit_pct"] == 97.59
    assert total(1, 2, 3, 4, 5, 7)["cache_hit_pct"] == 65.95
    assert total(*range(1, 9))["total_tokens"] == 395649
    resume, fresh = total(5, 7), total(6, 8)
    assert round(100 * (1 - resume["uncached_input_tokens"] / fresh["uncached_input_tokens"]), 2) == 97.31
    assert round(100 * (resume["total_tokens"] / fresh["total_tokens"] - 1), 2) == 8.51


def test_paired_long_task_writes_compaction_and_recall():
    evidence = Path(__file__).resolve().parents[2] / "docs/evidence/role-040/paired.json"
    report = json.loads(evidence.read_text(encoding="utf-8"))
    assert report["completed"] and len(report["turns"]) == 32
    results = {}
    pairs = {}
    for arm, count in (("reuse", 7), ("compact", 6)):
        rows = [t for t in report["turns"] if t["arm"] == arm]
        check = report["checks"][arm]
        assert check["verified"] and check["locked"] and check["closed"]
        assert check["tests"].startswith("180 passed")
        assert len(rows) == 16
        for index, row in enumerate(rows):
            cycle, write = 1 + index // 2, index % 2
            assert row["cycle"] == cycle and row["role"] == ("executor" if write else "planner")
            key = (cycle, write)
            hashes = (row["source_sha256"], row["prompt_sha256"])
            assert pairs.setdefault(key, hashes) == hashes and row["expected_file"]
            assert row["patch_events"] == write and row["usage_updates"] == 1 + write
            if write:
                assert row["changed"] and row["write_file"] == "core/orchctl.py"
            if cycle in (5, 8):
                assert row["compatibility_recalled"] and row["design_recalled"] == (arm == "reuse")
            rotate = cycle == 5 and arm == "compact"
            assert row["mode"] == ("start" if cycle == 1 else "compact" if rotate else "resume")
            if cycle > 1:
                assert (rows[index - 2]["thread_id"] != row["thread_id"]) == rotate
        assert len(set(t["thread_id"] for t in rows)) == (2 if arm == "reuse" else 4)
        results[arm] = summary = summarize(rows)
        assert check["overall"] == summary["overall"]
        assert summary["overall"]["cache_measured_turns"] == summary["overall"]["measured_turns"] == 16
        assert summary["switched_write_resume"]["turns"] == count
        assert summary["switched_write_resume"]["cache_hit_pct"] == (97.8 if arm == "reuse" else 98.11)
        assert summary["by_access"]["write"]["turns"] == 8
        assert summarize(rows[8:])["overall"]["total_tokens"] == (385602 if arm == "reuse" else 227591)
        assert summarize(rows[10:])["by_access"]["write"]["cache_hit_pct"] == (97.11 if arm == "reuse" else 97.68)

    def delta(a, b, key):
        return round(100 * (b[key] / a[key] - 1), 2)

    a, b = results["reuse"], results["compact"]
    assert delta(a["overall"], b["overall"], "total_tokens") == -24.43
    assert delta(a["overall"], b["overall"], "uncached_input_tokens") == 9.08
    assert delta(a["by_access"]["write"], b["by_access"]["write"], "total_tokens") == -19.69
    assert delta(a["by_access"]["write"], b["by_access"]["write"], "uncached_input_tokens") == 42.49


def test_smart_multifile_trial():
    import live_role_smart as trial

    evidence = Path(__file__).resolve().parents[2] / "docs/evidence/role-040"
    report = json.loads((evidence / "smart.json").read_text(encoding="utf-8"))
    patches = json.loads((evidence / "smart-patches.json").read_text(encoding="utf-8"))
    assert report["initial_red"] and report["completed"] and report["context_budget"] == 32768
    assert len(report["turns"]) == 24 and len(report["checks"]) == 11
    assert report["base"] == trial.BASE and report["tasks_sha256"] == trial.sha(json.dumps(trial.TASKS))
    assert {r["memory_sha256"] for r in report["turns"]} == {trial.sha(json.dumps(trial.FACTS))}
    assert [(c["arm"], c["step"]) for c in report["checks"] if not c["ok"]] == [("smart", 3)]
    files = ["core/orchctl.py", "core/router.py"]
    results = {}
    for arm, count in (("reuse", 11), ("smart", 13)):
        rows = [r for r in report["turns"] if r["arm"] == arm]
        checks = [c for c in report["checks"] if c["arm"] == arm]
        assert len(rows) == count and report[arm]["closed"] and all(c["locked"] for c in checks)
        assert [c["step"] for c in checks if c["ok"]] == [1, 2, 3, 4, 5]
        assert checks[-1]["tests"].startswith("189 passed")
        assert hashlib.sha256("".join(patches[arm]).encode()).hexdigest() == checks[-1]["diff_sha256"]
        assert [line.strip() for line in patches[arm] if line.startswith("diff --git ")] == [
            f"diff --git a/{name} b/{name}" for name in files]
        histories = {"planner": [], "executor": []}
        rotations = []
        for row in rows:
            history = histories[row["role"]]
            assert row["context_window"] == 258400 and not decide(history)["compact"]
            # The archived trial used the original 80/95% pressure thresholds.
            # Replay the new decision at each observed prefix only. Subsequent
            # turns still belong to the actual thread, not a simulated one.
            policy = row.get("policy")
            assert bool(policy) == (arm == "smart" and bool(history))
            if policy:
                replay = decide(history, report["context_budget"])
                assert {k: replay[k] for k in policy if k not in ("compact", "reason")} == {
                    k: v for k, v in policy.items() if k not in ("compact", "reason")}
                assert not replay["compact"]
                if policy["compact"]:
                    assert policy["reason"] == "projected_limit" and replay["reason"] == "hot_cache"
                    assert policy["projected_tokens"] * 100 >= policy["budget"] * 95
                    assert replay["first_uncached_tokens"] > replay["resume_uncached_tokens"]
                else:
                    assert replay["reason"] == policy["reason"]
            if policy and policy["compact"]:
                assert row["mode"] == "compact" and row["checkpoint_verified"]
                assert row["thread_id"] != history[-1]["thread_id"]
                rotations.append((row["step"], row["role"]))
                history.clear()
            elif history:
                assert row["mode"] == "resume" and row["thread_id"] == history[-1]["thread_id"]
            else:
                assert row["mode"] == "start"
            history.append(row)
            if row["role"] == "executor":
                assert row["changed"] and row["write_files"] == files and row["patch_events"]
                assert row["usage_updates"] >= 2 and set(row["changed_files"]) <= set(files)
            if row["step"] >= 4:
                assert row["recall"] == {"compatibility": True, "design": True}
        assert sum(r["step"] >= 4 for r in rows) == 5 and rows[-1]["approved"]
        assert rotations == ([(3, "executor"), (3, "planner")] if arm == "smart" else [])
        if arm == "smart":
            repair = summarize([r for r in rows if r["step"] == 3][2:])["overall"]
            assert (repair["turns"], repair["total_tokens"], repair["uncached_input_tokens"]) == (2, 63424, 22349)
        results[arm] = stats = summarize(rows)
        assert stats["overall"] == report[arm]["overall"] and stats["overall"]["cache_measured_turns"] == count
        assert stats["by_access"]["write"] == report[arm]["writes"]
        assert stats["switched_write_resume"]["turns"] == 4

    def metrics(group):
        return group["cache_hit_pct"], group["total_tokens"], group["uncached_input_tokens"]

    a, b = results["reuse"], results["smart"]
    assert metrics(a["overall"]) == (85.63, 525635, 75060)
    assert metrics(b["overall"]) == (76.27, 488033, 115012)
    assert metrics(a["switched_write_resume"]) == (96.57, 268427, 9131)
    assert metrics(b["switched_write_resume"]) == (94.33, 215322, 12128)
