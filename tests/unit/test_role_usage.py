"""Per-turn token counters, cache coverage and role breakdowns."""
import pytest

from core.roles import _delta
from core.usage import normalize_usage, summarize


def test_counters_are_subsets_and_normalization_is_idempotent():
    raw = {
        "inputTokens": 22509, "cachedInputTokens": 22356, "cacheWriteInputTokens": 0,
        "outputTokens": 69, "reasoningOutputTokens": 11, "totalTokens": 22578,
    }
    usage = normalize_usage(raw)
    assert usage == {
        "input_tokens": 22509, "cached_input_tokens": 22356, "cache_write_input_tokens": 0,
        "output_tokens": 69, "reasoning_output_tokens": 11, "total_tokens": 22578,
        "uncached_input_tokens": 153, "cache_hit_pct": 99.32,
    }
    assert normalize_usage(usage) == usage


@pytest.mark.parametrize("value", [None, False, -1, 2.5, "2", 101])
def test_unknown_or_invalid_counters_are_not_hits_or_misses(value):
    usage = normalize_usage({"input_tokens": 100, "cached_input_tokens": value,
                             "output_tokens": 100, "reasoning_output_tokens": value})
    assert usage["total_tokens"] == 200
    for key in ("cached_input_tokens", "uncached_input_tokens", "cache_hit_pct",
                "reasoning_output_tokens", "cache_write_input_tokens"):
        assert usage[key] is None


def test_empty_or_zero_usage_does_not_invent_a_percentage():
    empty = summarize([])
    assert empty["by_mode"] == empty["by_role"] == {}
    assert empty["overall"]["turns"] == 0
    assert empty["overall"]["total_tokens"] is None
    zero = normalize_usage({"inputTokens": 0, "cachedInputTokens": 0, "outputTokens": 0})
    assert zero["total_tokens"] == zero["uncached_input_tokens"] == 0
    assert zero["cache_hit_pct"] is None
    assert normalize_usage({"inputTokens": 100, "cachedInputTokens": 0})["cache_hit_pct"] == 0


def test_grouped_totals_weight_only_paired_cache_observations():
    rows = [
        {"role": "planner", "mode": "start", "usage": {
            "input_tokens": 900, "cached_input_tokens": 180, "output_tokens": 40,
            "cache_write_input_tokens": 50, "cache_hit_pct": 100,
        }},
        {"role": "planner", "mode": "resume", "usage": {
            "inputTokens": 100, "cachedInputTokens": 100, "outputTokens": 10,
        }},
        {"role": "executor", "mode": "resume", "usage": {"inputTokens": 500, "outputTokens": 30}},
        {"role": "executor", "mode": "rebuild", "usage": None},
    ]
    result = summarize(rows)
    overall = result["overall"]
    assert (overall["turns"], overall["measured_turns"], overall["cache_measured_turns"]) == (4, 3, 2)
    assert overall["total_tokens"] == 1580
    assert overall["input_tokens"] == 1500
    assert overall["cache_measured_input_tokens"] == 1000
    assert overall["cached_input_tokens"] == 280
    assert overall["uncached_input_tokens"] == 720
    assert overall["cache_hit_pct"] == 28
    assert overall["cache_write_input_tokens"] == 50
    assert result["by_role"]["planner"]["cache_hit_pct"] == 28
    assert result["by_role"]["executor"]["cache_hit_pct"] is None
    assert result["by_mode"]["resume"]["cache_hit_pct"] == 100
    assert result["by_mode"]["rebuild"]["total_tokens"] is None


def test_thread_totals_and_inconsistent_records_do_not_inflate_usage():
    raw = {"inputTokens": 100, "cachedInputTokens": 10, "outputTokens": 15}
    summary = summarize([
        {"role": "planner", "mode": "resume", "usage": {"total": raw, "last": raw}},
        {"role": "planner", "mode": "resume", "usage": dict(raw, totalTokens=1000)},
        {"role": "planner", "mode": "resume", "usage": {"inputTokens": 4, "totalTokens": 1}},
    ])["overall"]
    assert summary["measured_turns"] == 0
    assert summary["cache_measured_turns"] == 0
    assert summary["cache_hit_pct"] is summary["total_tokens"] is None


def test_missing_output_can_still_have_cache_coverage():
    partial = {"inputTokens": 50, "cachedInputTokens": 40}
    summary = summarize([{"role": "planner", "mode": "resume", "usage": partial}])["overall"]
    assert summary["measured_turns"] == 0
    assert summary["cache_measured_turns"] == 1
    assert summary["cache_hit_pct"] == 80
    assert summary["output_tokens"] is summary["total_tokens"] is None


def test_switches_only_include_resumed_turns_after_a_different_role():
    rows = [
        {"role": role, "mode": mode, "usage": {"inputTokens": 100, "cachedInputTokens": cached}}
        for role, mode, cached in (
            ("planner", "start", 0), ("executor", "start", 0), ("planner", "resume", 98),
            ("planner", "resume", 65), ("executor", "fresh", 0), ("planner", "rebuild", 0),
            ("executor", "resume", None),
        )
    ]
    switched = summarize(rows)["switched_resume"]
    assert (switched["turns"], switched["cache_measured_turns"]) == (2, 1)
    assert switched["cache_hit_pct"] == 98


def test_delta_counts_multiple_requests_and_omits_unreliable_baselines():
    last = {"inputTokens": 100, "cachedInputTokens": 80, "outputTokens": 7}
    now = {"total": {k: v * 3 for k, v in last.items()}, "last": last}
    assert _delta(now, {"total": last})["total_tokens"] == 214
    for baseline in (None, now["total"], {"inputTokens": 400}, {"inputTokens": 201}):
        assert _delta(now, {"total": baseline})["total_tokens"] is None


def test_first_request_cannot_stand_in_for_a_whole_multirequest_turn():
    last = {"inputTokens": 100, "cachedInputTokens": 80, "outputTokens": 7}
    assert _delta({"last": last}, None, single_request=True)["total_tokens"] == 107
    assert _delta({"last": last}, None)["total_tokens"] is None
    assert _delta({"last": last, "total": {"inputTokens": 90}}, None)["input_tokens"] is None
    whole = _delta({"last": last, "total": {k: 2 * v for k, v in last.items()}}, None)
    assert whole["total_tokens"] == 214 and whole["uncached_input_tokens"] == 40
