"""Integration tests for scripts/install.py (install + doctor) and .parallel-lock.json guard."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import stage_plan
from core import guard, ledger, worktree

REPO_ROOT = Path(__file__).resolve().parent.parent.parent


def test_install_selective_skills_claude_code_and_dry_run(tmp_path: Path) -> None:
    dry_dest = tmp_path / "dry-install"
    dry_proc = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "scripts" / "install.py"),
            "install",
            "--host",
            "claude-code",
            "--skills",
            "orchestrator,boost",
            "--dest",
            str(dry_dest),
            "--dry-run",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        check=False,
    )
    assert dry_proc.returncode == 0
    assert not dry_dest.exists()

    cc_dest = tmp_path / "cc-install"
    cc_proc = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "scripts" / "install.py"),
            "install",
            "--host",
            "claude-code",
            "--skills",
            "orchestrator,boost",
            "--dest",
            str(cc_dest),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        check=False,
    )
    assert cc_proc.returncode == 0
    assert (cc_dest / "skills" / "orchestrator" / "SKILL.md").is_file()
    assert (cc_dest / "skills" / "boost" / "SKILL.md").is_file()
    assert not (cc_dest / "skills" / "swarm").exists()
    assert (cc_dest / "core" / "guard.py").is_file()
    assert (cc_dest / ".claude-plugin" / "plugin.json").is_file()
    assert (cc_dest / "agents" / "orch-planner.md").is_file()

    codex_dest = tmp_path / "codex install"
    codex_proc = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "scripts" / "install.py"),
            "install",
            "--host",
            "codex",
            "--all",
            "--dest",
            str(codex_dest),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        check=False,
    )
    assert codex_proc.returncode == 0
    codex_hooks = json.loads((codex_dest / "hooks.json").read_text(encoding="utf-8"))
    command = codex_hooks["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
    result = subprocess.run(
        command, shell=True, input=json.dumps({"cwd": str(tmp_path)}),
        cwd=tmp_path, capture_output=True, text=True, check=True, timeout=15,
    )
    assert json.loads(result.stdout) == {}


def test_install_antigravity_bundle_passes_agy_strict_validate(tmp_path: Path) -> None:
    agy_dest = tmp_path / "agy-install"
    proc = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "scripts" / "install.py"),
            "install",
            "--host",
            "antigravity",
            "--all",
            "--dest",
            str(agy_dest),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    for expected in (
        "plugin.json",
        "hooks.json",
        "rules/AGENTS.md",
        "assets/logo.svg",
        "core/guard.py",
        "skills/orchestrator/SKILL.md",
    ):
        assert (agy_dest / expected).is_file()

    if shutil.which("agy"):
        val = subprocess.run(
            ["agy", "plugin", "validate", "--strict", str(agy_dest)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            check=False,
        )
        assert val.returncode == 0, val.stdout + "\n" + val.stderr


def test_install_doctor_passes_all_probes() -> None:
    proc = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "install.py"), "doctor", "--json"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    report = json.loads(proc.stdout)
    assert report["ok"] is True
    assert all(c["ok"] is True for c in report["checks"])


def test_guard_enforces_parallel_lock_for_worker_id(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    run = ledger.init_run(str(tmp_path), "orch-swarm", run_id="swarm-lock-test")
    run.update_scope(allowed_write_paths=["src/a.py", "src/b.py"])
    stage_plan(run)
    run.transition_phase("EXECUTING", reason="wave 1")
    worktree.write_parallel_lock(
        tmp_path,
        {"worker-a": ["src/a.py"], "worker-b": ["src/b.py"]},
        shared_base=["src/base.py"],
    )

    # worker-a writing src/b.py -> denied
    payload_bad = {
        "cwd": str(tmp_path),
        "worker_id": "worker-a",
        "toolCall": {"id": "1", "name": "write_file", "args": {"Path": "src/b.py"}},
    }
    out_bad, dec_bad = guard.process_hook_stdin(
        "antigravity", "PreToolUse", json.dumps(payload_bad)
    )
    assert dec_bad.allowed is False
    assert out_bad["decision"] == "deny"

    # worker-a writing inside its worktree path to src/a.py -> allowed
    payload_good = {
        "cwd": str(tmp_path),
        "worker_id": "worker-a",
        "toolCall": {
            "id": "2",
            "name": "write_file",
            "args": {"Path": ".orch/worktrees/worker-a/src/a.py"},
        },
    }
    out_good, dec_good = guard.process_hook_stdin(
        "antigravity", "PreToolUse", json.dumps(payload_good)
    )
    assert dec_good.allowed is True
    assert dec_good.action == "defer"
    assert out_good["decision"] == "allow"


def test_opencode_installed_adapter_checks_external_project(tmp_path: Path) -> None:
    import os
    import shutil

    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is unavailable")

    dest = tmp_path / "installed OrchLedger bundle"
    project = tmp_path / "external repository"
    project.mkdir()
    subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts/install.py"), "install",
         "--host", "opencode", "--all", "--dest", str(dest)],
        check=True, capture_output=True,
    )
    config = json.loads((dest / "opencode.json").read_text(encoding="utf-8"))
    script = """
