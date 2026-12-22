"""Opt-in pressure check before resuming one role thread.

The paired writing trial paid for a cold reload after rotation. Keep effective
caches longer and avoid rotating again when the new baseline is already large.
These margins are heuristics, not measured provider cutoffs.
"""
from __future__ import annotations

from math import ceil
from statistics import median_low
from typing import List, Optional, Tuple

from core import usage


def _positive(value: object) -> Optional[int]:
    return value if type(value) is int and value > 0 else None


def _reload_cost(rows: List[dict], history: Optional[int], growth: Optional[int]) -> dict:
    """Estimate a break-even time in turns. No predicted savings are billed as usage."""
    cold = usage.normalize_usage(rows[0].get("usage") or {})["uncached_input_tokens"] if rows else None
    recent = rows[max(1, len(rows) - 3):]
    misses = [usage.normalize_usage(row.get("usage") or {})["uncached_input_tokens"] for row in recent]
    # A single cache miss spike should not trigger a reload. A typical write
    # can have multiple requests, so compare entire turns on both sides.
    resume = median_low(misses) if misses and None not in misses else None
    avoidable = payback = None
    if history is not None and resume is not None and growth is not None:
        # New material must still be sent. At most one copy of the removable
        # history is credited per turn even when there were multiple requests.
        avoidable = min(history, max(0, resume - growth))
        if avoidable and cold:
            payback = (cold + avoidable - 1) // avoidable
    return dict(first_uncached_tokens=cold, resume_uncached_tokens=resume,
                reclaimable_tokens=history, avoidable_tokens_per_turn=avoidable,
                payback_turns=payback)


def _forecast(rows: List[dict], size: int, writing: bool, window: Optional[int],
              growth: Optional[int]) -> Tuple[int, int, dict]:
    """Estimate additional context, never billable usage, from the pending message."""
    # Ignore the initial host prompt, resets and non-growing samples. Ratios
    # include replies and tool traffic. Bound their influence on a new message.
    rates = []
    recent = rows[-4:]
    for before, after in zip(recent, recent[1:]):
        start = _positive(before.get("context_tokens"))
        end = _positive(after.get("context_tokens"))
        length = _positive(after.get("request_bytes"))
        if start and end and end > start and length and not after.get("host_compacted"):
            rates.append((end - start) / length)
    rate = min(1.0, max(0.25, median_low(rates))) if rates else 1 / 3
    estimate = ceil(size * rate)
    # Keep the measured trend for similar requests. A short sign-off after a
    # source review, or a large incoming patch, needs its own projection.
    prior = _positive(rows[-1].get("request_bytes"))
    similar = prior is not None and 3 * prior <= 4 * size <= 5 * prior
    if similar and growth is not None:
        projected, source = growth, "history"
        # On the second short request, the two-interval trend can still
        # contain a long source review. Use only the comparable interval.
        earlier = _positive(rows[-2].get("request_bytes"))
        if len(rows) >= 3 and earlier and earlier > 2 * size:
            projected = max(0, rows[-1]["context_tokens"] - rows[-2]["context_tokens"])
    else:
        projected, source = estimate, "request"
    # Leave room for wrapper, output and patch traffic on the actual host.
    # The larger estimate allows different UTF-8 token densities across turns.
    reserve = min(4096, window // 32) if window else 0
    if not writing:
        reserve //= 4
    high_rate = min(1.0, max([rate, *rates]) * 1.25) if rates else 0.5
    guard = max(projected, ceil(size * high_rate)) + reserve
    return projected, guard, dict(request_bytes=size, estimated_request_tokens=estimate,
                                  rate_samples=len(rates), reserve_tokens=reserve,
                                  forecast_source=source)


def decide(rows: List[dict], budget: Optional[int] = None, *, request_bytes: Optional[int] = None,
           writing: bool = False) -> dict:
    """Inspect completed turns of just this thread, oldest first. No model calls."""
    if budget is not None and _positive(budget) is None:
        raise ValueError("The context budget must be a positive integer.")
    if request_bytes is not None and _positive(request_bytes) is None:
        raise ValueError("Request bytes must be a positive integer.")
    latest = rows[-1] if rows else {}
    window = _positive(latest.get("context_window"))
    limit = min((n for n in (budget, window) if n is not None), default=None)
    current = _positive(latest.get("context_tokens"))
    previous = _positive(rows[-2].get("context_tokens")) if len(rows) >= 2 else None
    older = _positive(rows[-3].get("context_tokens")) if len(rows) >= 3 else None

    # Use the last request size, since a single writing turn can make several
    # requests. Smooth over two intervals and stop projecting on a plateau.
    growth = None
    if current is not None and previous is not None:
        growth = max(0, current - previous)
        if growth and older is not None:
            growth = max(0, (current - older + 1) // 2)
    projected = current + growth if current is not None and growth is not None else None
    # Smoothing must not hide a sudden increase close to the actual window.
    guard = max(projected, 2 * current - previous) if (
        projected is not None and current is not None and previous is not None) else None
    forecast: dict = {}
    if request_bytes is not None and current is not None:
        additional, pressure, forecast = _forecast(rows, request_bytes, writing, window, growth)
        if forecast["forecast_source"] == "history" and previous is not None:
            # A similar writing request could repeat a large patch or tool output.
            pressure = max(pressure, current - previous + forecast["reserve_tokens"])
        projected, guard = current + additional, current + pressure
    first = _positive(rows[0].get("context_tokens")) if rows else None
    history = max(0, current - first) if first is not None and current is not None else None

    # Exclude the first load. A cold start would bias the reuse measurement.
    recent = usage.summarize(rows[max(1, len(rows) - 3):])["overall"]
    hit = recent["cache_hit_pct"]
    threshold = 80 if hit is not None and hit < 90 else 95
    result = dict(budget=limit, context_window=window, context_tokens=current,
                  growth_tokens=growth, projected_tokens=projected, threshold_pct=threshold,
                  cache_hit_pct=hit, cache_measured_turns=recent["cache_measured_turns"],
                  guard_tokens=guard, **forecast, **_reload_cost(rows, history, growth))

    def decision(reason: str, compact: bool = False) -> dict:
        return dict(result, compact=compact, reason=reason)

    if window and current and current * 100 >= window * 98 and latest.get("mode") != "compact" and len(rows) == 1:
        return decision("host_limit", True)
    if window and guard and current and guard > current and guard * 100 >= window * 98:
        return decision("host_limit", True)
    if len(rows) < 2:
        return decision("warmup")
    if limit is None or current is None:
        return decision("missing_pressure")
    # A low artificial budget may be smaller than the static system prompt.
    # Wait for enough new history to make a second replacement worthwhile.
    if rows[0].get("mode") == "compact" and (history is None or history * 100 < limit * 5):
        return decision("small_gain")
    if max(current, projected or 0) * 100 >= limit * 98:
        return decision("hard_limit", True)
    if growth and projected is not None and projected * 100 >= limit * threshold:
        if hit is not None and hit >= 90:
            return decision("hot_cache")
        if (recent["cache_measured_turns"] < 2 or not result["first_uncached_tokens"]
                or result["resume_uncached_tokens"] is None or history is None or hit is None):
            return decision("insufficient_samples")
        if history * 100 < limit * 5:
            return decision("small_gain")
        # Only speculate as far ahead as the two or three observed resumes.
        if not result["payback_turns"] or result["payback_turns"] > recent["cache_measured_turns"]:
            return decision("reload_cost")
        return decision("low_cache", True)
    return decision("keep")
