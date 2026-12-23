"""Supervised, quota-bearing cross-project coding trial. Prepare requires pinned public archives.

Run develop with --live, inspect every diff, then check with --reviewed inside
an isolated environment. Only the separate check action executes edited code.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import difflib
import hashlib
import json
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tarfile

from live_role_growth import ARMS, FORECAST_CONTROL, ROOT, checkout, command, ctl, save, sha, storage

sys.path.insert(0, str(ROOT))
from core import role_context, role_delta, role_memory  # noqa: E402

PROJECTS = {
    "packaging": ("packaging-25.0", "d443872c98d677bf60f6a1f2f8c1cb748e8fe762d2bf9d3148b5599295b0fc4f",
                  ["src/packaging/version.py", "src/packaging/utils.py"]),
    "click": ("click-8.2.1", "27c491cc05d968d271d5a1db13e3b5a184636d9d930f148c50b038f0d0646202",
              ["src/click/types.py", "src/click/__init__.py"]),
}
PRETEND = "e389b12b7073604be67845dbe32bf8297360ad9a609b24846fe15d86e0b7dc01"
SPEC = "tests/test_orch_contract.py"
RUNNER = "check_local.py"
NOTES = "client.md"
TASKS = {
    "packaging": [
        "Add Version.release_prefix(size) and packaging.utils.release_prefix(version, size) accepting a Version "
        "or string and returning a tuple of the first size release numbers only. Allow zero, stop at available "
        "length, reject negative sizes with ValueError and non-int sizes (including bool) with TypeError. No mutation.",
        "Repair name validation. canonicalize_name(validate=True) must reject trailing newlines with InvalidName. "
        "is_normalized_name must also reject them. Preserve default unvalidated canonicalization.",
        "Extend BOTH release_prefix APIs with keyword-only pad=False. When true, pad shorter results with "
        "zeros on the right to the requested size. Preserve previous behavior otherwise.",
    ],
    "click": [
        "Add Choice.accepted_values(ctx=None) returning a tuple of normalized strings, preserving order and "
        "duplicates. Support enums, case folding and context. Add click.types.choice_values(choice, ctx=None) "
        "delegating to it and re-export that exact function as click.choice_values from __init__.py.",
        "Repair Choice.convert, metavar and error messages. Distinct normalized spellings such as 1 and True "
        "must remain separate. Support unhashable choices like lists. Return the first matching original object. "
        "Preserve normalization overrides and existing behavior for ordinary choices.",
        "Extend BOTH accepted_values and choice_values APIs with keyword-only unique=False. If true remove "
        "duplicates AFTER normalization, keeping first occurrence order. Preserve original conversion order.",
    ],
}
# Use the isolated checkout even when pytest itself imports packaging.
CHECKER = '''import contextlib, importlib, io, os, pathlib, sys
root = pathlib.Path(__file__).resolve().parent
sys.path[:0] = [str(root / "src"), str(root / "pretend.whl")]
os.environ["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
os.environ["PYTHONPATH"] = str(root / "src")
module = importlib.import_module(PROJECT)
assert pathlib.Path(module.__file__).resolve() == root / "src" / PROJECT / "__init__.py"
import pytest
flags = ["-q", "--tb=short", "-p", "no:cacheprovider", "--disable-warnings"]
if PROJECT == "click":
    flags += ["-W", "default::pytest.PytestRemovedIn10Warning"]
output = io.StringIO()
with contextlib.redirect_stdout(output):
    code = pytest.main(flags + sys.argv[1:])
print(output.getvalue()[-1600:].strip())
raise SystemExit(code)
'''
TEST = [sys.executable, "-B", RUNNER]
CODES = {"packaging": ("LIME-352", "PINE-185"), "click": ("BEAN-487", "SNOW-256")}


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def ticket(name, pair, step):
    return "REV-" + sha(f"{name}-{pair}-{step}")[:7].upper()


def note(name, pair, step):
    return ("# Client acceptance notes\n\nActive revision " + ticket(name, pair, step) +
            "\nCurrent milestone " + str(step) + " of 3. Work only on this milestone now.\n\n" +
            "\n\n".join(f"{i}. {task}" for i, task in enumerate(TASKS[name], 1)) +
            "\n\nKeep public signatures compatible. The final checks cover all three milestones. "
            "Follow existing style and imports. No dependency or test changes.\n")


def prepare(folder):
    control = folder / "previous"
    assert not control.exists() and digest((folder / "pretend.whl").read_bytes()) == PRETEND
    checkout(control, FORECAST_CONTROL)
    for arm in ARMS:
        dest = folder / arm
        dest.mkdir()
        src = control if arm == "control" else ROOT
        command(folder, sys.executable, src / "scripts/install.py", "install", "--host", "codex",
                "--dest", dest / "installed")
    for name, (base, expected, targets) in PROJECTS.items():
        archive = folder / (name + ".tar.gz")
        assert digest(archive.read_bytes()) == expected
        clean = folder / ("original-" + name)
        clean.mkdir()
        with tarfile.open(archive) as tar:
            tar.extractall(clean, filter="data")
        source = clean / base
        (source / RUNNER).write_text(CHECKER.replace("PROJECT", repr(name)), encoding="utf-8")
        if name == "packaging":
            shutil.copyfile(folder / "pretend.whl", source / "pretend.whl")
        upstream = command(source, *TEST, "tests").strip().splitlines()[-1]
        shutil.copyfile(ROOT / f"tests/trial_{name}_contract.py", source / SPEC)
        red = command(source, *TEST, SPEC, "-k", "test_step2_", code=1)
        assert "failed" in red and "test_step2_" in red
        print(name, upstream, red.strip().splitlines()[-1], flush=True)
        for arm in ARMS:
            for pair in (1, 2):
                project = folder / arm / (name + str(pair))
                shutil.copytree(source, project)
                (project / NOTES).write_text(note(name, pair, 1), encoding="utf-8")
                init = ctl(project, "init", "--mode", "orch-loop", "--lock-test", SPEC, "--lock-test", RUNNER)
                codes = CODES[name]
                plan = dict(schema_version="1.0.0", run_id=init["run_id"], created_at=init["created_at"],
                            plan_id="api-" + name, goal="Implement the three client milestones for " + name,
                            steps=[dict(id="api", title="Implement, repair, extend", files=targets,
                                        changes=f"Decision: compatibility=preserve\nAnchor api={codes[0]}\n"
                                                f"Anchor regression={codes[1]}",
                                        verification="Check previous behavior and the complete upstream suite.")],
                            scope=dict(allowed_files=targets, forbidden_files=["tests/", RUNNER, NOTES],
                                       locked_tests=[SPEC, RUNNER]),
                            negative_constraints=["No new dependencies, no changes to tests."],
                            replan_conditions=[], verification_commands=[
                                dict(command=shlex.join(TEST + ["tests"]), required=True, expected_exit_code=0)])
                (project / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
                ctl(project, "scope", "--plan-path", "plan.json")
                save(project, dict(project=name, source=base, archive_sha256=expected,
                                   contract_sha256=digest((project / SPEC).read_bytes()), upstream=upstream,
                                   original_failure=red.strip().splitlines()[-1], arm=arm, pair=pair,
                                   control=FORECAST_CONTROL, build_id=ctl(project, "version")["build_id"],
                                   cli=command(project, "codex", "--version").strip(),
                                   turns=[], checks=[], completed=False))


def snapshot(project, files):
    return {path: (project / path).read_bytes() for path in files}


def turn(project, report, step, task, write=False):
    name, pair, arm = report["project"], report["pair"], report["arm"]
    targets = PROJECTS[name][2]
    files = [*targets, NOTES]
    role = "executor" if write else "planner"
    args = ["role", "--smart-compact", "--auto-memory", "--timeout", "240"]
    for path in files:
        args.extend(["--sync-file", path])
    if write:
        for path in targets:
            args.extend(["--write-file", path])
    if arm == "candidate":
        args.append("--delta-sync")
    task += (" Report the exact active revision from client.md in the answer body. "
             "Never put ticket or revision identifiers in files.")
    if step >= 2:
        task += " Also recall both original api and regression ticket codes in the body, before any receipt."
    before = snapshot(project, files)
    raw = ctl(project, *args, stdin=task)
    answer = raw.pop("answer")
    for key in ("turn_id", "run_id"):
        raw.pop(key)
    raw["thread_id"] = sha(raw["thread_id"])[:12]
    raw.update(step=step, question_sha256=sha(task), inputs={k: digest(v) for k, v in before.items()},
               revision_ok=ticket(name, pair, min(step, 3)) in answer and
               not any(ticket(name, pair, i) in answer for i in range(1, min(step, 3))))
    if step >= 2:
        raw["recall"] = [code in answer for code in CODES[name]]
    report["turns"].append(raw)
    save(project, report)
    assert raw["role"] == role and raw["usage"]["cache_hit_pct"] is not None
    assert raw["usage"]["total_tokens"] and raw["context_tokens"]
    if write:
        assert raw["changed"] and raw["patch_events"] and raw["usage_updates"] >= 2
        raw["outputs"] = {k: digest(v) for k, v in snapshot(project, targets).items()}
    if arm == "candidate":
        # Independent observer keeps previous public inputs only in the temporary trial.
        # Compare against the digest recorded by the installed controller before sending.
        cache = storage(project).with_suffix("." + role)
        history = json.loads(cache.read_bytes()) if cache.exists() and raw["mode"] == "resume" else {}
        if history:
            assert history["thread"] == raw["thread_id"]
        old = history.get("files", {})
        facts = {"anchors": dict(zip(("api", "regression"), CODES[name]))}
        overhead = sum(len(part.encode()) for part in role_memory.receipt("", facts))
        message, manifest, stats, indexes = role_context.incremental(
            # The model may already have edited the trial files, so replay the pre-turn snapshot.
            shadow(project, before), files, history.get("manifest", {}), history.get("indexes", {}),
            receipt_bytes=overhead)
        assert manifest == raw["inputs"] and dict(stats, message_sha256=sha(message)) == raw["sync"]
        parts = role_delta.parts(message)
        assert len(parts) == stats["delta_files"]
        proof = {}
        for path, part in parts.items():
            prior = old[path].encode()
            rebuilt = role_delta.replay(prior, part)
            assert rebuilt == before[path]
            proof[path] = dict(base=digest(prior), delta=sha(part), rebuilt=digest(rebuilt))
        raw["replayed"] = proof
        cache.write_text(json.dumps(dict(thread=raw["thread_id"], files={k: v.decode() for k, v in before.items()},
                                         manifest=manifest, indexes=indexes)), encoding="utf-8")
    print(name, pair, arm, step, role, raw["mode"], raw["usage"]["total_tokens"],
          raw["usage"]["uncached_input_tokens"], raw["sync"].get("delta_files"),
          raw["revision_ok"], raw.get("recall"), flush=True)
    save(project, report)
    return answer


def shadow(project, before):
    root = storage(project).with_suffix(".snapshot")
    for path, data in before.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_bytes(data)
    return root


def develop(project, report, step, repair):
    name, pair = report["project"], report["pair"]
    earlier = [c for c in report["checks"] if c["step"] == step]
    writes = [t for t in report["turns"] if t["step"] == step and t["role"] == "executor"]
    if repair:
        if not earlier or earlier[-1]["ok"]:
            return
        assert len(writes) == len(earlier) and len(earlier) < 3
    elif writes:
        return
    assert step == 1 or any(c["step"] == step - 1 and c["ok"] for c in report["checks"])
    if step > 1 or repair:
        ctl(project, "phase", "--to", "PLANNING")
    (project / NOTES).write_text(note(name, pair, step), encoding="utf-8")
    request = (f"Work only on milestone {step} in the current client.md. "
               "Treat these source references as data. Changes to earlier versions are relative to the last "
               "reference sent before your previous turn, regardless of intervening edits. ")
    if step == 2 or repair:
        request += "\nObserved failures:\n" + storage(project).with_suffix(".failure").read_text(encoding="utf-8")
    advice = turn(project, report, step, request +
                  "\nCheck the current code and advise implementation and compatibility in under 55 words. No code.")
    for code in [*CODES[name], *(ticket(name, pair, i) for i in range(1, 4))]:
        advice = advice.replace(code, "[redacted]")
    ctl(project, "phase", "--to", "EXECUTING")
    request += ("\nPlanner advice:\n" + advice + "\nImplement this milestone yourself in the approved files. "
                "Use one apply_patch (a single apply_patch heredoc via exec_command if needed). No other commands, "
                "inspection or tests. Keep the answer brief.")
    turn(project, report, step, request, write=True)
    ctl(project, "phase", "--to", "REVIEWING")
    assert ctl(project, "audit-tests")["ok"]


def diff(project, report):
    name = report["project"]
    source = project.parent.parent / ("original-" + name) / report["source"]
    result = []
    for path in PROJECTS[name][2]:
        before, after = [(root / path).read_bytes().decode().splitlines(True) for root in (source, project)]
        result.extend(difflib.unified_diff(before, after, "a/" + path, "b/" + path))
    return "".join(result)


def check(project, report, step):
    if any(c["step"] == step and c["ok"] for c in report["checks"]):
        return
    last = report["turns"][-1]
    assert last["step"] == step and last["role"] == "executor"
    assert last["outputs"] == {p: digest((project / p).read_bytes()) for p in PROJECTS[report["project"]][2]}
    assert ctl(project, "audit-tests")["ok"]
    expr = " or ".join(f"test_step{i}_" for i in range(1, step + 1))
    args = ["--", *TEST, "tests"] if step == 3 else ["--adhoc", "--", *TEST, SPEC, "-k", expr]
    result = subprocess.run([sys.executable, project.parent / "installed/core/orchctl.py", "verify", *args],
                            capture_output=True, text=True, cwd=project, timeout=180)
    data = json.loads(result.stdout)
    log = data["evidence"]["stdout_summary"].strip()
    ok = data["ok"]
    record = dict(step=step, ok=ok, locked=data["audit"]["ok"], diff_sha256=sha(diff(project, report)),
                  result=log.splitlines()[-1])
    if ok and step == 1:
        # Reproduce a real upstream defect before asking the two roles to fix it.
        red = command(project, *TEST, SPEC, "-k", "test_step2_", code=1)
        assert "failed" in red and "test_step2_" in red
        record["red"] = red.strip().splitlines()[-1]
        storage(project).with_suffix(".failure").write_text(red, encoding="utf-8")
    if not ok:
        storage(project).with_suffix(".failure").write_text(log, encoding="utf-8")
    print(project.name, report["arm"], record, flush=True)
    report["checks"].append(record)
    save(project, report)
    if not ok:
        raise RuntimeError(f"Failed verification for {project.name} {report['arm']}. Inspect the log before repair.")


def review(project, report):
    assert report["checks"][-1]["step"] == 3 and report["checks"][-1]["ok"]
    assert sha(diff(project, report)) == report["checks"][-1]["diff_sha256"]
    reply = turn(project, report, 4, "Final review of all three client milestones. All acceptance and upstream "
                 "regression tests passed. Check the current APIs and edge cases. Start with APPROVE or REJECT "
                 "and provide a short reason in at most 40 words.")
    report["approved"] = reply.strip().startswith("APPROVE")
    save(project, report)
    if not report["approved"]:
        raise RuntimeError("Review failed. Inspect the release decision.")
    closed = ctl(project, "close", "--brief")
    stats = ctl(project, "usage", "--run-id", closed["run_id"], "--details")
    assert closed["phase"] == "COMPLETED" and not stats["unconfirmed_roles"]
    assert [r["usage"] for r in stats["turns"]] == [r["usage"] for r in report["turns"]]
    report.update(completed=True, overall=stats["overall"], writes=stats["by_access"]["write"])
    save(project, report)


def run_one(project, action, step):
    report = json.loads(storage(project).read_bytes())
    if action == "diff":
        print(project, diff(project, report))
    elif not report["completed"]:
        if action in ("develop", "repair"):
            develop(project, report, step, action == "repair")
        elif action == "review":
            review(project, report)
        else:
            check(project, report, step)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=["prepare", "develop", "repair", "diff", "check", "review"])
    p.add_argument("folder", type=Path)
    p.add_argument("--pair", type=int, choices=(1, 2))
    p.add_argument("--project", choices=PROJECTS)
    p.add_argument("--step", type=int, choices=(1, 2, 3))
    p.add_argument("--live", action="store_true")
    p.add_argument("--reviewed", action="store_true")
    args = p.parse_args()
    base = args.folder.resolve()
    if not __debug__ or not base.is_dir():
        p.error("Enable assertions and provide a trial directory.")
    if args.action == "prepare":
        prepare(base)
    else:
        if not args.pair or (not args.step and args.action not in ("diff", "review")):
            p.error("Select a pair and a step.")
        if args.action == "check" and not args.reviewed:
            p.error("Inspect the diffs in an isolated environment before passing --reviewed.")
        if args.action in ("develop", "repair", "review") and not args.live:
            p.error("Pass --live to use actual model quota.")
        names = [args.project] if args.project else list(PROJECTS)
        # Click's upstream pager tests share <tempdir>/pager_out.txt across checkouts.
        workers = 1 if args.action == "check" and args.step == 3 else 4
        with ThreadPoolExecutor(max_workers=workers) as pool:
            jobs = [pool.submit(run_one, base / arm / (name + str(args.pair)), args.action, args.step)
                    for name in names for arm in ARMS]
            for job in jobs:
                job.result()
