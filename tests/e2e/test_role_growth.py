"""Replay public long-task evidence without invoking Codex or checking out Git history."""
import hashlib
import json
from pathlib import Path

from core.role_policy import decide
from core.usage import summarize
from release_index_contract import INDEX, NOTES, SECTIONS


def digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def metrics(group):
    return group["cache_hit_pct"], group["total_tokens"], group["uncached_input_tokens"]


def test_two_long_task_comparisons():
    evidence = Path(__file__).resolve().parents[2] / "docs/evidence/role-040"
    results, source, versions = {}, {}, {}
    samples = []
    for pair in (1, 2):
        groups = json.loads((evidence / f"growth-{pair}.json").read_text(encoding="utf-8"))
        assert set(groups) == {"control", "candidate"}
        assert groups["control"]["facts_sha256"] == groups["candidate"]["facts_sha256"]
        for arm, report in groups.items():
            assert (report["pair"], report["arm"]) == (pair, arm)
            assert report["base"] == "8faf2c7b90fad831ea96e9b85aea59acf64a4fcc"
            assert versions.setdefault(arm, report["build_id"]) == report["build_id"]
            assert report["initial_red"] and report["completed"] and report["approved"]
            assert report["tests"].startswith("180 passed")
            assert report["checks"] == [dict(step=n, ok=True, locked=True) for n in (3, 6, 9)]
            rows = report["turns"]
            assert [t["step"] for t in rows] == [1, 2, 3, 3, 4, 5, 6, 6, 7, 8, 9, 9, 10]
            histories = {"planner": [], "executor": []}
            switches = []
            for t in rows:
                step = t["step"]
                assert t["model"] == "gpt-6.3-astra" and t["provider"] == "openai"
                assert t["context_window"] == 258400 and not t.get("rejected")
                if t["role"] == "executor":
                    assert t["effort"] == "medium" and t["access"] == "write"
                    assert t["patch_events"] and set(t["changed_files"]) == {NOTES, INDEX}
                    assert t["usage_updates"] >= 2 and t["usage"]["total_tokens"] > t["context_tokens"]
                else:
                    assert t["effort"] == "high" and t["access"] == "read"
                    if step <= 9:
                        key = (t["source_sha256"], t["question_sha256"], t["reference_bytes"])
                        assert source.setdefault(step, key) == key
                if step >= 7:
                    assert t["recall"] == {"suite": True, "review": True}
                history = histories[t["role"]]
                policy = t.get("policy")
                if arm == "candidate":
                    assert t["auto_memory"]["sha256"] == report["facts_sha256"]
                    assert t["auto_memory"]["counts"] == dict(requirements=3, decisions=1, pending=2, anchors=2)
                    assert policy == (decide(history) if history else None)
                else:
                    assert t["memory_sha256"] == report["facts_sha256"]
                if history:
                    assert policy["budget"] == policy["context_window"] == 258400
                    if policy["compact"]:
                        switches.append((step, policy["reason"]))
                        assert t["mode"] == "compact" and t["checkpoint_verified"]
                        assert t["thread_id"] != history[-1]["thread_id"]
                        history.clear()
                    else:
                        assert t["mode"] == "resume" and t["thread_id"] == history[-1]["thread_id"]
                else:
                    assert t["mode"] == "start"
                history.append(t)
                if pair == 2 and arm == "candidate":
                    assert t["reference_bytes"] == t["sync"]["sent_bytes"] + t["sync"]["reused_bytes"]
                else:
                    assert "sync" not in t
            if arm == "control":
                assert switches == [(9, "low_cache")]
            elif pair == 1:
                assert switches == [(10, "host_limit")] and rows[10]["policy"]["reason"] == "reload_cost"
            else:
                assert switches == [] and sum(t["sync"]["reused_bytes"] for t in rows) == 379920
            outputs = report["outputs"]
            assert digest(outputs[INDEX]) == "84add19acc26749badbe7389efa26ae20d1165cb14e7da8cd943aba9af306001"
            assert [s.split(" | ")[0] for s in outputs[NOTES].splitlines()[1:]] == ["- " + s[0] for s in SECTIONS]
            final = {name: digest(outputs[name]) for name in (NOTES, INDEX)}
            assert digest(json.dumps(final)) == rows[-1]["source_sha256"]
            stats = results[pair, arm] = summarize(rows)
            assert stats["overall"] == report["overall"] and stats["by_access"]["write"] == report["writes"]
            assert stats["overall"]["measured_turns"] == stats["overall"]["cache_measured_turns"] == 13
            assert stats["switched_write_resume"]["turns"] == 2
            samples.extend(rows)

    assert versions["control"] != versions["candidate"] and len(source) == 9
    assert metrics(results[1, "control"]["overall"]) == (77.47, 1274930, 286933)
    assert metrics(results[1, "candidate"]["overall"]) == (80.32, 1432665, 281658)
    assert metrics(results[2, "control"]["overall"]) == (77.47, 1249198, 281134)
    assert metrics(results[2, "candidate"]["overall"]) == (84.93, 1187669, 178699)
    assert metrics(results[2, "control"]["switched_write_resume"]) == (90.79, 117816, 10784)
    assert metrics(results[2, "candidate"]["switched_write_resume"]) == (95.09, 100109, 4880)
    assert summarize(samples)["overall"]["total_tokens"] == 5144462
