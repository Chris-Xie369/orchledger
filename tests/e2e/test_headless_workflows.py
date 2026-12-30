"""Headless subprocess end-to-end tests across all four orchestration modes & installer."""

from __future__ import annotations

import json
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List

import pytest

from conftest import stage_plan
from core import ledger

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
CONTROLLER = REPO_ROOT / "core/orchctl.py"


def _run_orchctl(workspace: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(CONTROLLER), "--workspace", str(workspace)]
        + list(args),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        check=False,
    )


@pytest.fixture
def installed_controller(tmp_path_factory, monkeypatch, record_property):
    dest = tmp_path_factory.mktemp("external install")
    subprocess.run([sys.executable, str(REPO_ROOT / "scripts/install.py"), "install", "--dest", str(dest)],
                   check=True, capture_output=True, text=True)
    controller = dest / "core/orchctl.py"
    monkeypatch.setattr(sys.modules[__name__], "CONTROLLER", controller)
    identity = json.loads(subprocess.check_output([sys.executable, str(controller), "version"], text=True))
    record_property("build_id", identity["build_id"])
    return record_property


def _run_guard(host: str, event: str, payload: Dict[str, Any]) -> subprocess.CompletedProcess:
    return subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "core" / "guard.py"),
            "--host",
            host,
            "--event",
            event,
        ],
        input=json.dumps(payload),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        check=False,
    )


