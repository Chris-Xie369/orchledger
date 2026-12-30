"""Resume an active v0.4.0, v0.5.0 or v0.6.0 run using the current build. No account or model is used."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

import live_handoff as check
from live_role_development import ROOT, RUNNER, SPEC, TEST, command

RELEASES = {
    "0.4.0": "b647aa731e57607d82827f5e600dab15bc63babf",
    "0.5.0": "3aa08bd31c52e1edaac3ac89bf68d33cc27c8f6c",
    "0.6.0": "73c26c9019df8347ad14b5db010eb12575e2dc83",
}


def probe(root, version, keep_change):
    ref = RELEASES[version]
    modern = version != "0.4.0"
    name = "orchledger" if modern else "orch-suite"
    flags = [] if modern else ["--migrate"]
    home = root / "home"
    home.mkdir()
    os.environ.update(HOME=str(home), USERPROFILE=str(home), ORCH_SUITE_CONFIG_HOME=str(root / "settings"),
                      ORCHLEDGER_CONFIG_HOME=str(root / "settings"), PYTHONDONTWRITEBYTECODE="1")
    old = root / version
    archive = root / "old.zip"
    subprocess.run(["git", "archive", "--format=zip", "-o", archive, ref], check=True, cwd=ROOT)
    with zipfile.ZipFile(archive) as package:
        package.extractall(old)
    project = root / "client project"
    project.mkdir()

    def install(source, host, folder, *args):
        return json.loads(command(project, sys.executable, source / "scripts/install.py",
                                  "install", "--host", host, "--dest", folder, *args))

    call = check.controller
    predecessor = root / f"plugins/{name}"
    dest = root / "plugins/orchledger"
    install(old, "codex", root / "codex")
    install(old, "antigravity", predecessor)
    assert call(project, "codex", "version")["version"] == version
    call(project, "codex", "config", "set", "--scope", "project", "--planner", "trial-model")
    original = (project / f".{name}.json").read_bytes()
    (predecessor / "custom").write_bytes(b"local edit")
    (project / SPEC).parent.mkdir()
    (project / SPEC).write_text("from src import value\n\ndef test_value():\n    assert value == 42\n", encoding="utf-8")
    (project / RUNNER).write_text("from src import value\nassert value == 42\n", encoding="utf-8")
    (project / "src.py").write_text("value = 41\n", encoding="utf-8")
    run = call(project, "codex", "init", "--mode", "orch-loop", "--lock-test", SPEC, "--lock-test", RUNNER)
    check.plan(project, run, ["src.py"], 1, ["Set value to 42"])
    call(project, "codex", "phase", "--to", "EXECUTING")
    (project / "src.py").write_text("value = 42\n", encoding="utf-8")
    call(project, "codex", "phase", "--to", "REVIEWING")
    verified = call(project, f"plugins/{name}", "verify", "--", *TEST, "tests")
    before = call(project, "codex", "status", "--brief")
    preview = install(ROOT, "antigravity", dest, *flags, "--dry-run")
    assert dest.exists() == modern and Path(preview["previous"]) == predecessor
    result = install(ROOT, "antigravity", dest, *flags)
    backup = Path(result["backup"])
    assert predecessor.exists() == modern and (backup / "custom").read_bytes() == b"local edit"
    assert (backup / "core/ledger.py").read_bytes() == (old / "core/ledger.py").read_bytes()
    assert call(project, "plugins/orchledger", "version")["version"] == json.loads((ROOT / "plugin.json").read_bytes())["version"]
    after = call(project, "plugins/orchledger", "status", "--brief")
    for key in ("run_id", "phase", "execution_id", "planned_sha256", "latest_verification"):
        assert after[key] == before[key], key
    assert "trial-model" in json.dumps(call(project, "plugins/orchledger", "config", "show"))
    assert (project / ".orchledger.json").exists() == modern
    assert (project / f".{name}.json").read_bytes() == original
    install(ROOT, "claude-code", root / "claude-code")
    check.receive(project, "claude-code", after)
    check.reject_change(project, "src.py", "stale:")
    check.reject_change(project, "plan.json", "Frozen plan changed")
    expected_id = verified["evidence"]["evidence_id"]
    assert after["latest_verification"]["evidence_id"] == expected_id
    if keep_change:
        (project / "src.py").write_text("value = 40 + 2\n", encoding="utf-8")
        assert "stale:" in call(project, "claude-code", "close", code=1)["message"]
        fresh = call(project, "claude-code", "verify", "--", *TEST, "tests")
        assert fresh["ok"] and fresh["audit"]["ok"] and fresh["evidence"]["passed"]
        assert fresh["evidence"]["evidence_id"] != verified["evidence"]["evidence_id"]
        assert fresh["evidence"]["execution_id"] == before["execution_id"]
        expected_id = fresh["evidence"]["evidence_id"]
    assert call(project, "claude-code", "close", "--brief")["phase"] == "COMPLETED"
    history = call(project, "plugins/orchledger", "status", "--run-id", run["run_id"])
    assert history["latest_verification"]["evidence_id"] == expected_id
    call(project, "plugins/orchledger", "config", "set", "--scope", "project", "--planner-effort", "medium")
    if not modern:
        assert (project / ".orch-suite.json").read_bytes() == original
    assert "trial-model" in (project / ".orchledger.json").read_text(encoding="utf-8")
    print(f"PASS: upgraded the v{version} installation and preserved a live run, evidence, settings and local edits.")
    print("PASS: original run closed with", "fresh evidence" if keep_change else "the original evidence after restoration")


if __name__ == "__main__":
    for version in RELEASES:
        for keep_change in (False, True):
            with tempfile.TemporaryDirectory(prefix="orchledger-upgrade-") as tmp:
                probe(Path(tmp).resolve(), version, keep_change)
