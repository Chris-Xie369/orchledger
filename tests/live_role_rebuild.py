"""Isolate opening order on two frozen source snapshots. No generated code is executed."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import shlex
import shutil
import sys

from live_role_development import checkout
from live_workspace import archive
from live_role_strategies import (CODES, END, NOTES, ROOT, TARGETS, command, ctl, digest, notes,
                                  queue_code, revision, save, sha, storage)
from core.usage import summarize


OLD = "0962b89365f0f335277159f34841411d9972119b"
QUESTIONS = (
    "Which public entry point connects the two supplied modules?",
    "Which edge case in the latest changes deserves regression coverage?",
    "Which default is most important for backward compatibility?",
    "What is the order of filtering, deduplication and limiting?",
    "Name a behavior that depends on the other file.",
)


def prepare(folder, trial):
    assert folder.is_dir() and not any(folder.iterdir())
    checkout(folder / "previous", OLD)
    for arm in ("previous", "current"):
        dest = folder / (arm + "-run")
        dest.mkdir()
        source = ROOT if arm == "current" else folder / "previous"
        command(folder, sys.executable, source / "scripts/install.py", "install", "--host", "codex",
                "--dest", dest / "installed")
        for name, files in TARGETS.items():
            src = trial / "fixed" / name
            completed = json.loads(storage(src).read_bytes())
            assert completed["completed"] and completed["approved"] and completed["project"] == name
            project = dest / name
            project.mkdir()
            inputs = {**completed["checks"][-1]["output"], NOTES: sha(notes(name, END))}
            for path in [*files, NOTES]:
                assert digest((src / path).read_bytes()) == inputs[path]
                (project / path).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(src / path, project / path)
            init = ctl(project, "init", "--mode", "orch-loop")
            plan = json.loads((src / "plan.json").read_bytes())
            plan.update(run_id=init["run_id"], created_at=init["created_at"])
            plan["scope"]["locked_tests"] = []
            plan["verification_commands"][0]["command"] = shlex.join([sys.executable, "-m", "py_compile", *files])
            (project / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
            ctl(project, "scope", "--plan-path", "plan.json")
            fact = {"anchors": {"queue": queue_code(name)}}
            (project / "pin.json").write_text(json.dumps(fact), encoding="utf-8")
            save(project, dict(project=name, arm=arm, inputs=inputs, baseline=OLD,
                               build_id=ctl(project, "version")["build_id"], turns=[]))


def consult(project, index):
    report = json.loads(storage(project).read_bytes())
    name, rows = report["project"], report["turns"]
    if len(rows) > index:
        return
    assert len(rows) == index
    args = ["role", "--auto-memory", "--compact-after", "1", "--delta-sync", "--timeout", "180"]
    if index == 0:
        args += ["--memory-file", "pin.json"]
    for path, desired in report["inputs"].items():
        assert digest((project / path).read_bytes()) == desired
        args += ["--sync-file", path]
    prompt = (QUESTIONS[index] + " Review only the supplied code, in under 30 words. Include the current "
              "revision from client.md, the api and regression ticket codes and the internal queue code "
              "in the answer body before any receipt.")
    row = ctl(project, *args, stdin=prompt)
    answer = row.pop("answer")
    del row["turn_id"], row["run_id"]
    row["thread_id"] = sha(row["thread_id"])[:12]
    row.update(step=index + 1, question_sha256=sha(prompt),
               recall=[code in answer for code in (*CODES[name], revision(name, END), queue_code(name))])
    rows.append(row)
    report["overall"] = summarize(rows)["overall"]
    save(project, report)
    assert row["mode"] == ("compact" if index else "start")
    assert row["usage"]["cache_hit_pct"] is not None and row.get("checkpoint_verified", True)
    assert not row["patch_events"] and row["sync"]["sent_files"] == len(report["inputs"])
    print(report["arm"], name, index + 1, row["usage"]["cache_hit_pct"], row["recall"], flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--prepare-from", type=Path, help="Completed 36-cycle trial directory")
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()
    folder = args.folder.resolve()
    if not __debug__ or not folder.is_dir():
        parser.error("Enable assertions and provide a trial directory.")
    if args.prepare_from:
        return prepare(folder, args.prepare_from.resolve())
    if not args.live:
        parser.error("--live is required to use model quota.")
    projects = [folder / f"{arm}-run" / name for arm in ("previous", "current") for name in TARGETS]
    with ThreadPoolExecutor(max_workers=4) as pool:
        for index in range(len(QUESTIONS)):
            jobs = [pool.submit(consult, p, index) for p in (projects if index % 2 == 0 else reversed(projects))]
            for job in jobs:
                job.result()
    reports = [json.loads(storage(p).read_bytes()) for p in projects]
    with (folder / "rebuild.json").open("x", encoding="utf-8") as f:
        json.dump(reports, f, indent=2)
        f.write("\n")
    for project in projects:
        archive(project, ctl(project, "status")["run_id"], finished_early=True)


if __name__ == "__main__":
    main()