def _init_git(repo: Path, files: Dict[str, str]) -> None:
    subprocess.run(["git", "init"], cwd=str(repo), check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    subprocess.run(["git", "config", "user.email", "e2e@example.com"], cwd=str(repo), check=True)
    subprocess.run(["git", "config", "user.name", "E2E Runner"], cwd=str(repo), check=True)
    for rel, content in files.items():
        fpath = repo / rel
        fpath.parent.mkdir(parents=True, exist_ok=True)
        fpath.write_text(content, encoding="utf-8")
        subprocess.run(["git", "add", rel], cwd=str(repo), check=True)
    subprocess.run(["git", "commit", "-m", "initial"], cwd=str(repo), check=True, stdout=subprocess.PIPE)


def test_e2e_orch_loop_full_lifecycle(tmp_path: Path) -> None:
    _init_git(
        tmp_path,
        {
            "src/calc.py": "def add(a, b):\n    return a - b\n",
            "tests/test_calc.py": "from src.calc import add\n\ndef test_add():\n    assert add(2, 3) == 5\n",
        },
    )

    # 1. Route intent
    route_res = _run_orchctl(
        tmp_path, "route", "--prompt", "Plan and implement fix for add() bug with unit tests"
    )
    assert route_res.returncode == 0
    assert json.loads(route_res.stdout)["target"] == "orch-loop"

    # 2. Initialize orch-loop run with locked test & write scope
    init_res = _run_orchctl(
        tmp_path,
        "init",
        "--mode",
        "orch-loop",
        "--lock-test",
        "tests/test_calc.py",
        "--allow-write",
        "src/calc.py",
    )
    assert init_res.returncode == 0

    # 3. PreToolUse blocks mutation while in PLANNING
    g_plan = _run_guard(
        "antigravity",
        "PreToolUse",
        {
            "cwd": str(tmp_path),
            "toolCall": {"id": "1", "name": "write_file", "args": {"Path": "src/calc.py"}},
        },
    )
    assert json.loads(g_plan.stdout)["decision"] == "deny"

    # 4. Transition to EXECUTING and apply fix
    stage_plan(ledger.load_active_run(str(tmp_path)), [sys.executable, "-c", "from src.calc import add; assert add(2, 3) == 5; print('PASS')"])
    assert _run_orchctl(tmp_path, "phase", "--to", "EXECUTING", "--reason", "plan approved").returncode == 0
    (tmp_path / "src" / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")

    # 5. Stop is blocked before verification evidence is recorded
    g_stop_fail = _run_guard("antigravity", "Stop", {"cwd": str(tmp_path), "terminationReason": "NO_TOOL_CALL"})
    assert json.loads(g_stop_fail.stdout)["decision"] == "continue"

    # 6. Verify with real python test execution -> passes
    ver_res = _run_orchctl(
        tmp_path,
        "verify",
        "--",
        sys.executable,
        "-c",
        "from src.calc import add; assert add(2, 3) == 5; print('PASS')",
    )
    assert ver_res.returncode == 0
    assert json.loads(ver_res.stdout)["ok"] is True

    # 7. Transition to REVIEWING, Stop allowed, close COMPLETED
    assert _run_orchctl(tmp_path, "phase", "--to", "REVIEWING", "--reason", "verified").returncode == 0
    g_stop_ok = _run_guard("antigravity", "Stop", {"cwd": str(tmp_path), "terminationReason": "NO_TOOL_CALL"})
    assert json.loads(g_stop_ok.stdout)["decision"] == "allow"
    assert _run_orchctl(tmp_path, "close", "--status", "COMPLETED", "--reason", "done").returncode == 0


def test_e2e_orch_boost_tamper_and_circuit_breaker(tmp_path: Path) -> None:
    _init_git(
        tmp_path,
        {
            "tests/test_inv.py": "def test_invariant():\n    assert 10 == 10\n",
        },
    )
    assert (
        _run_orchctl(
            tmp_path,
            "init",
            "--mode",
            "orch-boost",
            "--lock-test",
            "tests/test_inv.py",
        ).returncode
        == 0
    )
    stage_plan(ledger.load_active_run(str(tmp_path)))
    assert _run_orchctl(tmp_path, "phase", "--to", "EXECUTING", "--reason", "baseline locked").returncode == 0

    # Tamper locked test -> PostToolUse blocks and triggers integrity_violation
    (tmp_path / "tests" / "test_inv.py").write_text("def test_invariant():\n    pass\n", encoding="utf-8")
    g_post = _run_guard(
        "hermes",
        "PostToolUse",
        {"cwd": str(tmp_path), "tool_name": "Edit"},
    )
    post_out = json.loads(g_post.stdout)
    assert post_out["action"] == "replan"
    assert post_out["replan_trigger"] == "integrity_violation"

    # Restore test, re-enter EXECUTING, and hit max_challenge_rounds=3 -> HALTED
    (tmp_path / "tests" / "test_inv.py").write_text("def test_invariant():\n    assert 10 == 10\n", encoding="utf-8")
    assert _run_orchctl(tmp_path, "phase", "--to", "PLANNING", "--reason", "fix test").returncode == 0
    stage_plan(ledger.load_active_run(str(tmp_path)))
    assert _run_orchctl(tmp_path, "phase", "--to", "EXECUTING", "--reason", "retry").returncode == 0
    assert _run_orchctl(tmp_path, "challenge", "--reason", "round 1").returncode == 0
    assert _run_orchctl(tmp_path, "challenge", "--reason", "round 2").returncode == 0
    c3 = _run_orchctl(tmp_path, "challenge", "--reason", "round 3")
    assert c3.returncode == 2
    assert json.loads(c3.stdout)["phase"] == "HALTED"

    # HALTED blocks Claude Code PreToolUse fail-closed
    g_halted = _run_guard(
        "claude-code",
        "PreToolUse",
        {"cwd": str(tmp_path), "tool_name": "Edit", "tool_input": {"file_path": "src/a.py"}},
    )
    assert json.loads(g_halted.stdout)["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_e2e_orch_swarm_wave_lock_board_and_worktree(tmp_path: Path) -> None:
    _init_git(
        tmp_path,
        {
            "pkg/__init__.py": "",
            "pkg/base.py": "BASE = 1\n",
            "pkg/leaf_a.py": "from pkg.base import BASE\n",
            "pkg/leaf_b.py": "from pkg.base import BASE\n",
        },
    )
    assert _run_orchctl(tmp_path, "init", "--mode", "orch-swarm").returncode == 0

    analyze_res = _run_orchctl(
        tmp_path,
        "worktree",
        "--action",
        "analyze",
        "--files",
        "pkg/base.py",
        "pkg/leaf_a.py",
        "pkg/leaf_b.py",
    )
    assert analyze_res.returncode == 0
    assert json.loads(analyze_res.stdout)["shared_base"] == ["pkg/base.py"]

    lock_res = _run_orchctl(
        tmp_path,
        "worktree",
        "--action",
        "lock",
        "--assignments-json",
        json.dumps({"worker-a": ["pkg/leaf_a.py"], "worker-b": ["pkg/leaf_b.py"]}),
        "--shared-base",
        "pkg/base.py",
    )
    assert lock_res.returncode == 0

    wt_res = _run_orchctl(tmp_path, "worktree", "--action", "create", "--worker", "worker-a")
    assert wt_res.returncode == 0
    wt_path = Path(json.loads(wt_res.stdout)["path"])

    stage_plan(ledger.load_active_run(str(tmp_path)))
    assert _run_orchctl(tmp_path, "phase", "--to", "EXECUTING", "--reason", "wave 1").returncode == 0
    assert _run_orchctl(tmp_path, "board", "--action", "register", "--name", "worker-a", "--state", "working").returncode == 0
    assert _run_orchctl(tmp_path, "board", "--action", "post", "--sender", "worker-a", "--body", "@verifier ready").returncode == 0

    read_res = _run_orchctl(tmp_path, "board", "--action", "read", "--recipient", "verifier")
    assert len(json.loads(read_res.stdout)["messages"]) == 1

    # Dirty worktree removal is blocked without --force, succeeds with --force
    (wt_path / "dirty.txt").write_text("wip\n", encoding="utf-8")
    assert _run_orchctl(tmp_path, "worktree", "--action", "remove", "--worker", "worker-a").returncode == 1
    assert _run_orchctl(tmp_path, "worktree", "--action", "remove", "--worker", "worker-a", "--force").returncode == 0


@pytest.mark.parametrize("legacy_handoff", [False, True])
def test_e2e_orch_teamwork_scope_four_gates_and_rotation(tmp_path: Path, installed_controller, legacy_handoff) -> None:
    _init_git(
        tmp_path,
        {
            "src/mod.py": "def ok():\n    return True\n",
            "tests/test_mod.py": "from src.mod import ok\n\ndef test_ok():\n    assert ok() is True\n",
        },
    )
    assert (
        _run_orchctl(
            tmp_path,
            "init",
            "--mode",
            "orch-teamwork",
            "--integrity",
            "benchmark",
            "--lock-test",
            "tests/test_mod.py",
        ).returncode
        == 0
    )
    scope_json = json.dumps(
        {
            "goal": "Benchmark-audited delivery",
            "milestones": ["M1", "M2"],
            "in_scope": ["src/mod.py"],
            "out_of_scope": ["docs/"],
        }
    )
    assert _run_orchctl(tmp_path, "teamwork", "--action", "lock-scope", "--scope-json", scope_json).returncode == 0
    stage_plan(ledger.load_active_run(str(tmp_path)), [sys.executable, "-c", "from src.mod import ok; assert ok() is True"])
    assert _run_orchctl(tmp_path, "phase", "--to", "EXECUTING", "--reason", "start M1").returncode == 0

    # Benchmark mode blocks modifying locked test via PreToolUse
    g_bench = _run_guard(
        "codex",
        "PreToolUse",
        {"cwd": str(tmp_path), "tool_name": "write_file", "tool_input": {"path": "tests/test_mod.py"}},
    )
    assert json.loads(g_bench.stdout)["hookSpecificOutput"]["permissionDecision"] == "deny"

    assert _run_orchctl(tmp_path, "phase", "--to", "REVIEWING", "--reason", "audit M1").returncode == 0
    assert (
        _run_orchctl(
            tmp_path,
            "verify",
            "--",
            sys.executable,
            "-c",
            "from src.mod import ok; assert ok() is True",
        ).returncode
        == 0
    )

    run = ledger.load_active_run(str(tmp_path))
    check = [sys.executable, "-c", "from src.mod import ok; assert ok() is True"]

    def review(milestone):
        from concurrent.futures import ThreadPoolExecutor
        evidence_id = run.load()["latest_verification"]["evidence_id"]
        def gate_check(gate):
            return _run_orchctl(
                tmp_path, "teamwork", "--action", "gate", "--milestone", milestone,
                "--gate", gate, "--passed", "--reviewer", "auditor", "--evidence-ref", evidence_id,
            )
        gates = ("spec_conformance", "test_integrity", "security_and_regressions", "handoff_completeness")
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(gate_check, gates))
        assert all(item.returncode == 0 for item in results), [item.stdout for item in results]
        result = _run_orchctl(tmp_path, "teamwork", "--action", "rotate", "--milestone", milestone)
        assert result.returncode == 0, result.stdout
        return json.loads(result.stdout)

    assert review("M1")["current_milestone"] == "M2"
    assert _run_orchctl(tmp_path, "close").returncode != 0
    assert run.load()["phase"] == "PLANNING"
    duplicate = _run_orchctl(tmp_path, "teamwork", "--action", "rotate", "--milestone", "M1")
    assert json.loads(duplicate.stdout)["current_milestone"] == "M2"

    stage_plan(run, check)
    run.transition_phase("EXECUTING")
    run.transition_phase("REVIEWING")
    assert _run_orchctl(tmp_path, "verify", "--", *check).returncode == 0
    original = review("M2")
    assert original["current_milestone"] is None
    old_fingerprint = original["handoff"]["review"]["binding"]["fingerprint"]
    if legacy_handoff:
        original["handoff"].pop("review")
        Path(original["handoff_path"]).write_text(json.dumps(original["handoff"]), encoding="utf-8")
    (tmp_path / "src/mod.py").write_text("def ok():\n    return True  # revised after review\n")
    assert _run_orchctl(tmp_path, "verify", "--", *check).returncode == 0
    rejected = _run_orchctl(tmp_path, "close")
    assert rejected.returncode != 0 and "spec_conformance" in rejected.stdout
    assert _run_orchctl(tmp_path, "teamwork", "--action", "reopen-review", "--milestone", "M2").returncode == 0
    revised = review("M2")
    assert revised["handoff"]["review"]["binding"]["fingerprint"] != old_fingerprint
    archives = list((run.run_dir / "handoffs/history").glob("M2-*.json"))
    assert json.loads(archives[0].read_text()) == original["handoff"]
    assert revised["completed_milestones"] == ["M1", "M2"]
    closed = _run_orchctl(tmp_path, "close")
    assert closed.returncode == 0
    installed_controller("evidence_id", json.loads(closed.stdout)["latest_verification"]["evidence_id"])
    installed_controller("result", json.loads(closed.stdout)["phase"])



def test_e2e_installer_full_antigravity_and_doctor(tmp_path: Path) -> None:
    dest = tmp_path / "full-plugin"
    inst = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "scripts" / "install.py"),
            "install",
            "--host",
            "antigravity",
            "--all",
            "--dest",
            str(dest),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        check=False,
    )
    assert inst.returncode == 0
    summary = json.loads(inst.stdout)
    assert len(summary["skills"]) == 5
    assert "orchestrator" in summary["skills"]
    for expected in (
        "plugin.json",
        "hooks.json",
        "rules/AGENTS.md",
        "assets/logo.svg",
        "core/guard.py",
    ):
        assert (dest / expected).is_file()

    if shutil.which("agy"):
        agy = subprocess.run(
            ["agy", "plugin", "validate", "--strict", str(dest)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            check=False,
        )
        assert agy.returncode == 0, agy.stdout + "\n" + agy.stderr

    doc = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "install.py"), "doctor", "--json"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        check=False,
    )
    assert doc.returncode == 0
    assert json.loads(doc.stdout)["ok"] is True


