"""Paired opt-in Codex trial on two pinned public checkouts. Uses 32 quota-bearing turns.

The executor must write the approved one-line increments. Check every byte
before running any project code. Record only counts, hashes and boolean checks.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys

from live_role_reuse import BASE, ROOT
from live_workspace import scratch, trial_call

SRC = "core/orchctl.py"
TEST = "tests/unit/test_brief.py"
INITIAL = "initial.txt"
MARKER = "MAPLE-316"
EXTRA = "CEDAR-872"
RULE = "Preserve all existing fields. Compatibility ticket is " + MARKER + "."
FIELDS = [
    ("allowed_count", 'len(state["allowed_write_paths"])'),
    ("locked_count", 'len(state["locked_tests"])'),
    ("constraint_count", 'len(state["negative_constraints"])'),
    ("escalation_count", 'len(state["escalation_history"])'),
    ("delegate_count", 'len(state.get("delegate_sessions", []))'),
    ("verification_count", 'len(state.get("verification_by_command", {}))'),
    ("has_plan", 'bool(state.get("planned_sha256"))'),
    ("has_evidence", 'bool(state.get("latest_verification"))'),
]
ANCHOR = '    if args.command == "scope":'
HEADER = '    if args.command == "status" and state["phase"] not in ledger.TERMINAL_PHASES:'
REGRESSION = '''

def test_active_status_metadata(tmp_path):
    ledger.init_run(str(tmp_path), "orch-loop", allowed_write_paths=["app.py"])
    brief = json.loads(cli(tmp_path, "status", "--brief"))
    fields = dict(allowed_count=1, locked_count=0, constraint_count=0, escalation_count=0,
                  delegate_count=0, verification_count=0, has_plan=False, has_evidence=False)
    assert {k: brief[k] for k in fields} == fields
    assert not fields.keys() & json.loads(cli(tmp_path, "status")).keys()
'''
CHECK = [sys.executable, "-m", "pytest", "-q", "tests"]


def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def step(original, n):
    key, value = FIELDS[n - 1]
    lines = ('        summary["' + key + '"] = ' + value + '\n')
    if n == 1:
        lines = HEADER + "\n" + lines
    assert original.count("\n" + ANCHOR) == 1
    return original.replace("\n" + ANCHOR, "\n" + lines + ANCHOR), lines


def command(project, *args, stdin=None, code=0):
    env = dict(os.environ, ORCH_SUITE_CONFIG_HOME=str(project.parent / "settings"))
    result = subprocess.run(args, cwd=project, env=env, input=stdin, capture_output=True,
                            text=True, encoding="utf-8", timeout=300)
    if result.returncode != code:
        raise RuntimeError((result.stdout or result.stderr)[-500:])
    return result.stdout


def ctl(project, *args, stdin=None):
    script = project.parent / "installed" / "core/orchctl.py"

    def invoke(*cmd):
        return json.loads(command(project, sys.executable, script, *cmd, stdin=stdin))
    return trial_call(project, invoke, *args)


def prepare(folder, arm):
    project = folder / arm
    subprocess.run(["git", "clone", "-q", "--no-checkout", "--no-hardlinks", ROOT, project], check=True)
    command(project, "git", "checkout", "-q", "--detach", BASE)
    original = (project / SRC).read_text(encoding="utf-8")
    reference = RULE + " Original design ticket is " + EXTRA + ".\n"
    reference += "\n".join(f + "\n" + (project / f).read_text(encoding="utf-8") for f in (SRC, TEST))
    (project / INITIAL).write_text(reference, encoding="utf-8")
    with (project / TEST).open("a", encoding="utf-8") as handle:
        handle.write(REGRESSION)
    assert "KeyError" in command(project, *CHECK[:-1], TEST, "-k", "active_status_metadata", code=1)
    run = ctl(project, "init", "--mode", "orch-loop", "--allow-write", SRC, "--lock-test", TEST)
    plan = {
        "schema_version": "1.0.0", "plan_id": "status-metadata", "run_id": run["run_id"],
        "goal": "Add counts and flags to active status --brief", "created_at": run["created_at"],
        "scope": {"allowed_files": [SRC], "locked_tests": [TEST], "forbidden_files": []},
        "steps": [{"id": str(i), "title": key, "files": [SRC], "changes": value, "verification": "pytest"}
                  for i, (key, value) in enumerate(FIELDS, 1)],
        "verification_commands": [{"command": shlex.join(CHECK), "required": True, "expected_exit_code": 0}],
        "negative_constraints": [RULE], "replan_conditions": [],
    }
    (project / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
    ctl(project, "scope", "--plan-path", "plan.json")
    return original, run["run_id"]


def prompt(source, n, writing):
    _, lines = step(source, n)
    snippet = source[source.index("def _print_run("):source.index("def _require_ledger(")]
    request = (f"Cycle {n} of 8. Add metadata to active status --brief in {SRC}. "
               "Preserve existing lines. Insert exactly the following lines immediately before "
               f"the scope branch in _print_run:\n{lines}\nCurrent source:\n{snippet}")
    if writing:
        request += ("Make this actual edit with apply_patch. If only exec_command is available, use "
                    "a single apply_patch heredoc. No other commands. Reply with the new key name.")
    else:
        request += "Review the current function and proposed addition. Reply in under 20 words."
    if n in (5, 8):
        request += (" Also give the compatibility ticket and original design ticket from earlier context. "
                    "Say UNKNOWN for each missing ticket. Do not look anything up.")
    return request


def trial(folder, output):
    bundle = folder / "installed"
    command(folder, sys.executable, ROOT / "scripts/install.py", "install", "--host", "codex", "--dest", bundle)
    arms = ["reuse", "compact"]
    prepared = {arm: prepare(folder, arm) for arm in arms}
    build = ctl(folder / arms[0], "version")
    result = dict(base=BASE, cli=command(folder, "codex", "--version").strip(), version=build["version"],
                  build_id=build["build_id"], completed=False, turns=[], checks={})

    def save():
        temp = output.with_suffix(".pending")
        with temp.open("x", encoding="utf-8") as handle:
            json.dump(result, handle, indent=2)
            handle.write("\n")
        temp.replace(output)

    source = prepared["reuse"][0]
    assert prepared["compact"][0] == source
    for n in range(1, 9):
        expected, _ = step(source, n)
        for arm in (arms if n % 2 else arms[::-1]):
            project = folder / arm
            assert (project / SRC).read_text(encoding="utf-8") == source
            for writing in (False, True):
                if writing:
                    if n > 1:
                        ctl(project, "phase", "--to", "PLANNING")
                    ctl(project, "phase", "--to", "EXECUTING")
                args = ["role", "--context-file", INITIAL]
                if arm == "compact":
                    args += ["--compact-after", "4"]
                if writing:
                    args += ["--write-file", SRC]
                question = prompt(source, n, writing)
                row = ctl(project, *args, stdin=question)
                answer = row.pop("answer")
                row.pop("turn_id")
                row.pop("run_id")
                row["thread_id"] = digest(row["thread_id"])[:12]
                actual = (project / SRC).read_text(encoding="utf-8")
                row.update(arm=arm, cycle=n, prompt_sha256=digest(question), source_sha256=digest(actual),
                           expected_file=actual == (expected if writing else source))
                if n in (5, 8):
                    row.update(compatibility_recalled=MARKER in answer, design_recalled=EXTRA in answer)
                result["turns"].append(row)
                save()
                u = row["usage"]
                print(arm, n, row["role"], row["mode"], u["total_tokens"], u["cache_hit_pct"],
                      row["expected_file"], row.get("compatibility_recalled"), row.get("design_recalled"), flush=True)
                assert row["expected_file"] and answer.strip()
                assert row["mode"] == ("start" if n == 1 else "compact" if n == 5 and arm == "compact" else "resume")
                assert row["access"] == ("write" if writing else "read")
                assert u["total_tokens"] and u["cache_hit_pct"] is not None
                if writing:
                    assert row["changed"] and row["patch_events"] and row["usage_updates"] >= 2
                    assert ctl(project, "audit-tests")["ok"]
                    ctl(project, "phase", "--to", "REVIEWING")
        source = expected
    for arm in arms:
        project = folder / arm
        assert (project / SRC).read_text(encoding="utf-8") == source
        check = ctl(project, "verify", "--timeout", "200", "--", *CHECK)
        assert check["ok"] and ctl(project, "audit-tests")["ok"]
        assert ctl(project, "close", "--brief")["phase"] == "COMPLETED"
        report = ctl(project, "usage", "--run-id", prepared[arm][1], "--details")
        rows = [r for r in result["turns"] if r["arm"] == arm]
        assert [r["usage"] for r in report["turns"]] == [r["usage"] for r in rows]
        assert not report["unconfirmed_roles"] and report["overall"]["cache_measured_turns"] == 16
        assert report["switched_resume"]["turns"] == (14 if arm == "reuse" else 12)
        assert len(set(r["thread_id"] for r in rows)) == (2 if arm == "reuse" else 4)
        result["checks"][arm] = dict(tests=check["evidence"]["stdout_summary"].splitlines()[-1],
                                     verified=check["ok"], locked=True, closed=True, overall=report["overall"])
        save()
        print(arm, result["checks"][arm], flush=True)
    result["completed"] = True
    save()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", required=True, help="Send 32 real Codex turns")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not __debug__ or args.output.exists() or not args.output.parent.is_dir():
        parser.error("Enable assertions and select a new output path in an existing directory.")
    with scratch() as tmp:
        trial(tmp, args.output)
