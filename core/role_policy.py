"""Opt-in pressure check before resuming one role thread.

The paired writing trial paid for a cold reload after rotation. Keep effective
caches longer and avoid rotating again when the new baseline is already large.
These margins are heuristics, not measured provider cutoffs.
"""
from __future__ import annotations

from itertools import combinations
from math import ceil
from statistics import median_high, median_low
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


def openings(rows: List[dict], latest: dict) -> List[dict]:
    """Collect at most four actual rebuilds since this role last started fresh."""
    samples: List[dict] = []
    for row in reversed(rows):
        if row.get("role") != latest.get("role"):
            continue
        if (any(row.get(k) != latest.get(k) for k in (
                "provider", "effort", "model", "access", "write_files", "context_window"))
                or row.get("mode") in ("fresh", "rebuild", "start")
                or row.get("host_compacted") or row.get("rejected")):
            break
        if row.get("mode") == "compact":
            samples.append(row)
            if len(samples) == 4:
                break
    return samples


def _expansion_rate(samples: List[dict], size: int, fallback: float) -> float:
    """Use full openings to price a larger handoff. Small changes are noisy."""
    points: List[Tuple[int, int]] = []
    for row in samples:
        length, total = _positive(row.get("request_bytes")), _positive(row.get("context_tokens"))
        if not length or not total or size - length < 4096:
            return fallback
        points.append((length, total))
    # Compare final context, independent of how much of each opening was cached.
    slopes = [(y2 - y1) / (x2 - x1) for (x1, y1), (x2, y2) in combinations(points, 2)
              if abs(x2 - x1) >= 4096]
    if not slopes or min(slopes) <= 0:
        return fallback
    return min(fallback, max(0.25, median_high(slopes)))


def _calibrate(samples: List[dict], size: int, rate: float, cold: int, baseline: int) -> dict:
    """Normalize actual misses to this payload. A lucky cache hit alone earns no credit."""
    observed: List[Tuple[dict, int, int]] = []
    for row in samples[:4]:
        prior = _positive(row.get("request_bytes"))
        misses = usage.normalize_usage(row.get("usage") or {})["uncached_input_tokens"]
        if prior and misses is not None:
            observed.append((row, prior, misses))
    fallback = max(rate, 1 / 3)
    slope = _expansion_rate([row for row, _, _ in observed], size, fallback)
    costs: List[int] = []
    for _, prior, misses in observed:
        delta = size - prior
        costs.append(max(0, misses + ceil(delta * (slope if delta > 0 else 0.25))))
    # Include expensive reloads immediately. Only give credit for consistently
    # cheaper reloads, capped at 20% of the full estimated context.
    expected = max(ceil(cold * 0.8), median_high(costs)) if costs else baseline
    if len(costs) < 2:
        expected = max(expected, baseline)
    result: dict = dict(samples=len(costs), uncalibrated_tokens=baseline, expected_tokens=expected)
    if slope != fallback:
        result["expansion_tokens_per_byte"] = round(slope, 6)
    return result


def _opportunity(rows: List[dict], policy: dict, size: int) -> dict:
    """When replacement is imminent, prefer a cheaper task boundary.

    Use actual host pressure and recent replacement sizes. A user budget
    alone cannot enable this lookahead.
    """
    sample = rows[-6:]
    measured = [_positive(r.get("policy", {}).get("benefit", {}).get("compact_bytes")) for r in sample]
    sizes = [s for s in measured if s is not None]
    trend = [b["context_tokens"] - a["context_tokens"] for a, b in zip(sample, sample[1:])
             if _positive(a.get("context_tokens")) and _positive(b.get("context_tokens"))]
    limit = policy["context_window"]
    normal = median_low(sizes) if len(sizes) >= 3 else None
    projected = policy["projected_tokens"]
    future = None
    if projected and len(trend) >= 3 and min(trend) >= 0:
        future = projected + 2 * median_low(trend) + policy["reserve_tokens"]
    likely = bool(future and limit and future * 100 >= limit * 98)
    # Insist on a material difference, even for a very small message.
    cheap = bool(normal and normal - size >= max(4096, ceil(normal / 5)))
    return dict(projected_in_three=future, recent_compact_bytes=normal, cheaper_boundary=cheap,
                imminent=likely)


