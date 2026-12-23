"""Staged checks copied into the pinned trial checkout as test_route_contract.py."""
from copy import deepcopy
import json

import pytest

from core import orchctl, router


REQUEST = "Investigate the root cause of this flaky test and race condition."
FULL = {
    "target": "orch-boost",
    "boost_track": "DeepInvestigator",
    "confidence": 0.95,
    "matched_signals": ["flaky", "race-condition", "root-cause"],
    "rationale": "High-difficulty debugging or adversarial engineering signals matched (DeepInvestigator).",
}


def route(capsys, prompt, *flags, code=0):
    try:
        status = orchctl.main(["route", "--prompt", prompt, *flags])
    except SystemExit as error:
        status = error.code
    out = capsys.readouterr()
    assert status == code, out
    if code == 0:
        return json.loads(out.out)


def test_step1_brief_projects_routing_decision(capsys):
    for prompt, target, track in (
        ("", "direct", None),
        ("分步实现", "orch-loop", None),
        (REQUEST, "orch-boost", "DeepInvestigator"),
        ("算法优化", "orch-boost", "DeepCoder"),
    ):
        result = router.classify_intent(prompt)
        before = deepcopy(result)
        brief = router.brief_route(result)
        assert (brief["target"], brief["boost_track"]) == (target, track)
        assert "rationale" not in brief and "matched_signals" not in brief
        assert route(capsys, prompt, "--brief") == brief
        assert result == before


def test_step1_full_route_stays_unchanged(capsys):
    assert router.classify_intent(REQUEST) == FULL
    assert route(capsys, REQUEST) == FULL
    assert route(capsys, "") == {
        "target": "direct", "boost_track": None, "confidence": 0.5,
        "matched_signals": [], "rationale": "Empty prompt defaults to direct handling.",
    }


def test_step2_signal_count_and_exact_band_boundaries():
    for score, band in (
        (0.0, "low"), (0.64999, "low"), (0.65, "medium"),
        (0.84999, "medium"), (0.85, "high"), (1.0, "high"),
    ):
        result = dict(FULL, confidence=score, matched_signals=["b", "a", "b"])
        before = deepcopy(result)
        brief = router.brief_route(result)
        assert brief["signal_count"] == 3
        assert brief["confidence_band"] == band
        assert result == before


def test_step2_cli_summary_matches_helper(capsys):
    for prompt, count, band in (("", 0, "low"), ("hello", 0, "medium"), (REQUEST, 3, "high")):
        summary = route(capsys, prompt, "--brief")
        assert (summary["signal_count"], summary["confidence_band"]) == (count, band)
        assert summary == router.brief_route(router.classify_intent(prompt))


def test_step3_optional_ordered_signal_preview(capsys):
    result = deepcopy(FULL)
    assert "signals" not in router.brief_route(result)
    assert "signals" not in route(capsys, REQUEST, "--brief")
    for limit in (0, 2, 99):
        preview = router.brief_route(result, signal_limit=limit)
        assert preview["signals"] == FULL["matched_signals"][:limit]
        assert preview["signal_count"] == 3
        assert route(capsys, REQUEST, "--brief", "--signal-limit", str(limit)) == preview
    assert result == FULL
    unsorted = dict(FULL, matched_signals=["z", "b", "z", "a"])
    assert router.brief_route(unsorted, signal_limit=3)["signals"] == ["z", "b", "z"]


def test_step3_reject_invalid_signal_limit(capsys):
    with pytest.raises(ValueError):
        router.brief_route(deepcopy(FULL), signal_limit=-1)
    route(capsys, REQUEST, "--brief", "--signal-limit", "-1", code=2)
    route(capsys, REQUEST, "--signal-limit", "0", code=2)
    route(capsys, REQUEST, "--signal-limit", "2", code=2)


def test_step4_raw_confidence_is_opt_in_and_unrounded(capsys):
    result = dict(FULL, confidence=0.84998765)
    assert "confidence" not in router.brief_route(result)
    assert router.brief_route(result, include_confidence=True)["confidence"] == 0.84998765
    assert "confidence" not in route(capsys, REQUEST, "--brief", "--signal-limit", "1")
    actual = route(capsys, REQUEST, "--brief", "--signal-limit", "1", "--include-confidence")
    assert actual["confidence"] == FULL["confidence"]
    assert actual["signals"] == ["flaky"]
    assert actual == router.brief_route(deepcopy(FULL), signal_limit=1, include_confidence=True)


def test_step4_confidence_flag_requires_brief(capsys):
    route(capsys, REQUEST, "--include-confidence", code=2)
    assert route(capsys, REQUEST) == FULL


def test_step5_chinese_labels_and_combined_options(capsys):
    for prompt, target, label in (
        ("", "direct", "直接"),
        ("分步实现", "orch-loop", "规划执行"),
        (REQUEST, "orch-boost", "攻坚"),
        ("并行派发", "orch-swarm", "并行"),
        ("跨阶段", "orch-teamwork", "团队"),
    ):
        result = router.classify_intent(prompt)
        before = deepcopy(result)
        default = router.brief_route(result)
        assert "label" not in default
        assert default["target"] == target
        assert router.brief_route(result, language="zh") == dict(default, label=label)
        assert route(capsys, prompt, "--language", "zh", "--brief") == dict(default, label=label)
        assert result == before
    actual = route(capsys, REQUEST, "--brief", "--language", "zh", "--include-confidence", "--signal-limit", "0")
    assert actual == {
        "target": "orch-boost", "boost_track": "DeepInvestigator", "signal_count": 3,
        "confidence_band": "high", "signals": [], "confidence": 0.95, "label": "攻坚",
    }
    assert actual == router.brief_route(deepcopy(FULL), language="zh", include_confidence=True, signal_limit=0)


def test_step5_reject_unknown_language_or_missing_brief(capsys):
    for invalid in ("en", "ZH", ""):
        with pytest.raises(ValueError):
            router.brief_route(deepcopy(FULL), language=invalid)
        route(capsys, REQUEST, "--brief", "--language", invalid, code=2)
    route(capsys, REQUEST, "--language", "zh", code=2)
    assert route(capsys, REQUEST) == FULL
