"""Archive redacted 36-cycle trials or recompute weighted measurements offline."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import build_info, usage  # noqa: E402


EVIDENCE = Path(__file__).resolve().parents[1] / "docs/evidence/role-040/strategies.json"
ARMS = ("none", "fixed", "smart")
PROJECT_NAMES = ("packaging", "click")


def archive(folder, target):
    """Check arm isolation and controller equality before writing any archive."""
    from live_role_strategies import CODES, STRATEGIES, TARGETS, queue_code

    assert tuple(STRATEGIES) == ARMS and tuple(TARGETS) == PROJECT_NAMES
    reports = []
    fingerprint = None
    for arm in ARMS:
        dest = folder / arm / "installed"
        # Per-install hooks contain the absolute path. Compare actual source bytes.
        core = hashlib.sha256()
        for file in sorted((dest / "core").glob("*.py")):
            core.update(file.name.encode() + b"\0" + hashlib.sha256(file.read_bytes()).digest())
        current = core.hexdigest()
        if fingerprint is None:
            fingerprint = current
        assert fingerprint == current
        for project in TARGETS:
            report = json.loads((folder / arm / (project + ".json")).read_bytes())
            assert report["completed"] and report["project"] == project and report["arm"] == arm
            assert report["build_id"] == build_info(dest)["build_id"]
            report["core_sha256"] = current
            reports.append(report)

    def encode(value):
        return json.dumps(value, separators=(",", ":"), ensure_ascii=False)

    blocks = []
    for report in reports:
        meta = {k: v for k, v in report.items() if k not in ("turns", "checks")}
        records = [encode(meta)[:-1]]
        for key in ("turns", "checks"):
            records.append(encode(key) + ":[\n" + ",\n".join(map(encode, report[key])) + "\n]")
        blocks.append(",\n".join(records) + "}")
    data = "[\n" + ",\n".join(blocks) + "\n]\n"
    assert json.loads(data) == reports
    assert not re.search(r'/Users/|/private/|Bearer |API_KEY|"(answer|prompt|turn_id|run_id)"|'
                         r'[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-', data)
    for name, pair in CODES.items():
        assert all(marker not in data for marker in (*pair, queue_code(name)))
    with target.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(data)


def metrics(rows):
    stats = usage.summarize(rows)["overall"]
    assert stats["measured_turns"] == stats["cache_measured_turns"] == len(rows)
    return stats["turns"], stats["cache_hit_pct"], stats["total_tokens"], stats["uncached_input_tokens"]


def slices(reports):
    """A switch back to a writer is a subset of resumes. Do not add overlapping groups."""
    rotations = {(r["project"], t["step"], t["role"]) for r in reports if r["arm"] == "fixed"
                 for t in r["turns"] if t["mode"] == "compact"}
    for arm in ARMS:
        pair = [r for r in reports if r["arm"] == arm]
        rows = [t for r in pair for t in r["turns"]]
        groups = {"all": rows, **{r["project"]: r["turns"] for r in pair}}
        for field in ("role", "kind", "mode"):
            for value in sorted({t[field] for t in rows}):
                groups[value] = [t for t in rows if t[field] == value]
        groups["resume_write"] = [t for t in groups["resume"] if t["role"] == "executor"]
        paired = [(r["project"], t) for r in pair for t in r["turns"]]
        groups["at_rotation"] = [t for p, t in paired if (p, t["step"], t["role"]) in rotations]
        groups["after_rotation"] = [t for p, t in paired if (p, t["step"] - 1, t["role"]) in rotations]
        groups["matched_write"] = [t for p, t in paired if t["role"] == "executor" and t["mode"] == "resume"
                                   and (p, t["step"], t["role"]) not in rotations]
        groups["without_start"] = [t for t in rows if t["mode"] != "start"]
        for low in (1, 9, 17, 25, 33):
            high = min(low + 7, max(t["step"] for t in rows))
            groups[f"{low}-{high}"] = [t for t in rows if low <= t["step"] <= high]
            groups[f"step{low}"] = [t for t in rows if t["step"] == low]
        yield arm, groups


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive-from", type=Path, help="Read a completed live trial directory")
    parser.add_argument("--evidence", type=Path, default=EVIDENCE)
    args = parser.parse_args()
    if args.archive_from:
        if not __debug__:
            parser.error("Enable assertions before exporting.")
        archive(args.archive_from.resolve(), args.evidence)
    reports = json.loads(args.evidence.read_bytes())
    print("strategy scope calls weighted_hit_pct total_tokens uncached_input_tokens")
    for arm, groups in slices(reports):
        for label, subset in groups.items():
            print(arm, label, *metrics(subset))


if __name__ == "__main__":
    main()