def _benefit(rows: List[dict], policy: dict, compact_bytes: int, rebuilds: Optional[List[dict]]) -> dict:
    """Price the same next task on two threads, followed by typical resumes.

    A turn's last context measures pressure. Its total includes intermediate
    model calls. Estimate that multiplier separately, without treating the
    number of usage notifications as a count of distinct requests.
    """
    result: dict = dict(compact_bytes=compact_bytes, horizon=0, eligible=False,
                  reason="insufficient_samples", resume_total_tokens=None, compact_total_tokens=None,
                  resume_uncached_tokens=None, compact_uncached_tokens=None,
                  total_savings=None, uncached_savings=None)
    if (len(rows) < 3 or not policy["first_uncached_tokens"]
            or not policy["projected_tokens"] or not _positive(rows[0].get("request_bytes"))
            or any(r.get("host_compacted") or r.get("rejected") for r in rows)):
        return result
    recent = rows[-4:]
    multipliers, increases, excess, misses = [], [], [], []
    for prior, row in zip(recent, recent[1:]):
        start, end = _positive(prior.get("context_tokens")), _positive(row.get("context_tokens"))
        sample = usage.normalize_usage(row.get("usage") or {})
        total, miss = sample["total_tokens"], sample["uncached_input_tokens"]
        if not start or not end or start > end or not total or total < end or miss is None:
            return result
        multipliers.append(total / end)
        increases.append(end - start)
        misses.append(miss)
        # Large new inputs cannot be reclaimed by throwing away history.
        excess.append(max(0, miss - (end - start)))
    first = _positive(rows[0].get("context_tokens"))
    if not first:
        return result

    # The first turn already paid for a full load. Adjust it for the actual
    # replacement payload, conservatively crediting shrinkage at the low rate.
    delta = compact_bytes - rows[0]["request_bytes"]
    rate = policy["estimated_request_tokens"] / policy["request_bytes"]
    adjustment = ceil(delta * (max(1 / 3, rate) if delta > 0 else 0.25))
    cold = max(ceil(compact_bytes / 4), first + adjustment)
    warm = policy["projected_tokens"]
    horizon = len(misses)
    typical = median_low(increases)
    factor = median_low(multipliers)
    # Both paths receive the same subsequent changes. Count every input
    # copy for total usage, credit at most one copy for cache misses.
    subsequent = typical * horizon * (horizon - 1) // 2
    resume_total = ceil((warm * horizon + subsequent) * factor)
    compact_total = ceil((cold * horizon + subsequent) * factor)
    miss = median_low(misses)
    next_miss = max(0, miss + warm - policy["context_tokens"] - typical)
    removable = min(miss, median_low(excess), max(0, warm - cold), policy["reclaimable_tokens"])
    # Do not depend on a warm system prefix surviving a thread change.
    reload_miss = max(cold, policy["first_uncached_tokens"] + adjustment)
    if rebuilds is not None:
        result["reload"] = _calibrate(rebuilds, compact_bytes, rate, cold, reload_miss)
        reload_miss = result["reload"]["expected_tokens"]
        result["opportunity"] = _opportunity(rows, policy, compact_bytes)
    resume_misses = min(resume_total, next_miss + (horizon - 1) * miss)
    compact_misses = min(compact_total, reload_miss + (horizon - 1) * (miss - removable))
    total_gain, miss_gain = resume_total - compact_total, resume_misses - compact_misses
    if total_gain * 100 < resume_total * 5:
        reason = "total_cost"
    elif miss_gain <= 0 or miss_gain * 100 < resume_misses * 5:
        reason = "reload_cost"
    else:
        reason = "dual_savings"
    result.update(horizon=horizon, reason=reason, eligible=reason == "dual_savings",
                  compact_context_tokens=cold, turn_multiplier=round(factor, 4),
                  resume_total_tokens=resume_total, compact_total_tokens=compact_total,
                  resume_uncached_tokens=resume_misses, compact_uncached_tokens=compact_misses,
                  total_savings=total_gain, uncached_savings=miss_gain)
    return result


def decide(rows: List[dict], budget: Optional[int] = None, *, request_bytes: Optional[int] = None,
           writing: bool = False, compact_bytes: Optional[int] = None,
           rebuilds: Optional[List[dict]] = None) -> dict:
    """Inspect completed turns of just this thread, oldest first. No model calls."""
    if budget is not None and _positive(budget) is None:
        raise ValueError("The context budget must be a positive integer.")
    if request_bytes is not None and _positive(request_bytes) is None:
        raise ValueError("Request bytes must be a positive integer.")
    if compact_bytes is not None and (_positive(compact_bytes) is None or request_bytes is None):
        raise ValueError("A replacement estimate requires two positive message sizes.")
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
    if compact_bytes is not None:
        result["benefit"] = _benefit(rows, result, compact_bytes, rebuilds)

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
    if compact_bytes is not None:
        benefit = result["benefit"]
        if growth and benefit["eligible"] and history and history * 100 >= limit * 5:
            return decision("dual_savings", True)
        opportunity = benefit.get("opportunity", {})
        if (opportunity.get("imminent") and opportunity["cheaper_boundary"] and growth
                and benefit["total_savings"] > 0 and history and history * 100 >= limit * 5):
            return decision("window_opportunity", True)
        if growth and projected is not None and projected * 100 >= limit * threshold:
            return decision("small_gain" if benefit["eligible"] else benefit["reason"])
        return decision("keep")
    # Replay older records for which the replacement message was never sized.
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
