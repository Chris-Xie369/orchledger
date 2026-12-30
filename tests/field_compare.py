"""Paired, quota-bearing Claude Code trial. No model call without --live.

Use an unpublished output directory outside the repository. Never execute or
apply the returned text here. See docs/evaluation.zh-CN.md for review rules.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

CASES = Path(__file__).with_name("field_cases.json")
SKILLS = {"boost", "orchestrator", "route", "swarm", "teamwork"}
TREE = "1db4c7e6f6ce56b19dde77be1cc7eac39ef41eb34ea842243e354f3df256cce9"
# name, file, source excerpt (one-based inclusive)
SOURCES = {"C1": ("click-8.2.1", "src/click/types.py", 256, 375),
           "C2": ("packaging-25.0", "src/packaging/utils.py", 36, 55)}
HASHES = {
    "C1": "2814d1c4ddbc711d5567999bf62257f7c3104b0fe9f521b3963a9f108f33e53c",
    "C2": "d05dc787d385b9182b8538066549792b6d85bf560fdad665d73ff680eea42620",
}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def fingerprint(plugin):
    return digest(b"".join(p.relative_to(plugin).as_posix().encode() + b"\0" +
                           hashlib.sha256(p.read_bytes()).digest()
                           for p in sorted(plugin.rglob("*")) if p.is_file()))


def prompt(case, sources):
    if case["target"] != "code":
        return case["prompt"] + "\nUse only the supplied facts. Reply concisely in the question's language."
    directory, path, start, end = SOURCES[case["id"]]
    content = (sources / directory / path).read_bytes()
    if digest(content) != HASHES[case["id"]]:
        raise ValueError(f"Unexpected source file for {case['id']}")
    lines = content.decode().splitlines()
    return (case["prompt"] + "\nReturn only a JSON array of exact replacements. Each object has "
            "two strings old and new. Each old must match exactly once in the original file. "
            "No markdown or explanations. Do not change tests.\n" + path + "\n" +
            "\n".join(lines[start - 1:end]))


def trial_settings():
    # Tool allowlists alone do not prevent a competing plugin from loading.
    result = subprocess.run(["claude", "plugin", "list", "--json"], check=True, text=True,
                            capture_output=True, timeout=30)
    disabled = {p["id"]: False for p in json.loads(result.stdout) if p.get("enabled")}
    return json.dumps({"disableAllHooks": True, "enabledPlugins": disabled})


def invoke(text, plugin, settings):
    cmd = ["claude", "-p", "--no-session-persistence", "--no-chrome", "--strict-mcp-config",
           "--permission-mode", "dontAsk", "--tools", "Skill", "--allowedTools",
           *sorted(f"Skill(orchledger:{name})" for name in SKILLS),
           "--output-format", "stream-json", "--verbose", "--max-turns", "4",
           "--settings", settings, "--setting-sources", "user"]
    # User skills can remain listed even when their invocation is denied.
    personal = {p.parent.name for root in (".agents", ".claude")
                for p in (Path.home() / root / "skills").glob("*/SKILL.md")}
    if personal:
        cmd.extend(["--disallowedTools", *sorted(f"Skill({name})" for name in personal)])
    if plugin:
        cmd.extend(["--plugin-dir", str(plugin)])
    with tempfile.TemporaryDirectory(prefix="field-") as scratch:
        start = time.monotonic()
        p = subprocess.run(cmd, cwd=scratch, input=text, text=True, timeout=120,
                           capture_output=True, env=dict(os.environ, CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1"))
        seconds = round(time.monotonic() - start, 2)
        clean = not any(Path(scratch).iterdir())
    rows = [json.loads(line) for line in p.stdout.splitlines() if line.strip()]
    init = next((x for x in rows if x.get("subtype") == "init"), {})
    result = next((x for x in reversed(rows) if x.get("type") == "result"), {})
    available = sorted(init.get("skills", []))
    ours = [name.split(":")[-1] for name in available if name.startswith("orchledger:")]
    calls = [item for row in rows if row["type"] == "assistant"
             for item in row["message"]["content"] if item.get("type") == "tool_use"]
    invoked = [item["input"].get("skill", "") for item in calls if item["name"] == "Skill"]
    successful = {item.get("tool_use_id") for row in rows if row.get("type") == "user"
                  for item in row["message"]["content"] if isinstance(item, dict)
                  and item.get("type") == "tool_result" and not item.get("is_error")}
    used = [item["input"]["skill"] for item in calls if item["name"] == "Skill"
            and item["id"] in successful]
    usage = result.get("usage", {})
    tokens = [usage.get(k) for k in ("input_tokens", "cache_read_input_tokens",
                                      "cache_creation_input_tokens", "output_tokens")]
    others = [name for name in available if not name.startswith("orchledger:")]
    commands = sorted(n for n in init.get("slash_commands", []) if not n.startswith("orchledger:"))
    ok = (p.returncode == 0 and result.get("subtype") == "success" and not result.get("is_error")
          and bool(result.get("result")) and clean and len(calls) == len(invoked)
          and init.get("tools") == ["Skill"] and not any(":" in n for n in others)
          and all(isinstance(n, int) and n >= 0 for n in tokens) and sum(tokens) > 0
          and all(n.startswith("orchledger:") for n in used)
          and set(ours) == (SKILLS if plugin else set()) and bool(init.get("model")))
    return dict(ok=ok, status=result.get("subtype"), model=init.get("model"), skills=ours,
                other_catalog=digest(json.dumps([others, commands]).encode()), seconds=seconds,
                tokens=tokens, invoked=invoked, used=used, answer=result.get("result", ""))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("sources", type=Path)
    ap.add_argument("output", type=Path)
    ap.add_argument("--live", action="store_true", required=True)
    ap.add_argument("--probe", action="store_true")
    args = ap.parse_args()
    plugin = args.sources.resolve() / "plugins/orchledger"
    if (plugin.is_symlink() or any(p.is_symlink() for p in plugin.rglob("*"))
            or fingerprint(plugin) != TREE):
        ap.error("Use the exact v0.7.0 Git plugin directory.")
    cases = json.loads(CASES.read_text(encoding="utf-8"))
    if args.probe:
        cases = [dict(id="probe", target=None, prompt="Reply with only OK.")]
    prompts = [prompt(case, args.sources) for case in cases]
    if Path(__file__).resolve().parents[1] in args.output.resolve().parents:
        ap.error("Store private answers outside the repository.")
    settings = trial_settings()
    args.output.mkdir(mode=0o700)
    with (args.output / "private.jsonl").open("x", encoding="utf-8") as log:
        for index, case in enumerate(cases):
            text = prompts[index]
            pair = []
            for arm in ("BA" if index % 2 else "AB"):
                if args.probe and arm == "B":
                    text = ("Use the Skill tool to invoke orchledger:orchestrator. In 10 words, "
                            "should I resume while another writer is active?")
                try:
                    event = invoke(text, plugin if arm == "B" else None, settings)
                except (subprocess.TimeoutExpired, OSError, json.JSONDecodeError) as exc:
                    event = dict(ok=False, status=type(exc).__name__, seconds=None)
                if args.probe and arm == "B" and "orchledger:orchestrator" not in event.get("used", []):
                    event["ok"] = False
                event.update(id=case["id"], arm=arm, prompt_sha256=digest(text.encode()))
                log.write(json.dumps(event, ensure_ascii=False) + "\n")
                log.flush()
                print(case["id"], arm, event["status"], event["ok"], event["seconds"], flush=True)
                if not event["ok"]:
                    raise SystemExit("Stop and inspect the invalid session locally.")
                pair.append(event)
            if any(pair[0][k] != pair[1][k] for k in ("model", "other_catalog")):
                raise SystemExit("Pair invalid: model or other skills changed.")


if __name__ == "__main__":
    main()
