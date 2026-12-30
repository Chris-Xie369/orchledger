"""Run fixed edits against two hash-pinned public projects with installed controllers.

Requires network for the source archives, Python 3.14 and pytest. No model calls.
The scripts only change disposable copies. Keep this separate from live_handoff.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import tempfile

import live_handoff as handoff
from live_role_development import PROJECTS, RUNNER, SPEC, TASKS, TEST, command, digest


def edit(name, step, first, second):
    if name == "click":
        if step == 1:
            first = first.replace("    def _normalized_mapping(", """    def accepted_values(self, ctx=None):
        values = tuple(self.normalize_choice(choice=c, ctx=ctx) for c in self.choices)
        return values

    def _normalized_mapping(""")
            first += "\n\ndef choice_values(choice, ctx=None):\n    return choice.accepted_values(ctx)\n"
            second += "\nfrom .types import choice_values as choice_values\n"
        elif step == 2:
            first = first.replace("self._normalized_mapping(ctx=ctx).values()", "self.accepted_values(ctx)")
            first = first.replace("normalized_mapping = self._normalized_mapping(ctx=ctx)",
                                  "pairs = zip(self.choices, self.accepted_values(ctx))")
            first = first.replace("in normalized_mapping.items()", "in pairs")
        else:
            first = first.replace("accepted_values(self, ctx=None)", "accepted_values(self, ctx=None, *, unique=False)")
            first = first.replace("        return values\n\n    def _normalized_mapping",
                                  "        return tuple(dict.fromkeys(values)) if unique else values\n\n    def _normalized_mapping")
            first = first.replace("choice_values(choice, ctx=None)", "choice_values(choice, ctx=None, *, unique=False)")
            first = first.replace("choice.accepted_values(ctx)", "choice.accepted_values(ctx, unique=unique)")
    elif name == "packaging":
        if step == 1:
            first = first.replace("    @property\n    def release(", """    def release_prefix(self, size):
        if type(size) is not int:
            raise TypeError("integer size required")
        if size < 0:
            raise ValueError("negative size")
        return self.release[:size]

    @property
    def release(""", 1)
            second += """\n\ndef release_prefix(version, size):
    parsed = version if isinstance(version, Version) else Version(version)
    return parsed.release_prefix(size)
"""
        elif step == 2:
            second = second.replace("_regex.match(name)", "_regex.fullmatch(name)")
        else:
            first = first.replace("release_prefix(self, size)", "release_prefix(self, size, *, pad=False)")
            first = first.replace("return self.release[:size]", "return self.release[:size] + ((0,) * (size - len(self.release)) if pad else ())")
            second = second.replace("release_prefix(version, size)", "release_prefix(version, size, *, pad=False)")
            second = second.replace("parsed.release_prefix(size)", "parsed.release_prefix(size, pad=pad)")
    return first, second


def exercise(name, folder):
    project, paths = handoff.prepare(folder, name)
    call = handoff.controller
    start = call(project, "codex", "init", "--mode", "orch-loop", "--lock-test", SPEC, "--lock-test", RUNNER)
    records = []
    for step in (1, 2, 3):
        if step > 1:
            call(project, "codex", "phase", "--to", "PLANNING")
        registered = handoff.plan(project, start, paths, step, TASKS[name])
        red = command(project, *TEST, SPEC, "-k", f"test_step{step}_", code=1)
        assert "failed" in red and f"test_step{step}_" in red
        call(project, "codex", "phase", "--to", "EXECUTING")
        before = {p: (project / p).read_text(encoding="utf-8") for p in paths}
        snapshot = handoff.source_tree(project)
        for key, text in zip(paths, edit(name, step, *before.values())):
            if text != before[key]:
                (project / key).write_text(text, encoding="utf-8")
        after = handoff.source_tree(project)
        assert set(after) == set(snapshot) and after != snapshot
        assert all(after[p] == snapshot[p] for p in snapshot if p not in paths)
        state = call(project, "codex", "phase", "--to", "REVIEWING", "--brief")
        handoff.receive(project, "antigravity", state)
        assert "missing:" in call(project, "antigravity", "close", code=1)["message"]
        expr = " or ".join(f"test_step{i}_" for i in range(1, step + 1))
        args = ["--adhoc", "--", *TEST, SPEC, "-k", expr] if step < 3 else ["--", *TEST, "tests"]
        result = call(project, "antigravity", "verify", *args)
        evidence = result["evidence"]
        assert result["ok"] and result["audit"]["ok"] and evidence["passed"]
        assert evidence["execution_id"] == state["execution_id"]
        assert evidence["plan_sha256"] == registered["planned_sha256"] == state["planned_sha256"]
        summary = evidence["stdout_summary"].strip().splitlines()[-1]
        print(name, step, red.splitlines()[-1], "->", summary, flush=True)
        records.append(dict(step=step, red=red.splitlines()[-1], result=summary, premature_close_blocked=True,
                            **{k: evidence[k] for k in ("execution_id", "plan_sha256", "evidence_id", "adhoc")}))
    state = call(project, "codex", "status", "--brief")
    handoff.receive(project, "claude-code", state)
    handoff.reject_change(project, SPEC, "stale:")
    handoff.reject_change(project, SPEC, "Locked test integrity", weaken=True)
    handoff.reject_change(project, "plan.json", "Frozen plan changed")
    handoff.reject_change(project, paths[0], "stale:")
    final = call(project, "claude-code", "close", "--brief")
    history = call(project, "codex", "status", "--run-id", start["run_id"])
    assert history["phase"] == final["phase"] == "COMPLETED"
    assert history["latest_verification"]["evidence_id"] == evidence["evidence_id"]
    return dict(source=PROJECTS[name][0], source_sha256=PROJECTS[name][1], phase=final["phase"], steps=records,
                test_method="fixed local edits and installed controllers", model_calls=0,
                refused=["test_comment", "assertion_removed", "plan_drift", "stale_source"], history_matches=True,
                contract_sha256=digest((project / SPEC).read_bytes()), driver_sha256=digest(Path(__file__).read_bytes()),
                core_sha256={p.name: digest(p.read_bytes()) for p in sorted((folder / "codex/core").glob("*.py"))})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="A new directory for the two records")
    options = parser.parse_args()
    if not __debug__ or options.output.exists():
        parser.error("Enable assertions and choose a new output path.")
    results = {}
    for key in ("packaging", "click"):
        with tempfile.TemporaryDirectory(prefix="orchledger-project-") as tmp:
            results[key] = exercise(key, Path(tmp).resolve())
    options.output.mkdir(parents=True)
    for key, report in results.items():
        (options.output / f"{key}.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
