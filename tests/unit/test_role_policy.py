"""Pressure estimates for a single role thread. No live model required."""
import pytest

from core.role_policy import decide


def row(size, cached=97, inputs=100, window=1000, mode="resume"):
    return dict(context_tokens=size, context_window=window, mode=mode,
                usage=dict(input_tokens=inputs, cached_input_tokens=cached))


@pytest.mark.parametrize("budget", [0, -1, True, "100", 1.5])
def test_invalid_explicit_budget(budget):
    with pytest.raises(ValueError):
        decide([], budget)


def test_missing_context_cannot_be_reconstructed_from_turn_totals():
    assert decide([])["reason"] == "warmup"
    assert not decide([row(800)])["compact"]
    assert decide([row(999, mode="start")])["reason"] == "host_limit"
    assert not decide([row(999, mode="compact")])["compact"]
    assert not decide([row(800), row(900, window=None)])["compact"]
    assert not decide([row(800), row(None, inputs=1000000)])["compact"]
    previous = decide([row(None), row(880, cached=0)])
    assert previous["projected_tokens"] is None and not previous["compact"]
    huge = decide([row(300), row(400, inputs=1000000)])
    assert huge["projected_tokens"] == 500 and not huge["compact"]


def test_smaller_of_user_budget_and_reported_window_wins():
    for window, budget in ((1000, 2000), (2000, 1000), (None, 1000), (1000, None)):
        decision = decide([row(810), row(880, window=window)], budget)
        assert decision["budget"] == 1000 and decision["context_window"] == window
        assert decision["projected_tokens"] == 950 and not decision["compact"]
        assert decision["reason"] == "hot_cache"
        assert decide([row(810), row(900, window=window)], budget)["compact"]


def test_cache_threshold_excludes_first_load_and_weights_paired_inputs():
    rows = [row(580, 0, 50000, mode="start"), row(640, 0), row(700, 960, 1000), row(760, None)]
    result = decide(rows)
    assert result["projected_tokens"] == 820
    assert result["cache_hit_pct"] == 87.27 and result["cache_measured_turns"] == 2
    assert not result["compact"] and result["reason"] == "insufficient_samples"
    assert result["resume_uncached_tokens"] is None
    rows[1] = row(640, 30)
    hot = decide(rows)
    assert hot["cache_hit_pct"] == 90 and not hot["compact"]
    recent = decide([row(480), row(520, 0, 50000)] + rows[1:])
    assert recent["cache_hit_pct"] == hot["cache_hit_pct"]
    assert recent["first_uncached_tokens"] != hot["first_uncached_tokens"]
    unknown = decide([row(690), row(760, None)])
    assert unknown["cache_hit_pct"] is None and not unknown["compact"]


def test_growth_smoothing_stops_on_plateau_or_decrease():
    rising = decide([row(799), row(820), row(900)])
    assert rising["growth_tokens"] == 51 and rising["projected_tokens"] == 951
    for size in (910, 900):
        flat = decide([row(750), row(910), row(size, cached=0)])
        assert flat["growth_tokens"] == 0 and not flat["compact"]
    assert decide([row(980), row(980)])["reason"] == "hard_limit"


def test_high_baseline_after_compaction_does_not_cause_repeated_resets():
    first = row(960, mode="compact", window=4000)
    held = decide([first, row(980, window=4000)], 1000)
    assert held["reason"] == "small_gain" and not held["compact"]
    assert decide([first, row(1010, window=4000)], 1000)["compact"]
    # A growing thread that nearly fills the actual host window has priority.
    near = decide([first, row(980)])
    assert near["reason"] == "host_limit" and near["compact"]
    assert not decide([row(990, mode="compact"), row(990)])["compact"]


def test_reload_needs_repeated_misses_and_a_short_payback():
    # Same observed growth and cache coverage, different first-load costs.
    resumed = [row(720, 550, 700), row(770, 600, 750)]
    cheap = decide([row(670, 450, 650, mode="start")] + resumed)
    assert cheap["compact"] and cheap["reason"] == "low_cache"
    assert cheap["first_uncached_tokens"] == 200 and cheap["resume_uncached_tokens"] == 150
    assert cheap["reclaimable_tokens"] == cheap["avoidable_tokens_per_turn"] == 100
    assert cheap["payback_turns"] == 2
    expensive = decide([row(670, 449, 650, mode="start")] + resumed)
    assert not expensive["compact"] and expensive["reason"] == "reload_cost"
    assert expensive["payback_turns"] == 3
    # New prompt material and one miss spike cannot pay for a reload.
    spike = decide([row(670, 450, 650, mode="start"), row(720, 0, 700), row(770, 700, 750)])
    assert spike["avoidable_tokens_per_turn"] == 0 and spike["payback_turns"] is None
    assert spike["reason"] == "reload_cost" and not spike["compact"]


def test_unknown_or_unrepresentative_first_load_does_not_justify_rotation():
    for cold in (row(670, None), row(670, 100), row(None, 0)):
        decision = decide([cold, row(720, 0), row(770, 0)])
        assert not decision["compact"] and decision["reason"] == "insufficient_samples"
    early = decide([row(670, 0), row(750, 0)])
    assert not early["compact"] and early["reason"] == "insufficient_samples"
    small = decide([row(780, 0), row(790, 0), row(800, 0)])
    assert not small["compact"] and small["reason"] == "small_gain"


def test_sudden_growth_before_host_limit_overrides_hot_cache_and_smoothing():
    pressure = decide([row(810), row(820), row(915)])
    assert pressure["projected_tokens"] == 968 and pressure["guard_tokens"] == 1010
    assert pressure["cache_hit_pct"] == 97 and pressure["reason"] == "host_limit"
    assert pressure["compact"]