@pytest.mark.parametrize("manual", ["docs/guide.md", "docs/guide.zh-CN.md"])
def test_guide_quickstart_completes_from_external_project(tmp_path: Path, manual: str) -> None:
    dest = tmp_path / "installed OrchLedger bundle"
    project = tmp_path / "external project"
    project.mkdir()
    test_path = "tests/unit/test_target.py"
    _init_git(
        project,
        {
            "src/target.py": "def add(a, b):\n    return a - b\n",
            test_path: "from src.target import add\n\ndef test_add():\n    assert add(2, 3) == 5\n",
        },
    )
    baseline = subprocess.run(
        [sys.executable, "-m", "pytest", "tests/", "-q"],
        cwd=project,
        capture_output=True,
        text=True,
    )
    assert baseline.returncode == 1, baseline.stdout + baseline.stderr

    subprocess.run(
        [
            sys.executable, str(REPO_ROOT / "scripts/install.py"), "install",
            "--host", "antigravity", "--all", "--dest", str(dest),
        ],
        check=True,
        capture_output=True,
        text=True,
    )

    # Execute the published lifecycle commands against the installed controller.
    # Parse the shell arguments so CI can run the same examples on Windows.
    guide = (REPO_ROOT / manual).read_text(encoding="utf-8")
    blocks = re.findall(r"```bash\n(.*?)```", guide, re.S)
    plan_block, = re.findall(r"```json\n(.*?)```", guide, re.S)
    sample_plan = json.loads(plan_block)
    for check in sample_plan["verification_commands"]:
        python, *args = shlex.split(check["command"])
        assert python == "python3"
        check["command"] = shlex.join([sys.executable, *args])
    start = next(i for i, block in enumerate(blocks) if "init --mode orch-loop" in block)
    workflow = blocks[start:start + 4]
    for line in "".join(workflow).splitlines():
        if not line.strip() or line.startswith(("#", "ORCHCTL=")):
            continue
        python, *args = shlex.split(line)
        assert python == "python3"
        args = [
            str(dest / "core/orchctl.py") if arg == "$ORCHCTL"
            else sys.executable if arg == "python3"
            else arg
            for arg in args
        ]
        result = subprocess.run(
            [sys.executable, *args], cwd=project, capture_output=True, text=True,
        )
        assert result.returncode == 0, f"{line}\n{result.stdout}{result.stderr}"
        if args[1:3] == ["init", "--mode"]:
            sample_plan["run_id"] = json.loads(result.stdout)["run_id"]
            (project / "plan.json").write_text(json.dumps(sample_plan), encoding="utf-8")
        if args[1:4] == ["phase", "--to", "EXECUTING"]:
            (project / "src/target.py").write_text("def add(a, b):\n    return sum((a, b))\n", encoding="utf-8")

    run_dir, = (project / ".orch/runs").iterdir()
    state = json.loads((run_dir / "state.json").read_text(encoding="utf-8"))
    assert state["phase"] == "COMPLETED"
    assert state["latest_verification"]["exit_code"] == 0
    assert not (project / ".orch/active_run.json").exists()
    subprocess.run(["git", "diff", "--exit-code", "HEAD", "--", test_path], cwd=project, check=True)


