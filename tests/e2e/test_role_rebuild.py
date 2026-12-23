"""Read-only handoff contrast on the exact same frozen source in both versions."""
import json

from core.usage import normalize_usage, summarize
from live_role_rebuild import OLD, QUESTIONS
from live_role_strategies import END, NOTES, TARGETS, notes, sha
from strategy_results import EVIDENCE, metrics


def test_repeated_handoffs_on_identical_snapshots():
    originals = {d["project"]: d for d in json.loads(EVIDENCE.read_bytes()) if d["arm"] == "fixed"}
    reports = json.loads(EVIDENCE.with_name("rebuild.json").read_bytes())
    assert len(reports) == 4 and {(d["arm"], d["project"]) for d in reports} == {
        (arm, name) for arm in ("previous", "current") for name in TARGETS}
    equal, seen = {}, set()
    for report in reports:
        name = report["project"]
        original = originals[name]
        assert report["baseline"] == OLD
        assert report["inputs"] == {**original["checks"][-1]["output"], NOTES: sha(notes(name, END))}
        rows = report["turns"]
        assert len(rows) == len(QUESTIONS)
        assert report["overall"] == summarize(rows)["overall"]
        for i, row in enumerate(rows):
            assert row["mode"] == ("compact" if i else "start") and row["step"] == i + 1
            assert row["role"] == "planner" and row["access"] == "read" and not row["patch_events"]
            assert not row.get("rejected") and not row.get("host_compacted")
            assert row["thread_id"] not in seen
            seen.add(row["thread_id"])
            assert row["usage"] == normalize_usage(row["usage"])
            assert row["recall"] == [True] * 4
            assert row["sync"]["sent_files"] == 3 and not row["sync"]["delta_files"]
            assert bool(row.get("checkpoint_verified")) == bool(i)
            config = tuple(row[key] for key in ("model", "effort", "provider", "context_window",
                                                "question_sha256", "memory_sha256", "sync"))
            assert equal.setdefault((name, i), config) == config
            assert row["auto_memory"]["sha256"] == original["turns"][0]["auto_memory"]["sha256"]
            if report["arm"] == "current" and i:
                opening = row["opening"]
                assert opening["shared_prefix_bytes"] == opening["prefix_bytes"]
                assert opening["prefix_sha256"] == rows[0]["opening"]["prefix_sha256"]
    for arm, expected in [("previous", (8, 4.20, 229768, 219148)), ("current", (8, 10.75, 229566, 204022))]:
        compact = [t for report in reports if report["arm"] == arm for t in report["turns"][1:]]
        assert metrics(compact) == expected
    assert metrics([t for r in reports for t in r["turns"]]) == (20, 7.67, 573349, 527087)
