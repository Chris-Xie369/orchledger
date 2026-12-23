"""Opt-in, billable Codex test on an isolated checkout of public OrchLedger 0.3.0.

Requires local Git history with the pinned revision, pytest and a signed-in Codex
CLI. Sends two public source files, a task and handoffs. Does not execute model
output. Only an explicitly selected destination receives a redacted JSON report.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

from live_workspace import scratch, trial_call

ROOT = Path(__file__).resolve().parents[1]
BASE = "8faf2c7b90fad831ea96e9b85aea59acf64a4fcc"
TASK = ("Expose allowed_count and locked_count on active status --brief, preserving full, HALTED and "
        "historical replies. No tools. Reply in English in fewer than 60 words. ")


def experiment(folder: Path, destination: Path) -> None:
    project = folder / "project"
    bundle = folder / "installed"
    subprocess.run(["git", "clone", "--quiet", "--no-checkout", "--no-hardlinks", ROOT, project], check=True)
    env = dict(os.environ, ORCH_SUITE_CONFIG_HOME=str(folder / "orch-config"))

    def run(*cmd, stdin=None, expected=0):
        result = subprocess.run(cmd, cwd=project, env=env, input=stdin, capture_output=True,
                                text=True, encoding="utf-8", timeout=240)
        if result.returncode != expected:
            raise RuntimeError((result.stdout or result.stderr)[-500:])
        return result.stdout

    run("git", "checkout", "--quiet", "--detach", BASE)
    run(sys.executable, ROOT / "scripts/install.py", "install", "--host", "codex", "--dest", bundle)

    def ctl(*args, stdin=None):
        def invoke(*cmd):
            return json.loads(run(sys.executable, bundle / "core/orchctl.py", *cmd, stdin=stdin))
        return trial_call(project, invoke, *args)

    src = "core/orchctl.py"
    test = "tests/unit/test_brief.py"
    reference = project / "baseline.txt"
    reference.write_text("\n".join(f + "\n" + (project / f).read_text(encoding="utf-8") for f in (src, test)),
                         encoding="utf-8")
    with (project / test).open("a", encoding="utf-8") as f:
        f.write('''

def test_active_status_counts(tmp_path):
    ledger.init_run(str(tmp_path), "orch-loop", allowed_write_paths=["app.py"])
    status = json.loads(cli(tmp_path, "status", "--brief"))
    assert (status["allowed_count"], status["locked_count"]) == (1, 0)
    assert "allowed_count" not in json.loads(cli(tmp_path, "status"))
''')
    tests = [sys.executable, "-m", "pytest", "-q"]
    assert "KeyError" in run(*tests, test, "-k", "active_status_counts", expected=1)
    initial = ctl("init", "--mode", "orch-loop", "--lock-test", test, "--allow-write", src)
    run_id = initial["run_id"]
    plan = {
        "schema_version": "1.0.0", "plan_id": "counts", "run_id": run_id,
        "goal": TASK.split(".")[0], "created_at": initial["created_at"],
        "scope": {"allowed_files": [src], "forbidden_files": [], "locked_tests": [test]},
        "steps": [{"id": "1", "title": "Show counts", "files": [src],
                   "changes": "Reuse count projection", "verification": "pytest"}],
        "verification_commands": [{"command": shlex.join(tests + ["tests"]), "required": True, "expected_exit_code": 0}],
        "replan_conditions": [], "negative_constraints": [],
    }
    (project / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
    ctl("scope", "--plan-path", "plan.json")
    rows = []

    def ask(prompt, fresh=False):
        flags = ["--fresh"] if fresh else []
        row = ctl("role", "--context-file", reference.name, *flags, stdin=TASK + prompt)
        assert row["answer"].strip()
        rows.append(row)
        print(len(rows), row["role"], row["mode"], row["model"], row["effort"], row["usage"], flush=True)
        return row["answer"]

    def phase(name):
        ctl("phase", "--to", name, "--brief")

    design = ask("Planner: give a minimal plan and regression checks.")
    phase("EXECUTING")
    change = ask("Executor: return just the replacement Python if line in _print_run, keeping scope first, "
                 "then checking status and state['phase'] not in ledger.TERMINAL_PHASES. Plan: " + design)
    # Compare the proposal to an approved condition. Only the fixed local edit runs.
    path = project / src
    old = '\n    if args.command == "scope":'
    new = '\n    if args.command == "scope" or (args.command == "status" and state["phase"] not in ledger.TERMINAL_PHASES):'
    def condition(line):
        return ast.dump(ast.parse(line.strip() + "\n    pass"))

    matched = False
    for line in change.splitlines():
        if line.strip().startswith("if ") and len(line) <= 512:
            try:
                matched = condition(line) == condition(new)
            except SyntaxError:
                continue
            if matched:
                break
    source = path.read_text(encoding="utf-8")
    assert source.count(old) == 1
    path.write_text(source.replace(old, new), encoding="utf-8")
    diff = run("git", "diff", "--", src)
    assert "passed" in run(*tests, test)
    phase("REVIEWING")
    review = ask("Planner: review this actual patch after targeted tests passed. Proposal: " + change + "\n" + diff)
    phase("PLANNING")
    handoff = ask("Planner: propose a final compatibility check based on this review: " + review)
    phase("EXECUTING")
    question = "Executor: assess backward compatibility. Handoff: " + handoff + "\n" + diff
    ask(question)
    ask(question, fresh=True)
    phase("REVIEWING")
    verified = ctl("verify", "--timeout", "180", "--", *tests, "tests")
    assert verified["ok"] and ctl("audit-tests")["ok"]
    question = "Planner: assess release readiness. Full tests and locked checks passed.\n" + diff
    ask(question)
    ask(question, fresh=True)
    assert ctl("close", "--brief")["phase"] == "COMPLETED"
    report = ctl("usage", "--run-id", run_id, "--details")
    assert report["switched_resume"]["turns"] == 3 and not report["unconfirmed_roles"]
    assert [r["mode"] for r in rows] == ["start", "start", "resume", "resume", "resume", "fresh", "resume", "fresh"]
    assert [r["role"] for r in rows] == ["planner", "executor", "planner", "planner",
                                          "executor", "executor", "planner", "planner"]
    ids = [row["thread_id"] for row in rows]
    assert ids[0] == ids[2] == ids[3] == ids[6] and ids[1] == ids[4] and len(set(ids)) == 4
    assert [row["usage"] for row in rows] == [row["usage"] for row in report["turns"]]
    build = ctl("version")
    report.update(base=BASE, version=build["version"], build_id=build["build_id"],
                  executor_condition_matched=matched, cli=run("codex", "--version").strip(),
                  evidence=verified["evidence"]["evidence_id"], test_result=verified["evidence"]["stdout_summary"].splitlines()[-1])
    for turn in report["turns"]:
        turn["thread_id"] = hashlib.sha256(turn["thread_id"].encode()).hexdigest()[:12]
        turn.pop("turn_id")
    with destination.open("x", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2)
        handle.write("\n")
    for group, count in (("overall", 8), ("switched_resume", 3)):
        stats = report[group]
        if stats["measured_turns"] != count or stats["cache_measured_turns"] != count or not stats["input_tokens"]:
            raise RuntimeError(f"Incomplete {group} token measurement. Partial report saved to {destination}")
    print(report["test_result"], "COMPLETED", report["overall"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", required=True, help="Use real model quota for eight turns")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not __debug__ or args.output.exists() or not args.output.parent.is_dir():
        parser.error("Enable Python assertions and choose an unused file in an existing directory.")
    with scratch() as tmp:
        experiment(tmp, args.output)
