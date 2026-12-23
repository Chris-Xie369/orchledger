"""Archive the redacted long runs and audit each measured smart replacement."""
from __future__ import annotations

import argparse
from collections import Counter
import csv
import gzip
import hashlib
import json
from pathlib import Path
import tempfile

from strategy_results import ARMS as STRATEGIES, EVIDENCE as PRIOR_EVIDENCE, PROJECT_NAMES, archive, metrics
from core import role_policy

ROOT = Path(__file__).resolve().parents[1] / "docs/evidence/role-040"
EVIDENCE = ROOT / "marathon.json.gz"
END = 72


def source_tree(root):
    result = {}
    for path in root.rglob("*"):
        local = path.relative_to(root)
        if set(local.parts).intersection((".orch", ".pytest_cache", "__pycache__")):
            continue
        assert not path.is_symlink()
        if path.is_file():
            result[local.as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return result


def verify_trees(trial):
    """Compare every project file against the prepared upstream tree before redaction."""
    from live_role_marathon import END as cycles, JOURNAL, NOTES, TARGETS, contract, digest, journal, notes
    from live_role_strategies import PROJECTS, SPEC

    assert END == cycles and tuple(TARGETS) == PROJECT_NAMES
    for name, targets in TARGETS.items():
        original = source_tree(trial / ("original-" + name) / PROJECTS[name][0])
        assert original[SPEC] == digest(contract(name))
        for arm in STRATEGIES:
            report = json.loads((trial / arm / (name + ".json")).read_bytes())
            actual = source_tree(trial / arm / name)
            assert actual.keys() - original.keys() == {JOURNAL, NOTES, "plan.json"}
            assert {p for p, sha in original.items() if actual[p] != sha} == set(targets)
            assert report["checks"][-1]["output"] == {p: actual[p] for p in targets}
            assert actual[JOURNAL] == digest(journal(name, END).encode())
            assert actual[NOTES] == digest(notes(name, END).encode())


def save_archive(trial, target):
    from live_role_marathon import REVISIONS, desk, markers

    if not __debug__:
        raise ValueError("Enable assertions for redaction checks.")
    verify_trees(trial)
    with tempfile.TemporaryDirectory() as d:
        plain = Path(d) / "trial.json"
        archive(trial.resolve(), plain)
        data = plain.read_bytes()
    for project in PROJECT_NAMES:
        hidden = [desk(project)] + [code for i in REVISIONS for code in markers(project, i)]
        assert all(token.encode() not in data for token in hidden)
    payload = gzip.compress(data, mtime=0)
    assert gzip.decompress(payload) == data
    with target.open("xb") as f:
        f.write(payload)


def read(path=EVIDENCE):
    if path.is_dir():
        return [json.loads((path / arm / (name + ".json")).read_bytes()) for arm in STRATEGIES for name in PROJECT_NAMES]
    return json.loads(gzip.decompress(path.read_bytes()))


def rows(data, arm, project=None, role=None, low=1, high=END + 1):
    return [t for r in data if r["arm"] == arm and (not project or r["project"] == project)
            for t in r["turns"] if low <= t["step"] <= high and (not role or t["role"] == role)]


def export_calls(data, path):
    fields = ("step", "role", "kind", "mode", "thread_id", "context_window", "context_tokens",
              "request_bytes", "usage_updates")
    counters = ("input_tokens", "cached_input_tokens", "output_tokens", "total_tokens",
                "uncached_input_tokens", "cache_hit_pct")
    with path.open("x", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(["project", "arm", *fields, *counters, "reason", "host_compacted", "rejected", "repair",
                         "resynced", "receipt", "replayed", "revision_ok", "recall", "stale_echo",
                         "queue_probe", "desk_probe"])
        for r in data:
            for t in r["turns"]:
                writer.writerow([r["project"], r["arm"], *(t[k] for k in fields),
                                 *(t["usage"][k] for k in counters), t.get("policy", {}).get("reason"),
                                 *(int(bool(t.get(k))) for k in ("host_compacted", "rejected", "repair", "resynced")),
                                 t.get("checkpoint_verified"), len(t["replayed"]), t.get("revision_ok"),
                                 sum(t["recall"]) if "recall" in t else None, t.get("stale_echo"),
                                 t.get("queue_echo") if t.get("probe") else None,
                                 t.get("desk_echo") if t.get("probe") else None])


def intervals(data):
    """Align by project, role and milestone. Never silently discard paid retries."""
    for name in PROJECT_NAMES:
        for role in ("planner", "executor"):
            series = rows(data, "smart", name, role)
            switches = [t for t in series if t["mode"] == "compact"]
            for i, event in enumerate(switches):
                start = event["step"]
                end = switches[i + 1]["step"] - 1 if i + 1 < len(switches) else max(t["step"] for t in series)
                if start > end:
                    raise ValueError("Two switches within one milestone require per-attempt alignment.")
                for interval, low, limit in [("opening", start, start), ("first3", start, start + 2),
                                             ("next3", start + 1, start + 3), ("cycle", start, end)]:
                    if limit > end:
                        continue
                    groups = {a: rows(data, a, name, role, low, limit) for a in STRATEGIES}
                    if any({t["step"] for t in group} != set(range(low, limit + 1))
                           for group in groups.values()):
                        raise ValueError("Incomplete matched interval")
                    yield (name, role, i + 1, low, limit, interval, groups)


def combined(data, interval, ordinal=1):
    groups = {a: [] for a in STRATEGIES}
    for name, role, i, start, end, kind, matched in intervals(data):
        if kind == interval and i >= ordinal:
            for arm in STRATEGIES:
                groups[arm].extend(matched[arm])
    return groups


def reload_error(data, min_samples=0):
    """Price only measured replacements with a forecast, including cache misses from tools."""
    samples = []
    for t in rows(data, "smart"):
        price = t.get("policy", {}).get("benefit", {}).get("reload")
        if t["mode"] == "compact" and price and price["samples"] >= min_samples:
            samples.append((t["usage"]["uncached_input_tokens"], price))
    actual = sum(v for v, _ in samples)
    if not actual:
        return None
    return (len(samples), actual, *(round(100 * sum(abs(v - p[key]) for v, p in samples) / actual, 2)
                                   for key in ("uncalibrated_tokens", "expected_tokens")))


def forecast_replay(data, arm):
    """Reprice actual openings from preceding observations only. Never estimate usage savings."""
    results = []
    changed = considered = 0
    for report in data:
        if report["arm"] != arm:
            continue
        prior = []
        active = {"planner": [], "executor": []}
        for t in report["turns"]:
            history = active[t["role"]]
            observed = t.get("policy")
            if observed or (history and t["mode"] == "compact"):
                samples = role_policy.openings(prior, history[-1])
                # Fixed schedules never sized a resume. Use the actual replacement
                # length as a common proxy for both estimates in that case.
                args = dict(request_bytes=observed["request_bytes"] if observed else t["request_bytes"],
                            compact_bytes=observed["benefit"]["compact_bytes"] if observed else t["request_bytes"],
                            writing=t["role"] == "executor")
                new = role_policy.decide(history, **args, rebuilds=samples)
                if observed:
                    considered += 1
                    changed += int(new["compact"] != observed["compact"])
                if t["mode"] == "compact":
                    old = observed or role_policy.decide(history, **args, rebuilds=[
                        {k: s[k] for k in ("request_bytes", "usage")} for s in samples])
                    results.append((t["usage"]["uncached_input_tokens"],
                                    old["benefit"]["reload"]["expected_tokens"],
                                    new["benefit"]["reload"]["expected_tokens"]))
            if t["mode"] != "resume":
                history.clear()
            history.append(t)
            prior.append(t)
    if not results:
        return None
    actual = sum(t[0] for t in results)
    return dict(openings=len(results), revised=sum(a != b for _, a, b in results),
                error_pct=[round(sum(abs(t[i] - t[0]) for t in results) * 100 / actual, 2) for i in (1, 2)],
                smart_decisions=considered, decisions_changed=changed)


def pre_host_end(data):
    """Last common complete milestone before any native compaction."""
    return min((t["step"] - 1 for r in data for t in r["turns"] if t.get("host_compacted")),
               default=END + 1)


def shared_writes(data):
    """Compare ordinary returns to the same writer across identical milestones."""
    groups = {a: [] for a in STRATEGIES}
    for name in PROJECT_NAMES:
        series = {a: rows(data, a, name, "executor") for a in STRATEGIES}
        for step in range(1, END + 1):
            matches = {a: [t for t in s if t["step"] == step] for a, s in series.items()}
            if any(len(ts) != 1 or ts[0]["mode"] != "resume" or ts[0].get("host_compacted")
                   or ts[0].get("rejected") or ts[0].get("resynced") for ts in matches.values()):
                continue
            for arm, turns in matches.items():
                groups[arm].extend(turns)
    return groups


def payback(groups, baseline):
    """First milestone with both cumulative counters lower until this cycle ends."""
    costs = {}
    for arm in ("smart", baseline):
        per_step = {}
        for t in groups[arm]:
            total, misses = per_step.get(t["step"], (0, 0))
            per_step[t["step"]] = (total + t["usage"]["total_tokens"],
                                   misses + t["usage"]["uncached_input_tokens"])
        costs[arm] = per_step
    if costs["smart"].keys() != costs[baseline].keys():
        raise ValueError("Inconsistent comparison windows.")
    total = misses = 0
    since = None
    for step in sorted(costs["smart"]):
        total += costs[baseline][step][0] - costs["smart"][step][0]
        misses += costs[baseline][step][1] - costs["smart"][step][1]
        if total <= 0 or misses <= 0:
            since = None
        elif since is None:
            since = step
    return since


def summary(data):
    print("scope strategy calls weighted_hit_pct total_tokens uncached_input_tokens")
    prefix = pre_host_end(data)
    writers = shared_writes(data)
    for a in STRATEGIES:
        group = rows(data, a)
        for scope, subset in [
            ("all", group), (f"before_host_1-{prefix}", rows(data, a, high=prefix)),
            ("accepted", [t for t in group if not t.get("rejected")]),
            ("rejected", [t for t in group if t.get("rejected")]),
            ("resynced", [t for t in group if t.get("resynced")]),
            ("same_writer", writers[a]),
            *((n, rows(data, a, n)) for n in PROJECT_NAMES),
            *((s, rows(data, a, role=s)) for s in ("planner", "executor")),
            *((k, [t for t in group if t["kind"] == k]) for k in ("feature", "change", "fix", "review")),
            *((m, [t for t in group if t["mode"] == m]) for m in ("start", "compact", "resume")),
        ]:
            if subset:
                print(scope, a, *metrics(subset))
        print("host", a, sum(bool(t.get("host_compacted")) for t in group),
              "rejected", sum(bool(t.get("rejected")) for t in group),
              "repairs", sum(t["repair"] for t in group))
        accepted = [t for t in group if not t.get("rejected")]
        print("recall", a, sum(sum(t["recall"]) for t in accepted), 4 * len(accepted),
              "stale", sum(t["stale_echo"] for t in accepted), "revision", sum(t["revision_ok"] for t in accepted),
              "queue", sum(t["queue_echo"] for t in accepted if t["probe"]),
              "desk", sum(t["desk_echo"] for t in accepted if t["probe"]))
        print("swaps", a, Counter(t.get("policy", {}).get("reason", "fixed") for t in group if t["mode"] == "compact"))
        print("evidence", a, "receipts", sum(bool(t.get("checkpoint_verified")) for t in group),
              "deltas", sum(len(t["replayed"]) for t in group),
              "with_deps", sum(bool(t["sync"]["dependency_paths"]) for t in group),
              "excluded", sum(t["sync"]["excluded_files"] for t in group))
    for report in data:
        if report["arm"] != "smart":
            continue
        for t in report["turns"]:
            if t["mode"] != "compact":
                continue
            p = t["policy"]
            print("smart_open", report["project"], t["role"], t["step"], p["reason"], p["context_tokens"],
                  t["context_tokens"], p["benefit"].get("reload"), *metrics([t]))
    for threshold in (0, 1, 2):
        print("reload samples >=", threshold, "n, actual, original WAPE %, calibrated WAPE %",
              reload_error(data, threshold))
    for arm in ("smart", "fixed"):
        print("offline reprice", arm, forecast_replay(data, arm))
    print("offline reprice fixed 36", forecast_replay(json.loads(PRIOR_EVIDENCE.read_bytes()), "fixed"))
    for name, role, i, start, end, kind, matched in intervals(data):
        if kind == "cycle":
            print("cycle", name, role, i, start, end, "first sustained lead over none",
                  payback(matched, "none"), "over fixed", payback(matched, "fixed"))
            for a in STRATEGIES:
                print(" ", a, *metrics(matched[a]))
    for ordinal in (1, 2):
        for interval in ("opening", "first3", "next3", "cycle"):
            for a, group in combined(data, interval, ordinal).items():
                if group:
                    print(f"{interval}_starting_with_{ordinal}", a, *metrics(group))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive-from", type=Path)
    parser.add_argument("--evidence", type=Path, default=EVIDENCE)
    parser.add_argument("--csv", type=Path)
    args = parser.parse_args()
    if args.archive_from:
        save_archive(args.archive_from, args.evidence)
    data = read(args.evidence)
    if args.csv:
        export_calls(data, args.csv)
    summary(data)


if __name__ == "__main__":
    main()
