"""Recalculate the documented online results offline, from redacted counters."""
import json
from pathlib import Path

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
