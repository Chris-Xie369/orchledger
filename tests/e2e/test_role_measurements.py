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
