"""Paired, supervised integration trial on public OrchLedger 0.3.0.

Prepare once. For each step run 'develop --live', inspect both diffs, then
'check --reviewed' in an isolated environment. End with 'review --live'.
Model turns use quota. This script never executes a new patch during develop.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shlex
import subprocess
import sys

from live_role_long import BASE, ROOT, CHECK, command, ctl

ARMS = ("reuse", "smart")
FILES = ("core/router.py", "core/orchctl.py")
SPEC = "tests/unit/test_route_contract.py"
BUDGET = 32768
TASKS = [
    "Implement route --brief and pure router.brief_route(result) projecting target and boost_track, "
    "including null. No rationale, raw confidence or matched_signals. Preserve default full replies.",
    "Add signal_count for all matched signals and confidence_band in both brief APIs. "
    "High from 0.85, medium from 0.65, otherwise low. Use lowercase bands. Keep the original result intact.",
    "Offer optional --signal-limit N and signal_limit=N for brief_route. Only when supplied add signals, "
    "the first N original labels including duplicates, in order. Allow zero. Reject negatives with ValueError "
    "in the helper. CLI must exit 2 for negatives or supplying this option without --brief.",
    "Support optional --include-confidence and include_confidence=True adding the raw, unrounded confidence "
    "to a brief reply. Default omits it. CLI must exit 2 without --brief. Support combinations.",
    "Implement optional --language zh and language='zh' giving an additional label for direct, orch-loop, "
    "orch-boost, orch-swarm, orch-teamwork respectively: 直接, 规划执行, 攻坚, 并行, 团队. "
    "Default omit. Reject other supplied values including empty with ValueError in the helper. "
    "CLI exit 2 for invalid language or use without --brief. All options must combine in any order.",
]
FACTS = {
    "requirements": ["Preserve the full route response and existing routing accuracy."],
    "decisions": ["Use one pure projection in core/router.py for both CLI and API. Never mutate the input."],
    "pending": ["Before signoff check backward compatibility, invalid options and full suite."],
    "anchors": {"compatibility": "MAPLE-316", "design": "CEDAR-872"},
}


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def save(folder, report):
    tmp = folder / "report.pending"
    tmp.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    tmp.replace(folder / "report.json")


def prepare(folder):
    if any(folder.iterdir()):
        raise ValueError("Use an empty trial directory.")
    command(folder, sys.executable, ROOT / "scripts/install.py", "install", "--host", "codex", "--dest", folder / "installed")
    for arm in ARMS:
        project = folder / arm
        subprocess.run(["git", "clone", "-q", "--no-checkout", "--no-hardlinks", ROOT, project], check=True)
        command(project, "git", "checkout", "-q", "--detach", BASE)
        (project / SPEC).write_bytes((ROOT / "tests/route_acceptance.py").read_bytes())
        red = command(project, *CHECK[:-1], SPEC, "-k", "test_step1_", code=1)
        assert "brief_route" in red and "failed" in red
        files = FILES + ("tests/triggers/test_routing_accuracy.py",)
        baseline = "\n".join(f + "\n" + (project / f).read_text(encoding="utf-8") for f in files)
        (project / "initial.txt").write_text(baseline, encoding="utf-8")
        (project / "facts.json").write_text(json.dumps(FACTS), encoding="utf-8")
        start = ctl(project, "init", "--mode", "orch-loop", "--lock-test", SPEC)
        plan = dict(schema_version="1.0.0", plan_id="brief-route", run_id=start["run_id"],
                    created_at=start["created_at"], goal="Implement a backwards-compatible compact route CLI and API",
                    scope=dict(allowed_files=FILES, forbidden_files=["tests/"], locked_tests=[SPEC]),
                    steps=[dict(id=str(i), title=title, files=FILES, changes=task, verification="pytest")
                           for i, (title, task) in enumerate(zip(
                               ["Brief route", "Summary fields", "Ordered signals", "Opt-in confidence", "Chinese labels"],
                               TASKS), 1)],
                    negative_constraints=["No new dependencies or edits to tests."], replan_conditions=[],
                    verification_commands=[dict(command=shlex.join(CHECK), required=True, expected_exit_code=0)])
        (project / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
        ctl(project, "scope", "--plan-path", "plan.json")
    installed = ctl(folder / "reuse", "version")
    save(folder, dict(base=BASE, build_id=installed["build_id"], cli=command(folder, "codex", "--version").strip(),
                      context_budget=BUDGET, initial_bytes=len(baseline.encode()), tasks_sha256=sha(json.dumps(TASKS)),
                      initial_red=True, turns=[], checks=[], completed=False))


def excerpt(project):
    # Send current source slices to both arms. Never supply proposed implementation lines.
    router, cli = [(project / name).read_text(encoding="utf-8") for name in FILES]
    options = cli[cli.index('    p_route ='):cli.index('    p_board =')]
    branch = cli[cli.index('        if args.command == "route"'):cli.index('        if args.command == "board"')]
    brief = cli[cli.index("    for command in (p_init"):cli.index("    return parser")]
    # Either side of classify_intent is a valid location for the new helper.
    tail = router[router.index("def _score_rules"):] if "def brief_route(" in router else router[-2500:]
    return (FILES[0] + " (imports and tail)\n" + router[:240] + "\n...\n" + tail +
            "\n" + FILES[1] + " (relevant sections)\n" + options + brief + branch)


def turn(folder, report, arm, step, question, write=False):
    project = folder / arm
    args = ["role", "--context-file", "initial.txt", "--timeout", "240"]
    if step == 1:
        args += ["--memory-file", "facts.json"]
    if arm == "smart":
        args += ["--smart-compact", "--context-budget", str(BUDGET)]
    if write:
        for name in FILES:
            args += ["--write-file", name]
    if step in (4, 5, 6):
        question += " Include both original project ticket codes (compatibility and design) in your reply. Do not look them up, use UNKNOWN if missing."
    row = ctl(project, *args, stdin=question)
    answer = row.pop("answer")
    row.pop("turn_id")
    row.pop("run_id")
    row.update(arm=arm, step=step, thread_id=sha(row["thread_id"])[:12], question_sha256=sha(question))
    if step >= 4:
        row["recall"] = {k: v in answer for k, v in FACTS["anchors"].items()}
    if step == 6:
        row["approved"] = answer.strip().startswith("APPROVE")
    report["turns"].append(row)
    save(folder, report)
    print(arm, step, row["role"], row["mode"], row["context_tokens"],
          row["usage"]["total_tokens"], row["usage"]["cache_hit_pct"], row.get("changed_files"),
          row.get("checkpoint_verified"), row.get("recall"), flush=True)
    assert row["role"] == ("executor" if write else "planner")
    assert row["usage"]["cache_hit_pct"] is not None and row["usage"]["total_tokens"] and row["context_tokens"]
    if write:
        assert row["changed_files"] and row["patch_events"] and row["usage_updates"] >= 2
    return answer


def develop(folder, report, step, repair):
    for arm in (ARMS if step % 2 else ARMS[::-1]):
        project = folder / arm
        history = [c for c in report["checks"] if c["arm"] == arm]
        prior = [c for c in history if c["step"] == step]
        if not repair and any(t["arm"] == arm and t["step"] == step and t["role"] == "executor"
                              for t in report["turns"]):
            continue
        if repair and (not prior or prior[-1]["ok"]):
            continue
        assert step == 1 or any(c["step"] == step - 1 and c["ok"] for c in history)
        question = f"Stage {step} of 5. " + TASKS[step - 1]
        if repair:
            question += "\nRepair these checked failures:\n" + (folder / (arm + ".failure")).read_text(encoding="utf-8")
        elif history:
            question += "\nAll acceptance checks for earlier stages passed."
        context = "\nLatest source sections:\n" + excerpt(project)
        plan = turn(folder, report, arm, step, question + context +
                    "\nReview earlier changes and advise how to implement this stage in at most 60 words. No code.")
        if step > 1 or repair:
            ctl(project, "phase", "--to", "PLANNING")
        ctl(project, "phase", "--to", "EXECUTING")
        for code in FACTS["anchors"].values():
            plan = plan.replace(code, "[ticket]")
        request = (question + context + "\nPlanner advice:\n" + plan +
                   "\nDesign and implement this stage yourself. Python 3.9. Update only the listed existing files. "
                   "Use one apply_patch for all needed edits (exec_command with a single apply_patch heredoc if needed). "
                   "No shell inspection, tests or other commands. Finish with a short summary.")
        turn(folder, report, arm, step, request, write=True)
        ctl(project, "phase", "--to", "REVIEWING")
        assert ctl(project, "audit-tests")["ok"]


def check(folder, report, step):
    for arm in ARMS:
        project = folder / arm
        assert any(t["step"] == step and t["arm"] == arm and t["role"] == "executor" for t in report["turns"])
        if any(c["step"] == step and c["arm"] == arm and c["ok"] for c in report["checks"]):
            continue
        assert ctl(project, "audit-tests")["ok"]
        assert set(command(project, "git", "diff", "--name-only").splitlines()) <= set(FILES)
        expr = " or ".join(f"test_step{i}_" for i in range(1, step + 1))
        args = ["verify", "--timeout", "200"]
        if step < 5:
            args += ["--adhoc", "--", *CHECK[:-1], "--tb=short", SPEC, "-k", expr]
        else:
            args += ["--", *CHECK]
        result = subprocess.run([sys.executable, folder / "installed/core/orchctl.py", *args], cwd=project,
                                capture_output=True, text=True, timeout=240)
        data = json.loads(result.stdout)
        log = data["evidence"]["stdout_summary"]
        print(arm, step, log[-1100:], flush=True)
        if not data["ok"]:
            (folder / (arm + ".failure")).write_text(log[-1800:], encoding="utf-8")
        report["checks"].append(dict(arm=arm, step=step, ok=data["ok"], locked=data["audit"]["ok"],
                                     diff_sha256=sha(command(project, "git", "diff", "--", *FILES)),
                                     tests=log.splitlines()[-1] if data["ok"] else "failed"))
        save(folder, report)


def review(folder, report):
    for arm in ARMS:
        project = folder / arm
        assert any(c["step"] == 5 and c["arm"] == arm and c["ok"] for c in report["checks"])
        assert set(command(project, "git", "diff", "--name-only").splitlines()) == set(FILES)
        answer = turn(folder, report, arm, 6, "Final review. All locked and project tests passed. "
                      "Check compatibility and edge cases. Start with APPROVE or REJECT. Give reasons in under 45 words.\n"
                      + command(project, "git", "diff", "--", *FILES))
        print(arm, answer[:360], flush=True)
        if not answer.strip().startswith("APPROVE"):
            raise RuntimeError("Review flagged a problem. Inspect the trial before continuing.")
        closed = ctl(project, "close", "--brief")
        assert closed["phase"] == "COMPLETED"
        stats = ctl(project, "usage", "--run-id", closed["run_id"], "--details")
        rows = [t for t in report["turns"] if t["arm"] == arm]
        assert [t["usage"] for t in stats["turns"]] == [t["usage"] for t in rows]
        assert not stats["unconfirmed_roles"]
        report[arm] = dict(closed=True, overall=stats["overall"], writes=stats["by_access"]["write"])
        save(folder, report)
    report["completed"] = True
    save(folder, report)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=["prepare", "develop", "check", "repair", "review"])
    p.add_argument("folder", type=Path)
    p.add_argument("--step", type=int, choices=range(1, 6))
    p.add_argument("--live", action="store_true")
    p.add_argument("--reviewed", action="store_true")
    args = p.parse_args()
    folder = args.folder.resolve()
    if not __debug__ or not folder.is_dir():
        p.error("Enable Python assertions and supply a trial directory.")
    if args.action == "prepare":
        prepare(folder)
    else:
        report = json.loads((folder / "report.json").read_text(encoding="utf-8"))
        if args.action != "review" and args.step is None:
            p.error("Supply --step.")
        if args.action == "check":
            if not args.reviewed:
                p.error("Inspect both diffs before executing and pass --reviewed.")
            check(folder, report, args.step)
        elif not args.live:
            p.error("Pass --live to use real quota.")
        elif args.action == "review":
            review(folder, report)
        else:
            develop(folder, report, args.step, args.action == "repair")
