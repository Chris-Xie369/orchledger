"""Audit published role trials from per-turn counters and content digests, offline."""
import hashlib
import json
from pathlib import Path

from core.role_policy import decide
from core.usage import normalize_usage, summarize


ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "docs/evidence/role-040"
CONTROL = "66dbdf0837d824fa2183c565c847f6cf3a7d8bc9"


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def metrics(group):
    return group["cache_hit_pct"], group["total_tokens"], group["uncached_input_tokens"]


def audit(report, arm):
    assert report["arm"] == arm and report["control"] == CONTROL
    assert report["completed"] and report["approved"]
    rows = report["turns"]
    totals = summarize(rows)
    assert totals["overall"] == report["overall"] and totals["by_access"]["write"] == report["writes"]
    assert totals["overall"]["cache_measured_turns"] == totals["overall"]["measured_turns"] == len(rows)
    assert totals["switched_write_resume"]["turns"] == 2
    histories = {"planner": [], "executor": []}
    for t in rows:
        assert t["usage"] == normalize_usage(t["usage"])
        assert t["model"] == "gpt-6.3-astra" and t["provider"] == "openai"
        assert t["context_window"] == 258400 and not t.get("rejected") and not t.get("host_compacted")
        write = t["role"] == "executor"
        assert t["access"] == ("write" if write else "read")
        assert t["effort"] == ("medium" if write else "high")
        if write:
            assert t["patch_events"] and t["changed_files"] and t["usage_updates"] >= 2
        history = histories[t["role"]]
        if history:
            policy = t["policy"]
            if arm == "candidate":
                assert policy["request_bytes"] == t["request_bytes"]
                assert policy == decide(history, request_bytes=t["request_bytes"], writing=write)
            else:
                assert policy == decide(history)
            if policy["compact"]:
                assert t["mode"] == "compact" and t["thread_id"] != history[-1]["thread_id"]
                assert t["checkpoint_verified"]
                history.clear()
            else:
                assert t["mode"] == "resume" and t["thread_id"] == history[-1]["thread_id"]
        else:
            assert t["mode"] == "start"
        history.append(t)
    assert histories["executor"][0]["thread_id"] != histories["planner"][0]["thread_id"]


def test_prediction_on_long_review_then_short_signoff():
    groups = json.loads((EVIDENCE / "forecast.json").read_bytes())
    material = {}
    for arm, report in groups.items():
        audit(report, arm)
        assert report["base"] == "8faf2c7b90fad831ea96e9b85aea59acf64a4fcc"
        assert report["initial_red"] and report["tests"].startswith("180 passed")
        assert report["checks"] == [dict(step=i, ok=True, locked=True) for i in (3, 6, 9)]
        rows = report["turns"]
        assert len(rows) == 13 and all("sync" not in t for t in rows)
        assert [t.get("recall") for t in rows if t["step"] >= 7] == [dict(suite=True, review=True)] * 5
        for t in rows:
            assert t["auto_memory"]["sha256"] == groups["control"]["facts_sha256"]
            if t["role"] == "planner" and t["step"] < 10:
                key = (t["source_sha256"], t["reference_bytes"], t["question_sha256"])
                assert material.setdefault(t["step"], key) == key
        assert len(material) == 9
        final = {name: digest(text) for name, text in report["outputs"].items()}
        assert digest(json.dumps(final)) == rows[-1]["source_sha256"]
    old, new = groups["control"], groups["candidate"]
    assert metrics(old["overall"]) == (81.30, 1444874, 269918)
    assert metrics(new["overall"]) == (83.95, 1654441, 265220)
    before, after = old["turns"][-1], new["turns"][-1]
    assert before["policy"]["reason"] == "host_limit" and before["mode"] == "compact"
    assert before["question_sha256"] == after["question_sha256"]
    assert after["mode"] == "resume" and after["policy"]["forecast_source"] == "request"
    assert after["policy"]["projected_tokens"] - after["context_tokens"] == 38
    assert (before["usage"]["uncached_input_tokens"], after["usage"]["uncached_input_tokens"]) == (19076, 817)