def test_swarm_checks_combined_code_before_delivery(tmp_path: Path) -> None:
    _init_git(tmp_path, {"a.py": "VALUE = 0\n", "b.py": "VALUE = 0\n"})
    run = ledger.init_run(str(tmp_path), "orch-swarm", allowed_write_paths=["a.py", "b.py"])
    check = [sys.executable, "-B", "-c", "import a,b; assert a.VALUE + b.VALUE < 2"]
    stage_plan(run, check)
    assignment = json.dumps({"a": ["a.py"], "b": ["b.py"]})
    assert _run_orchctl(tmp_path, "worktree", "--action", "lock", "--assignments-json", assignment).returncode == 0
    run.transition_phase("EXECUTING")
    for worker in ("a", "b"):
        created = _run_orchctl(tmp_path, "worktree", "--action", "create", "--worker", worker)
        assert created.returncode == 0, created.stdout
        directory = Path(json.loads(created.stdout)["path"])
        (directory / (worker + ".py")).write_text("VALUE = 1\n")
        subprocess.run(["git", "commit", "-am", "change " + worker], cwd=directory, check=True, capture_output=True)
        subprocess.run(check, cwd=directory, check=True)
        merged = _run_orchctl(tmp_path, "worktree", "--action", "merge", "--worker", worker)
        assert merged.returncode == 0, merged.stdout
    run.transition_phase("REVIEWING")
    assert _run_orchctl(tmp_path, "verify", "--", *check).returncode == 1
    assert _run_orchctl(tmp_path, "close").returncode != 0
    assert (tmp_path / "a.py").read_text() == "VALUE = 0\n"
    assert (tmp_path / "b.py").read_text() == "VALUE = 0\n"
    run.transition_phase("EXECUTING")
    integration = Path(run.load()["integration"]["path"])
    (integration / "b.py").write_text("VALUE = -1\n")
    subprocess.run(["git", "commit", "-am", "fix integration"], cwd=integration, check=True, capture_output=True)
    run.transition_phase("REVIEWING")
    assert _run_orchctl(tmp_path, "verify", "--", *check).returncode == 0
    assert _run_orchctl(tmp_path, "close").returncode == 0


