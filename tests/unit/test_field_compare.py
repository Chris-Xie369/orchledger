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