def audit_updates(report):
    rows = report["turns"]
    assert [t["step"] for t in rows] == [1, 1, 2, 2, 3, 3, 4]
    assert [t["role"] for t in rows] == ["planner", "executor"] * 3 + ["planner"]
    previous = {}
    sources = rows[0]["inputs"].copy()
    sources.pop("client.md")
    assert len(sources) == 2
    for i, t in enumerate(rows):
        assert t["revision_ok"] and t["auto_memory"] == rows[0]["auto_memory"]
        assert t["auto_memory"]["counts"]["anchors"] == 2
        assert t["mode"] == ("start" if i < 2 else "resume")
        if i >= 2:
            assert t["recall"] == [True, True]
        inputs = t["inputs"]
        assert {k: inputs[k] for k in sources} == sources
        if t["role"] == "executor":
            assert rows[i - 1]["inputs"] == inputs
            assert set(t["changed_files"]) == {k for k in sources if sources[k] != t["outputs"][k]}
            sources = t["outputs"]
        if i:
            assert (inputs["client.md"] != rows[i - 1]["inputs"]["client.md"]) == (i in (2, 4))
        sync = t["sync"]
        prior = previous.get(t["role"], {})
        assert sync["reused_files"] == sum(prior.get(k) == v for k, v in inputs.items())
        assert sync["reused_files"] + sync["sent_files"] + sync.get("delta_files", 0) == len(inputs)
        if report["arm"] == "candidate":
            assert len(sync["message_sha256"]) == 64
            assert sync["delta_files"] == len(t["replayed"])
            assert bool(t["replayed"]) == bool(t.get("checkpoint_verified")) == (i >= 2)
            for path, proof in t["replayed"].items():
                assert proof["base"] == prior[path] != inputs[path] == proof["rebuilt"]
                assert len(proof["delta"]) == 64
        previous[t["role"]] = inputs


def test_cross_project_development_and_real_failures():
    groups = json.loads((EVIDENCE / "development.json").read_bytes())
    totals, initial = {}, {}
    for arm, reports in groups.items():
        assert {(r["project"], r["pair"]) for r in reports} == {
            (n, i) for n in ("click", "packaging") for i in (1, 2)}
        for report in reports:
            audit(report, arm)
            audit_updates(report)
            name, pair = report["project"], report["pair"]
            spec = ROOT / f"tests/trial_{name}_contract.py"
            assert report["contract_sha256"] == digest(spec.read_text(encoding="utf-8"))
            first = report["turns"][0]
            key = (report["archive_sha256"], first["inputs"], first["question_sha256"])
            assert initial.setdefault((name, pair), key) == key
            checks = report["checks"]
            assert all(c["locked"] for c in checks)
            assert [c["step"] for c in checks if c["ok"]] == [1, 2, 3]
            red = "3 failed" if name == "click" else "2 failed"
            assert report["original_failure"].startswith(red) and checks[0]["red"].startswith(red)
            assert checks[1]["result"].startswith("5 passed")
            assert checks[-1]["result"].startswith("745 passed" if name == "click" else "26954 passed")
            if name == "click" and pair == 1:
                # Concurrent upstream pager tests shared a temporary file. Same code passed serially.
                assert len(checks) == 4 and not checks[-2]["ok"]
                assert checks[-2]["diff_sha256"] == checks[-1]["diff_sha256"]
            else:
                assert len(checks) == 3
        rows = [t for report in reports for t in report["turns"]]
        assert sum(len(t.get("replayed", {})) for t in rows) == (46 if arm == "candidate" else 0)
        totals[arm] = summarize(rows)
        totals[arm]["repair"] = summarize([t for t in rows if t["step"] == 2])["overall"]
    assert metrics(totals["control"]["overall"]) == (75.21, 1536776, 379160)
    assert metrics(totals["candidate"]["overall"]) == (78.58, 1203678, 256207)
    assert metrics(totals["control"]["switched_write_resume"]) == (89.56, 705465, 73250)
    assert metrics(totals["candidate"]["switched_write_resume"]) == (96.38, 522212, 18767)
    assert metrics(totals["control"]["repair"]) == (82.36, 488876, 85765)
    assert metrics(totals["candidate"]["repair"]) == (93.38, 351730, 23142)