def test_swarm_rejects_scope_drift_and_preserves_conflicting_commits(tmp_path: Path) -> None:
    _init_git(tmp_path, {"a.txt": "base\n", "b.txt": "base\n", "outside": "keep\n"})
    run = ledger.init_run(str(tmp_path), "orch-swarm", allowed_write_paths=["a.txt", "b.txt"])
    stage_plan(run)
    assert _run_orchctl(
        tmp_path, "worktree", "--action", "lock",
        "--assignments-json", json.dumps({"a": ["a.txt"], "b": ["b.txt"]}),
    ).returncode == 0
    run.transition_phase("EXECUTING")

    def git(directory, *args):
        return subprocess.run(["git", *args], cwd=directory, check=True, text=True, capture_output=True).stdout.strip()

    def worker(name):
        result = _run_orchctl(tmp_path, "worktree", "--action", "create", "--worker", name)
        assert result.returncode == 0, result.stdout
        return Path(json.loads(result.stdout)["path"])

    first = worker("a")
    (first / "outside").write_text("out of assignment\n")
    git(first, "commit", "-am", "outside")
    invalid = _run_orchctl(tmp_path, "worktree", "--action", "merge", "--worker", "a")
    assert invalid.returncode == 1 and "outside its assignment" in invalid.stdout
    assert not run.load().get("integration")

    (first / "outside").write_text("keep\n")
    (first / "a.txt").write_text("worker A\n")
    git(first, "commit", "-am", "within assignment")
    assert _run_orchctl(tmp_path, "worktree", "--action", "merge", "--worker", "a").returncode == 0

    second = worker("b")
    (second / "b.txt").write_text("worker B\n")
    git(second, "commit", "-am", "worker B")
    worker_head = git(second, "rev-parse", "HEAD")
    integration = Path(run.load()["integration"]["path"])
    (integration / "b.txt").write_text("integration edit\n")
    git(integration, "commit", "-am", "integration edit")
    integration_head = git(integration, "rev-parse", "HEAD")
    conflict = _run_orchctl(tmp_path, "worktree", "--action", "merge", "--worker", "b")
    assert conflict.returncode == 1 and "b.txt" in conflict.stdout
    assert git(second, "rev-parse", "HEAD") == worker_head
    assert git(integration, "rev-parse", "HEAD") == integration_head
    assert not git(integration, "status", "--porcelain")


