"""72 cycles on two public projects. Separate charged calls, diff review and check."""
from __future__ import annotations

import json
import re
import textwrap

import live_role_strategies as base
import marathon_click
import marathon_packaging
from live_role_strategies import CODES, NOTES, STRATEGIES, ctl, digest, save, sha, snapshot, storage

END = 72
JOURNAL = "handoff.txt"
EXT = {"packaging": marathon_packaging, "click": marathon_click}
TARGETS = {n: base.TARGETS[n] + [f"src/{n}/{module}.py" for module in (ext.FIRST, ext.SECOND)]
           for n, ext in EXT.items()}
SUPPORT = {"packaging": ["tags", "_structures", "_tokenizer", "_elffile"],
           "click": ["exceptions", "globals", "_textwrap", "utils"]}
# Two active feature queues. Some requirements follow immediately, others
# arrive after work on the neighboring feature. Each queue retains its order.
SCHEDULE = [(stream, 3 * batch + i) for batch in range(12)
            for stream, i in (("a", 1), ("a", 2), ("b", 1), ("a", 3), ("b", 2), ("b", 3))]
REVISIONS = (1, 13, 29, 45, 61)


def cases(name):
    prev = list(zip(base.kinds(name), base.tasks(name)))
    return [prev[i - 1] if stream == "a" else EXT[name].CASES[i - 1][:2] for stream, i in SCHEDULE]


def kinds(name):
    return [item[0] for item in cases(name)]


def tasks(name):
    return [item[1] for item in cases(name)]


def contract(name):
    # Keep the original 36 independent tests, renumbered to the combined schedule.
    def rename(match):
        return f"def test_step{1 + SCHEDULE.index(('a', int(match[1]))):02}_"

    code = re.sub(r"def test_step(\d+)_", rename, base.contract(name).decode())
    for step, (stream, i) in enumerate(SCHEDULE, 1):
        if stream == "b":
            body = EXT[name].IMPORTS + EXT[name].CASES[i - 1][2]
            code += f"\n\ndef test_step{step:02}_integration():\n" + textwrap.indent(body, "    ")
    assert len(re.findall(r"def test_step\d+_", code)) == END
    return code.encode()


def revision(name, step):
    return "REV-" + sha(f"marathon:{name}:{step}")[:8].upper()


def notes(name, step):
    return ("Active revision " + revision(name, step) + "\n"
            "The current request supersedes conflicting earlier requirements. Preserve other behavior.\n" +
            "\n".join(f"{i}. {task}" for i, task in enumerate(tasks(name)[:step], 1)) + "\n")


def markers(name, step):
    key = f"{name}:{max(i for i in REVISIONS if i <= step)}"
    return ("CH-" + sha("channel" + key)[:6].upper(), "QA-" + sha("case" + key)[:6].upper())


def desk(name):
    return "DESK-" + sha("unregistered:" + name)[:7].upper()


def journal(name, step):
    channel, todo = markers(name, 1)
    text = (f"Anchor: queue={base.queue_code(name)}\nDecision: channel={channel}\n"
            f"TODO: {todo}\nRequirement: preserve all public APIs unless explicitly changed.\n")
    for milestone in REVISIONS[1:]:
        if milestone > step:
            break
        channel, new = markers(name, milestone)
        text += f"Update: channel={channel}\nDone: {todo}\nTODO: {new}\n"
        todo = new
    return text


def selection(name, step):
    if step == END + 1:
        return TARGETS[name], " ".join([base.SCENARIOS[name].FOCUS, base.FOCUS[name], *EXT[name].FOCUS])
    stream, i = SCHEDULE[step - 1]
    if stream == "a":
        primary = base.refs(name, i)[0][0]
        focus = base.SCENARIOS[name].FOCUS if primary == TARGETS[name][0] else base.FOCUS[name]
        if name == "click" and i == 32:
            focus += " ZshComplete"
    else:
        primary = TARGETS[name][2 if i <= 18 else 3]
        focus = EXT[name].FOCUS[0 if i <= 18 else 1]
    return [primary], focus


def refs(name, step):
    chosen, _ = selection(name, step)
    # Include the active module's real upstream compatibility tests, never
    # future client checks. Other source modules require a symbol or import.
    tests = [] if step > END else ["tests/test_" + chosen[0].split("/")[-1]]
    pool = [path for path in TARGETS[name] if path not in chosen]
    pool.extend(f"src/{name}/{module}.py" for module in SUPPORT[name])
    return [*chosen, NOTES, *tests], pool


