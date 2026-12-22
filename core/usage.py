"""Token accounting for individual role turns. Pass per-turn deltas only."""
from __future__ import annotations

from typing import Any, Dict, List, Optional


def _count(raw: Dict[str, Any], key: str, alias: str) -> Optional[int]:
    value = raw.get(key, raw.get(alias))
    # JSON booleans must not count as 0 or 1.
    if type(value) is not int or value < 0:
        return None
    if alias in raw and (type(raw[alias]) is not int or raw[alias] != value):
        return None
    return value


def _percentage(cached: Optional[int], inputs: Optional[int]) -> Optional[float]:
    return round(cached / inputs * 100, 2) if inputs and cached is not None else None


def normalize_usage(raw: Dict[str, Any]) -> Dict[str, Any]:
    """Read one turn. Unknown counters stay null, including omitted cache data."""
    if not isinstance(raw, dict):
        raw = {}
    inputs = _count(raw, "input_tokens", "inputTokens")
    cached = _count(raw, "cached_input_tokens", "cachedInputTokens")
    writes = _count(raw, "cache_write_input_tokens", "cacheWriteInputTokens")
    outputs = _count(raw, "output_tokens", "outputTokens")
    reasoning = _count(raw, "reasoning_output_tokens", "reasoningOutputTokens")
    total = _count(raw, "total_tokens", "totalTokens")
    # A disagreement may indicate mixed turn and thread counters.
    if inputs is not None and outputs is not None:
        if total is not None and total != inputs + outputs:
            return normalize_usage({})
        total = inputs + outputs
    elif total is not None and any(n is not None and n > total for n in (inputs, outputs)):
        return normalize_usage({})
    if inputs is None or (cached is not None and cached > inputs):
        cached = None
    if inputs is None or (writes is not None and writes > inputs):
        writes = None
    if outputs is None or (reasoning is not None and reasoning > outputs):
        reasoning = None
    return {
        "input_tokens": inputs,
        "cached_input_tokens": cached,
        "uncached_input_tokens": inputs - cached if inputs is not None and cached is not None else None,
        "cache_write_input_tokens": writes,
        "output_tokens": outputs,
        "reasoning_output_tokens": reasoning,
        "total_tokens": total,
        "cache_hit_pct": _percentage(cached, inputs),
    }


def _aggregate(samples: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Sum each observed counter and weight cache coverage by paired inputs only."""
    totals: Dict[str, Any] = {"turns": len(samples)}
    for key in (
        "input_tokens", "output_tokens", "total_tokens", "cache_write_input_tokens",
        "reasoning_output_tokens", "cached_input_tokens", "uncached_input_tokens",
    ):
        counts = [sample[key] for sample in samples if sample[key] is not None]
        totals[key] = sum(counts) if counts else None

    paired = [s["input_tokens"] for s in samples if s["cached_input_tokens"] is not None]
    totals["measured_turns"] = sum(
        s["input_tokens"] is not None and s["output_tokens"] is not None for s in samples
    )
    totals["cache_measured_turns"] = len(paired)
    totals["cache_measured_input_tokens"] = sum(paired) if paired else None
    totals["cache_hit_pct"] = _percentage(totals["cached_input_tokens"], totals["cache_measured_input_tokens"])
    return totals


def summarize(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Group completed turns in chronological order by role and dispatch mode.

    measured_turns counts full input/output pairs. Cache coverage can be known
    independently, so its own sample count and input denominator are included.
    """
    samples = [normalize_usage(row.get("usage") or {}) for row in rows]
    result = {"overall": _aggregate(samples)}
    # Consecutive planner reviews can resume a thread without changing roles.
    switches = [
        i for i, row in enumerate(rows) if i and row.get("role") and rows[i - 1].get("role")
        and row["role"] != rows[i - 1]["role"] and row.get("mode") == "resume"
    ]
    result["switched_resume"] = _aggregate([samples[i] for i in switches])
    result["switched_write_resume"] = _aggregate([
        samples[i] for i in switches if rows[i].get("access") == "write"
    ])
    for key in ("role", "mode", "access"):
        groups: Dict[str, List[Dict[str, Any]]] = {}
        for row, sample in zip(rows, samples):
            # Earlier versions only supported read-only consultations.
            label = row.get(key) or ("read" if key == "access" else "unknown")
            groups.setdefault(label, []).append(sample)
        result["by_" + key] = {label: _aggregate(group) for label, group in groups.items()}
    return result