@pytest.mark.parametrize("legacy_review", [False, True])
def test_swarm_freezes_integrated_worker_commits_at_review(tmp_path: Path, installed_controller, legacy_review) -> None:
    _init_git(tmp_path, {"worker.txt": "base\n", ".gitignore": "local-check.txt\n"})
    run = ledger.init_run(str(tmp_path), "orch-swarm", allowed_write_paths=["worker.txt"])
    check = [sys.executable, "-c",
             "from pathlib import Path; assert Path('worker.txt').read_text().strip() == 'second'; "
             "assert Path('local-check.txt').read_text().strip() == 'configured'"]
    stage_plan(run, check)
    spec_path = run.run_dir / "artifacts/plan.json"
    spec = json.loads(spec_path.read_text())
    spec["verification_inputs"] = ["local-check.txt"]
    spec_path.write_text(json.dumps(spec), encoding="utf-8")
    run.update_scope(plan_path=str(spec_path))
    run.set_worker_assignments({"worker": ["worker.txt"]}, [])
    run.transition_phase("EXECUTING")
    created = _run_orchctl(tmp_path, "worktree", "--action", "create", "--worker", "worker")
    directory = Path(json.loads(created.stdout)["path"])

    def commit(content):
        (directory / "worker.txt").write_text(content + "\n")
        subprocess.run(["git", "commit", "-am", content], cwd=directory, check=True, capture_output=True)
        return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=directory, text=True).strip()

    first = commit("first")
    assert _run_orchctl(tmp_path, "worktree", "--action", "merge", "--worker", "worker").returncode == 0
    config = Path(run.load()["integration"]["path"]) / "local-check.txt"
    config.write_text("configured", encoding="utf-8")
    worker_branch = json.loads(created.stdout)["branch"]
    second = commit("second")
    subprocess.run(["git", "checkout", "--detach", first], cwd=directory, check=True, capture_output=True)
    detached = _run_orchctl(tmp_path, "phase", "--to", "REVIEWING")
    assert detached.returncode != 0 and "worker" in detached.stdout
    subprocess.run(["git", "checkout", worker_branch], cwd=directory, check=True, capture_output=True)
    stale = _run_orchctl(tmp_path, "phase", "--to", "REVIEWING")
    assert stale.returncode != 0 and "worker" in stale.stdout
    assert _run_orchctl(tmp_path, "worktree", "--action", "merge", "--worker", "worker").returncode == 0
    subprocess.run(["git", "config", "status.showUntrackedFiles", "no"], cwd=directory, check=True)
    pending = directory / "pending.txt"
    pending.write_text("pending")
    dirty = _run_orchctl(tmp_path, "phase", "--to", "REVIEWING")
    assert dirty.returncode != 0 and "Uncommitted worker changes" in dirty.stdout
    pending.unlink()
    run.transition_phase("REVIEWING")
    if legacy_review:
        state = run.load()
        state["integration_review"].pop("worker_branches")
        state["worker_details"]["worker"].pop("branch")
        run.state_path.write_text(json.dumps(state), encoding="utf-8")
        rejected = _run_orchctl(tmp_path, "verify", "--", *check)
        assert rejected.returncode != 0 and "No frozen worker commits" in rejected.stdout
        run.transition_phase("EXECUTING")
        run.transition_phase("REVIEWING")
    commit("third")
    assert _run_orchctl(tmp_path, "worktree", "--action", "remove", "--worker", "worker").returncode == 0
    result = _run_orchctl(tmp_path, "verify", "--", *check)
    receipt = json.loads(result.stdout)["evidence"]
    assert receipt["integration_review"]["workers"] == {"worker": second}
    assert receipt["integration_review"]["worker_branches"] == {"worker": worker_branch}
    integration = run.load()["integration"]
    root = Path(integration["path"])
    integration_head = receipt["integration_review"]["commit"]
    subprocess.run(["git", "checkout", "--detach", integration_head], cwd=root, check=True, capture_output=True)
    subprocess.run(["git", "branch", "-f", integration["branch"], integration["base_commit"]],
                   cwd=root, check=True, capture_output=True)
    drift = _run_orchctl(tmp_path, "close")
    assert drift.returncode != 0 and "Integration branch" in drift.stdout
    subprocess.run(["git", "branch", "-f", integration["branch"], integration_head],
                   cwd=root, check=True, capture_output=True)
    subprocess.run(["git", "checkout", integration["branch"]], cwd=root, check=True, capture_output=True)
    config.write_text("changed", encoding="utf-8")
    stale_input = _run_orchctl(tmp_path, "close")
    assert stale_input.returncode != 0 and "Integration changed" in stale_input.stdout
    config.write_text("configured", encoding="utf-8")
    closed = _run_orchctl(tmp_path, "close")
    assert closed.returncode == 0
    installed_controller("evidence_id", receipt["evidence_id"])
    installed_controller("result", json.loads(closed.stdout)["phase"])