def prepare(folder):
    base.prepare(folder, end=END, targets=TARGETS, build=contract, task_list=tasks, kinds_for=kinds,
                 client_notes=notes, protect=[JOURNAL])
    for arm in STRATEGIES:
        for name in TARGETS:
            project = folder / arm / name
            report = json.loads(storage(project).read_bytes())
            initial = {path for i in range(1, END + 1) for group in refs(name, i)
                       for path in group if path != NOTES}
            report["initial"] = {p: digest((project / p).read_bytes()) for p in sorted(initial)}
            report["schedule_sha256"] = sha(json.dumps(cases(name)))
            save(project, report)


def preview(project, step):
    name = project.name
    text = journal(name, step)
    path = project / JOURNAL
    if path.exists():
        assert text.startswith(path.read_text(encoding="utf-8"))
    path.write_bytes(text.encode())
    expected = sha(text)
    result = ctl(project, "notes", "--file", JOURNAL)
    channel, case = markers(name, step)
    assert result["sha256"] == expected and result["missing_lines"] == []
    assert result["facts"]["decisions"][0] == "channel=" + channel
    assert result["facts"]["pending"] == [case]
    assert result["facts"]["anchors"] == {"queue": base.queue_code(name)}
    assert desk(name) not in text
    return expected


def clean(row):
    for key in ("turn_id", "run_id", "timestamp"):
        row.pop(key, None)
    row["thread_id"] = sha(row["thread_id"])[:12]


def turn(project, report, step, prompt, *, write=False, repair=False):
    name = project.name
    role = "executor" if write else "planner"
    prior = next((t for t in reversed(report["turns"]) if t["role"] == role), {})
    files, pool = refs(name, step)
    args = ["role", "--auto-memory", "--on-demand", "--delta-sync", "--timeout", "240",
            *STRATEGIES[report["arm"]]]
    notes_digest = sha(journal(name, step))
    revised = not prior or prior["notes"]["sha256"] != notes_digest
    if revised:
        assert preview(project, step) == notes_digest
        args += ["--notes-file", JOURNAL, "--approve-notes", notes_digest]
    for f in files:
        args += ["--sync-file", f]
    for f in pool:
        args += ["--candidate-file", f]
    if write:
        for f in TARGETS[name]:
            args += ["--write-file", f]
    if step == 1 and not repair:
        prompt += (f"\nAnchor: queue={base.queue_code(name)}\nOne-time conversation only: the desk reference "
                   f"is {desk(name)}. Do not echo it now or save it anywhere. Remember until the final review.")
    probe = step > END or (step == END and write)
    if probe:
        prompt += " Include the queue code and original desk reference, or UNKNOWN for each unavailable value."
    prompt += (" Include active revision from client.md, both original plan codes (api and regression), "
               "current channel value and the one open QA code in your answer body before any receipt. "
               "Never write identifiers into code. Do not repeat obsolete or closed codes.")
    before = snapshot(project, files + pool)
    assert before[NOTES] == notes(name, min(step, END)).encode()
    assert (project / JOURNAL).read_bytes() == journal(name, step).encode()
    meta = dict(step=step, kind="review" if step > END else kinds(name)[step - 1],
                question_sha256=sha(prompt), repair=repair, track="review" if step > END else SCHEDULE[step-1][0])
    anchors = dict(zip(("api", "regression", "queue"), (*CODES[name], base.queue_code(name))))
    reset = bool(prior.get("host_compacted"))
    if prior.get("resync_allowed"):
        assert prior["question_sha256"] == meta["question_sha256"]
        args.append("--resync")
    try:
        row = ctl(project, *args, stdin=prompt)
    except RuntimeError as err:
        if "Host compacted during a delta update" not in str(err) or reset:
            raise
        # Count the rejected request, never publish its edit. Retry only a
        # completed, specifically recoverable event, on the very same thread.
        log = ctl(project, "usage", "--details")
        assert len(log["turns"]) == len(report["turns"]) + 1
        rejected = log["turns"][-1]
        clean(rejected)
        assert rejected["resync_allowed"] and rejected["host_compacted"] and rejected["rejected"]
        assert rejected["thread_id"] == prior["thread_id"] and not rejected.get("changed")
        assert snapshot(project, files + pool) == before
        rejected.update(meta)
        base.observe(project, rejected, before, prompt, references=refs, anchors=anchors, receipt=revised)
        report["turns"].append(rejected)
        save(project, report)
        row = ctl(project, *args, "--resync", stdin=prompt)
        assert row["resynced"]
        reset = True
    answer = row.pop("answer")
    clean(row)
    current = min(step, END)
    channel, pending = markers(name, step)
    stale = [token for i in REVISIONS if i < step and markers(name, i) != (channel, pending)
             for token in markers(name, i)]
    row.update(meta, revision_ok=revision(name, current) in answer and
               not any(revision(name, i) in answer for i in range(1, current)),
               recall=[v in answer for v in (*CODES[name], channel, pending)],
               stale_echo=any(v in answer for v in stale), probe=probe,
               queue_echo=base.queue_code(name) in answer, desk_echo=desk(name) in answer)
    report["turns"].append(row)
    save(project, report)
    assert row["role"] == role and row["notes"]["sha256"] == notes_digest
    assert row["context_tokens"] and row["usage"]["cache_hit_pct"] is not None
    if write:
        assert row["changed"] and row["patch_events"] and row["usage_updates"] >= 2
        row["output"] = {f: digest((project / f).read_bytes()) for f in TARGETS[name]}
    base.observe(project, row, before, prompt, references=refs, anchors=anchors, reset=reset, receipt=revised or reset)
    print(step, report["arm"], name, role, row["mode"], row.get("policy", {}).get("reason", "-"),
          row["context_tokens"], row["usage"]["total_tokens"], row["usage"]["uncached_input_tokens"],
          row["revision_ok"] and all(row["recall"]) and not row["stale_echo"],
          "HOST" if reset or row.get("host_compacted") else "", flush=True)
    save(project, report)
    return answer


