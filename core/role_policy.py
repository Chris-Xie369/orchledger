"""Opt-in pressure check before resuming one role thread.

The paired writing trial paid for a cold reload after rotation. Keep effective
caches longer and avoid rotating again when the new baseline is already large.
These margins are heuristics, not measured provider cutoffs.
"""
from __future__ import annotations

from typing import List, Optional

from core import usage


def _positive(value: object) -> Optional[int]:
    return value if type(value) is int and value > 0 else None


def decide(rows: List[dict], budget: Optional[int] = None) -> dict:
    """Inspect completed turns of just this thread, oldest first. No model calls."""
    if budget is not None and _positive(budget) is None:
        raise ValueError("The context budget must be a positive integer.")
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

    # Exclude the first load. A cold start would bias the reuse measurement.
    recent = usage.summarize(rows[max(1, len(rows) - 3):])["overall"]
    hit = recent["cache_hit_pct"]
    threshold = 80 if hit is not None and hit < 90 else 95
    result = dict(budget=limit, context_window=window, context_tokens=current,
                  growth_tokens=growth, projected_tokens=projected, threshold_pct=threshold,
                  cache_hit_pct=hit, cache_measured_turns=recent["cache_measured_turns"])

    def decision(reason: str, compact: bool = False) -> dict:
        return dict(result, compact=compact, reason=reason)

    if len(rows) < 2:
        return decision("warmup")
    if limit is None or current is None:
        return decision("missing_pressure")
    if window and current * 100 >= window * 98 and growth:
        return decision("host_limit", True)
    # A low artificial budget may be smaller than the static system prompt.
    # Wait for enough new history to make a second replacement worthwhile.
    first = _positive(rows[0].get("context_tokens"))
    if rows[0].get("mode") == "compact" and (first is None or (current - first) * 100 < limit * 5):
        return decision("small_gain")
    if current * 100 >= limit * 98:
        return decision("hard_limit", True)
    if growth and projected is not None and projected * 100 >= limit * threshold:
        return decision("low_cache" if threshold == 80 else "projected_limit", True)
    return decision("keep")
