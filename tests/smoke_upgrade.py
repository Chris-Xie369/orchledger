"""Resume an active v0.4.0 run using v0.5.0. No account or model is used."""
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

BASE = "b647aa731e57607d82827f5e600dab15bc63babf"


def probe(root):
    home = root / "home"
    home.mkdir()
    os.environ.update(HOME=str(home), USERPROFILE=str(home), ORCH_SUITE_CONFIG_HOME=str(root / "settings"),
                      ORCHLEDGER_CONFIG_HOME=str(root / "settings"), PYTHONDONTWRITEBYTECODE="1")
    old = root / "0.4.0"
    archive = root / "old.zip"
    subprocess.run(["git", "archive", "--format=zip", "-o", archive, BASE], check=True, cwd=ROOT)
    with zipfile.ZipFile(archive) as package:
        package.extractall(old)
    project = root / "client project"
    project.mkdir()

    def install(source, host, folder, *args):
        return json.loads(command(project, sys.executable, source / "scripts/install.py",
                                  "install", "--host", host, "--dest", folder, *args))

    call = check.controller
    predecessor = root / "plugins/orch-suite"
    dest = root / "plugins/orchledger"
    install(old, "codex", root / "codex")
    install(old, "antigravity", predecessor)
    assert call(project, "codex", "version")["version"] == "0.4.0"
    call(project, "codex", "config", "set", "--scope", "project", "--planner", "trial-model")
    original = (project / ".orch-suite.json").read_bytes()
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
    verified = call(project, "plugins/orch-suite", "verify", "--", *TEST, "tests")
    before = call(project, "codex", "status", "--brief")
    preview = install(ROOT, "antigravity", dest, "--migrate", "--dry-run")
    assert not dest.exists() and Path(preview["previous"]) == predecessor
    result = install(ROOT, "antigravity", dest, "--migrate")
    backup = Path(result["backup"])
    assert not predecessor.exists() and (backup / "custom").read_bytes() == b"local edit"
    assert (backup / "core/ledger.py").read_bytes() == (old / "core/ledger.py").read_bytes()
    assert call(project, "plugins/orchledger", "version")["version"] == "0.5.0"
    after = call(project, "plugins/orchledger", "status", "--brief")
    for key in ("run_id", "phase", "execution_id", "planned_sha256", "latest_verification"):
        assert after[key] == before[key], key
    assert "trial-model" in json.dumps(call(project, "plugins/orchledger", "config", "show"))
    assert not (project / ".orchledger.json").exists()
    install(ROOT, "claude-code", root / "claude-code")
    check.receive(project, "claude-code", after)
    check.reject_change(project, "src.py", "stale:")
    check.reject_change(project, "plan.json", "Frozen plan changed")
    assert call(project, "claude-code", "close", "--brief")["phase"] == "COMPLETED"
    history = call(project, "plugins/orchledger", "status", "--run-id", run["run_id"])
    assert history["latest_verification"]["evidence_id"] == verified["evidence"]["evidence_id"]
    call(project, "plugins/orchledger", "config", "set", "--scope", "project", "--planner-effort", "medium")
    assert (project / ".orch-suite.json").read_bytes() == original
    assert "trial-model" in (project / ".orchledger.json").read_text(encoding="utf-8")
    print("PASS: migrated the v0.4.0 installation and preserved a live run, evidence, settings and local edits.")
    print("PASS: v0.5.0 refused drift, then closed the original run in a different installation.")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="orchledger-upgrade-") as tmp:
        probe(Path(tmp).resolve())