def test_installed_controller_rechecks_ignored_input(tmp_path: Path, installed_controller) -> None:
    _init_git(tmp_path, {".gitignore": "settings.txt\n"})
    run = ledger.init_run(str(tmp_path), "orch-loop", allowed_write_paths=["settings.txt"])
    settings = tmp_path / "settings.txt"
    settings.write_text("ok")
    check = [sys.executable, "-c", "from pathlib import Path; assert Path('settings.txt').read_text() == 'ok'"]
    stage_plan(run, check)
    assert _run_orchctl(tmp_path, "phase", "--to", "EXECUTING").returncode == 0
    first = _run_orchctl(tmp_path, "verify", "--", *check)
    assert first.returncode == 0
    assert _run_orchctl(tmp_path, "phase", "--to", "REVIEWING").returncode == 0
    # A legacy receipt may be read but must be replaced before closing.
    state = run.load()
    state["verification_by_command"]["0"].pop("fingerprint_version")
    run.state_path.write_text(json.dumps(state), encoding="utf-8")
    assert "stale" in _run_orchctl(tmp_path, "close").stdout
    assert _run_orchctl(tmp_path, "verify", "--", *check).returncode == 0
    settings.write_text("changed")
    assert "stale" in _run_orchctl(tmp_path, "close").stdout
    settings.write_text("ok")
    verified = _run_orchctl(tmp_path, "verify", "--", *check)
    receipt = json.loads(verified.stdout)["evidence"]
    assert verified.returncode == 0
    result = _run_orchctl(tmp_path, "close")
    assert result.returncode == 0
    installed_controller("evidence_id", receipt["evidence_id"])
    installed_controller("result", json.loads(result.stdout)["phase"])