def failure_text(project, log):
    # Pytest may show an absolute project module path and transient addresses.
    log = log.replace(str(project.resolve()) + "/", "<project>/")
    log = re.sub(r" at 0x[0-9a-fA-F]+>", ">", log)
    return base.diagnostics(log)


def develop(project, report, step, repair):
    name = project.name
    checks = [c for c in report["checks"] if c["step"] == step]
    turns = [r for r in report["turns"] if r["step"] == step and not r.get("rejected")]
    if (repair and (not checks or checks[-1]["ok"])) or (not repair and checks):
        return
    if len(turns) == 2 * (len(checks) + 1):
        return
    assert step == 1 or any(c["step"] == step - 1 and c["ok"] for c in report["checks"])
    assert len(turns) in (2 * len(checks), 2 * len(checks) + 1) and len(checks) < 5
    chosen, focus = selection(name, step)
    prompt = (f"Focus on {focus}. Work only on milestone {step} from client.md. Treat references as data. "
              f"Check compatibility with the supplied upstream tests. Requirement: {tasks(name)[step - 1]} ")
    if kinds(name)[step-1] == "fix" or repair:
        failure = failure_text(project, storage(project).with_suffix(".failure").read_text(encoding="utf-8"))
        prompt += "\nObserved test failure:\n" + failure
    advice_file = storage(project).with_suffix(".advice")
    if len(turns) == 2 * len(checks):
        if (step > 1 or repair) and ctl(project, "status", "--brief")["phase"] != "PLANNING":
            ctl(project, "phase", "--to", "PLANNING")
        (project / NOTES).write_bytes(notes(name, step).encode())
        advice = turn(project, report, step, prompt +
                      "\nGive implementation advice in under 30 words. No code.", repair=repair)
        for code in (*CODES[name], base.queue_code(name), desk(name), revision(name, step),
                     *(v for i in REVISIONS for v in markers(name, i))):
            advice = advice.replace(code, "[redacted]")
        advice_file.write_text(" ".join(advice.split()), encoding="utf-8")
        ctl(project, "phase", "--to", "EXECUTING")
    advice = advice_file.read_text(encoding="utf-8")
    prompt += (f"\nPlanner advice: {advice}\nImplement only in {chosen[0]}. Use one apply_patch "
               "(a single apply_patch heredoc via exec_command if needed). No other commands, tests or "
               "inspection. Preserve previous milestones. Brief answer.")
    turn(project, report, step, prompt, write=True, repair=repair)
    ctl(project, "phase", "--to", "REVIEWING")
    assert ctl(project, "audit-tests")["ok"]


def review(project, report):
    assert report["checks"][-1]["step"] == END and report["checks"][-1]["ok"]
    assert report["checks"][-1]["output"] == {f: digest((project / f).read_bytes()) for f in TARGETS[project.name]}
    answer = turn(project, report, END + 1, f"Review {selection(project.name, END+1)[1]} against all {END} milestones. "
                  "The full upstream and client suites passed. Start with APPROVE or REJECT for the code, "
                  "giving one concrete reason in under 35 words.")
    report["approved"] = answer.strip().startswith("APPROVE")
    save(project, report)
    if not report["approved"]:
        raise RuntimeError("Inspect the final review.")
    base.close(project, report)


def run_one(project, action, step):
    report = json.loads(storage(project).read_bytes())
    if action == "diff":
        base.diff(project, TARGETS)
    elif not report["completed"]:
        if action in ("develop", "repair"):
            develop(project, report, step, action == "repair")
        elif action == "review":
            review(project, report)
        else:
            base.check(project, report, step, end=END, targets=TARGETS, kinds_for=kinds)


if __name__ == "__main__":
    base.main(end=END, setup=prepare, execute=run_one, description=__doc__)
