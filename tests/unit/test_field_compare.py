"""Offline checks for the opt-in live trial. Never start an agent in CI."""
from collections import Counter
import json
from pathlib import Path
import subprocess
import sys

import pytest

import field_compare as trial


def test_frozen_cases():
    cases = json.loads(trial.CASES.read_text(encoding="utf-8"))
    assert len(cases) == len({c["id"] for c in cases}) == 14
    assert all(c["prompt"] and len(c["rubric"]) == 2 for c in cases)
    assert Counter(c["target"] for c in cases) == {k: 2 for k in trial.SKILLS | {None, "code"}}
    assert {c["id"] for c in cases if c["target"] == "code"} == set(trial.SOURCES)


def test_requires_explicit_live_flag(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "argv", ["test", str(tmp_path), str(tmp_path / "answers")])
    monkeypatch.setattr(trial, "fingerprint", lambda _: pytest.fail("reached plugin check"))
    with pytest.raises(SystemExit) as exc:
        trial.main()
    assert exc.value.code == 2


def test_never_send_unverified_source(tmp_path):
    project, path, *_ = trial.SOURCES["C1"]
    source = tmp_path / project / path
    source.parent.mkdir(parents=True)
    source.write_text("unexpected input", encoding="utf-8")
    with pytest.raises(ValueError, match="Unexpected source"):
        trial.prompt({"target": "code", "id": "C1"}, tmp_path)


@pytest.mark.parametrize("error", [False, True])
def test_measures_receipts_not_mentions(monkeypatch, error, tmp_path):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    loose = tmp_path / ".agents/skills/loose/SKILL.md"
    loose.parent.mkdir(parents=True)
    loose.touch()
    skills = ["orchledger:" + k for k in trial.SKILLS]
    call = dict(type="tool_use", name="Skill", id="x", input={"skill": skills[0]})
    receipt = dict(type="tool_result", tool_use_id="x", is_error=error)
    init = dict(type="system", subtype="init", tools=["Skill"], skills=skills, model="stub")
    usage = dict(input_tokens=11, output_tokens=5, cache_read_input_tokens=3, cache_creation_input_tokens=0)
    rows = [init, dict(type="assistant", message={"content": [call]}),
            dict(type="user", message={"content": [receipt]}),
            dict(type="result", subtype="success", result=skills[1], usage=usage)]

    def offline(cmd, **kwargs):
        assert cmd[cmd.index("--tools") + 1] == "Skill" and kwargs["timeout"] == 120
        assert cmd[cmd.index("--disallowedTools") + 1] == "Skill(loose)"
        return subprocess.CompletedProcess(cmd, 0, stdout="\n".join(map(json.dumps, rows)))

    monkeypatch.setattr(subprocess, "run", offline)
    event = trial.invoke("test", Path("stub"), "{}")
    assert event["ok"] and event["invoked"] == [skills[0]]
    assert event["used"] == ([] if error else [skills[0]])
    assert event["tokens"] == [11, 3, 0, 5]
    assert not trial.invoke("test", None, "{}")["ok"]
    skills.append("other:diagnose")
    assert not trial.invoke("test", Path("stub"), "{}")["ok"]
    skills.pop()
    init["tools"].append("Write")
    assert not trial.invoke("test", Path("stub"), "{}")["ok"]
    init["tools"].pop()
    del usage["output_tokens"]
    assert not trial.invoke("test", Path("stub"), "{}")["ok"]


def test_published_field_results():
    """Recompute the summary from sanitized measurements only."""
    import hashlib
    from statistics import median

    path = Path(__file__).resolve().parents[2] / "docs/evidence/field-070/measurements.json"
    record = json.loads(path.read_text(encoding="utf-8"))
    cases = trial.CASES.read_text(encoding="utf-8")
    assert record["cases_sha256"] == hashlib.sha256(cases.encode()).hexdigest()
    cases = json.loads(cases)
    pairs = record["pairs"]
    assert [row["case"] for row in pairs] == [case["id"] for case in cases]
    for row in pairs:
        assert not row["A"]["used"]
        for group in ("A", "B"):
            entry = row[group]
            assert set(entry) == {"criteria", "seconds", "tokens", "used", "attempts", "answer_sha256"}
            assert entry["criteria"] in ("00", "01", "10", "11")
            assert set(entry["used"]) <= trial.SKILLS and len(entry["used"]) <= entry["attempts"]
            assert len(entry["tokens"]) == 4 and min(entry["tokens"]) >= 0
            assert entry["seconds"] > 0 and sum(entry["tokens"]) > 0

    def passed(rows, group):
        return sum(row[group]["criteria"] == "11" for row in rows)

    def ratio(measure):
        return round(median(measure(row["B"]) / measure(row["A"]) for row in pairs), 3)

    hits = [c["id"] for c, row in zip(cases[:10], pairs) if c["target"] in row["B"]["used"]]
    assert hits == ["R1", "R2", "H1", "H2", "B1", "S1", "S2", "M1", "M2"]
    assert sum(bool(row["B"]["used"]) for row in pairs[10:12]) == 0
    assert [passed(pairs[:12], arm) for arm in "AB"] == [10, 11]
    assert [passed(pairs[12:], arm) for arm in "AB"] == [2, 2]
    assert ratio(lambda r: r["seconds"]) == 1.425
    assert ratio(lambda r: sum(r["tokens"])) == 2.110