@pytest.mark.parametrize("path", ["outside.txt", "protected.txt"])
def test_integration_direct_commit_respects_frozen_scope(tmp_path: Path, path: str) -> None:
    _init_git(tmp_path, {"worker.txt": "base\n", path: "original\n"})
    run = ledger.init_run(str(tmp_path), "orch-swarm", allowed_write_paths=["worker.txt", "prot*.txt"])
    stage_plan(run)
    spec_path = run.run_dir / "artifacts/plan.json"
    spec = json.loads(spec_path.read_text())
    spec["scope"]["forbidden_files"] = ["protected.txt"]
    spec_path.write_text(json.dumps(spec), encoding="utf-8")
    run.update_scope(plan_path=str(spec_path))
    run.set_worker_assignments({"w": ["worker.txt"]}, [])
    run.transition_phase("EXECUTING")
    created = _run_orchctl(tmp_path, "worktree", "--action", "create", "--worker", "w")
    worker = Path(json.loads(created.stdout)["path"])
    (worker / "worker.txt").write_text("worker change\n")
    subprocess.run(["git", "commit", "-am", "worker"], cwd=worker, check=True, capture_output=True)
    run.integrate_worker("w")
    root = Path(run.load()["integration"]["path"])
    (root / path).write_text("direct change\n")
    subprocess.run(["git", "commit", "-am", "direct"], cwd=root, check=True, capture_output=True)
    with pytest.raises(ledger.InvalidTransitionError, match=path):
        run.transition_phase("REVIEWING")
    assert run.load()["phase"] == "EXECUTING"

    # Simulate a review frozen by an older controller.
    state = run.load()
    state["phase"] = "REVIEWING"
    state["integration_review"] = {
        "branch": state["integration"]["branch"],
        "commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip(),
        "worker_branches": {"w": json.loads(created.stdout)["branch"]},
        "fingerprint": run._workspace_fingerprint(state),
    }
    with pytest.raises(ledger.InvalidTransitionError, match=path):
        run.require_completion(state)