const plugin = (await import(process.argv[1])).default;
const hooks = await plugin.server({ directory: process.argv[2] });
try {
  await hooks["tool.execute.before"](
    {tool: "bash", sessionID: "fixture", callID: "fixture"}, { args: { command: "touch sample.txt" } });
  console.log("deferred");
} catch (error) {
  console.log(error.message);
}
"""
    command = [node, "--input-type=module", "-e", script, config["plugin"][0], str(project)]
    env = dict(os.environ, ORCHLEDGER_PYTHON=sys.executable)
    result = subprocess.run(command, cwd=project, env=env, check=True, capture_output=True, text=True)
    assert result.stdout.strip() == "deferred"
    ledger.init_run(str(project), "orch-loop")
    result = subprocess.run(command, cwd=project, env=env, check=True, capture_output=True, text=True)
    assert "Blocked in read-only phase" in result.stdout


def test_antigravity_ledger_default_and_upgrade_preserve_full_bundle(tmp_path: Path) -> None:
    dest = tmp_path / "installed OrchLedger bundle"

    def install(*flags):
        result = subprocess.run(
            [sys.executable, str(REPO_ROOT / "scripts/install.py"), "install",
             "--host", "antigravity", "--dest", str(dest), *flags],
            text=True, capture_output=True, check=True,
        )
        return json.loads(result.stdout)

    assert install()["bundle"] == "ledger"
    assert not (dest / "skills").exists()
    assert not (dest / "rules").exists()
    assert (dest / "hooks.json").is_file()
    assert install("--bundle", "full")["skills"] == ["boost", "orchestrator", "route", "swarm", "teamwork"]
    (dest / "custom.txt").write_text("local")
    dry = install("--dry-run")
    assert dry["replaces_existing"] is True and (dest / "skills/swarm/SKILL.md").is_file()
    switched = install()
    assert not (dest / "skills").exists()
    backup = Path(switched["backup"])
    assert dest.parent.resolve() in backup.parents and (backup / "skills/swarm/SKILL.md").is_file()
    assert (backup / "custom.txt").read_text() == "local"
    dest.rename(tmp_path / "ledger-copy")
    backup.rename(dest)
    assert (dest / "skills/swarm/SKILL.md").is_file()


def test_controller_diagnostics_identify_the_installed_build(tmp_path: Path) -> None:
    def install(name, *flags):
        target = tmp_path / name
        subprocess.run([sys.executable, str(REPO_ROOT / "scripts/install.py"), "install",
                        "--host", "antigravity", "--dest", str(target), *flags],
                       capture_output=True, check=True)
        raw = subprocess.check_output([sys.executable, str(target / "core/orchctl.py"), "version"], text=True)
        return target, json.loads(raw)

    ledger_dest, ledger_info = install("ledger install")
    full_dest, full_info = install("full install", "--bundle", "full")
    assert ledger_info["name"] == "OrchLedger"
    assert ledger_info["version"] == full_info["version"]
    assert ledger_info["build_id"] != full_info["build_id"]
    assert Path(ledger_info["install_path"]) == ledger_dest.resolve()
    assert Path(full_info["install_path"]) == full_dest.resolve()
