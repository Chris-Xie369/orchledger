"""Deterministic run ledger, mode mutex lock, escalation counters, and hard circuit breakers."""

from __future__ import annotations

import contextlib
import datetime
import hashlib
import json
import os
import subprocess
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

from core import evidence, plan, teamwork, worktree

try:
    import fcntl
except ImportError:  # pragma: no cover - non-POSIX fallback
    fcntl = None  # type: ignore

try:
    import msvcrt
except ImportError:  # pragma: no cover - POSIX fallback
    msvcrt = None  # type: ignore

SCHEMA_VERSION = "1.0.0"

VALID_MODES = (
    "orch-loop",
    "orch-boost",
    "orch-swarm",
    "orch-teamwork",
)

VALID_PHASES = (
    "PLANNING",
    "EXECUTING",
    "REPLAN_REQUIRED",
    "REVIEWING",
    "AWAITING_USER",
    "COMPLETED",
    "HALTED",
)

TERMINAL_PHASES = ("COMPLETED", "HALTED")
READ_ONLY_PHASES = ("PLANNING", "REPLAN_REQUIRED", "REVIEWING", "AWAITING_USER")

VALID_TRIGGERS = (
    "consecutive_failures",
    "scope_drift",
    "decision_ambiguity",
    "integrity_violation",
    "budget_or_stall",
)

VALID_INTEGRITY_MODES = (
    "development",
    "demo",
    "benchmark",
)

DEFAULT_LIMITS: Dict[str, int] = {
    "max_consecutive_failures": 2,
    "max_escalations": 3,
    "max_challenge_rounds": 3,
    "max_verifier_rejections": 2,
    "max_steps_per_execution": 15,
}

ALLOWED_TRANSITIONS: Dict[str, Tuple[str, ...]] = {}
# Populated below using tuple literals for Python 3.8+ clarity
ALLOWED_TRANSITIONS = {
    "PLANNING": ("EXECUTING", "HALTED"),
    "EXECUTING": ("REPLAN_REQUIRED", "REVIEWING", "AWAITING_USER", "HALTED"),
    "REPLAN_REQUIRED": ("PLANNING", "HALTED"),
    "REVIEWING": ("COMPLETED", "PLANNING", "REPLAN_REQUIRED", "AWAITING_USER", "HALTED"),
    "AWAITING_USER": ("EXECUTING", "REVIEWING", "REPLAN_REQUIRED", "HALTED"),
    "COMPLETED": (),
    "HALTED": (),
}

REQUIRED_STATE_KEYS = (
    "schema_version",
    "run_id",
    "workspace_root",
    "created_at",
    "updated_at",
    "active_mode",
    "phase",
    "integrity_mode",
    "counters",
    "limits",
    "circuit_breaker",
    "escalation_history",
)


class LedgerError(Exception):
    """Base error for run ledger operations."""


class ModeConflictError(LedgerError):
    """Raised when initializing a run while another active run holds the mutex lock."""


class CircuitBreakerTrippedError(LedgerError):
    """Raised when an operation is blocked because a hard circuit breaker tripped."""


class InvalidTransitionError(LedgerError):
    """Raised on an illegal state machine transition."""


class RunNotFoundError(LedgerError):
    """Raised when no active run or requested run ID exists."""


class CorruptedLedgerError(LedgerError):
    """Raised when active_run.json or state.json is malformed or incomplete."""


def utc_now_iso() -> str:
    """Return an ISO-8601 UTC timestamp with Z suffix."""
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _atomic_write_json(path: Path, payload: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    serialized = json.dumps(payload, indent=2, sort_keys=False) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=".tmp_", suffix=".json", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(serialized)
            handle.flush()
            os.fsync(handle.fileno())
        for attempt in range(5):
            try:
                os.replace(tmp_name, str(path))
                break
            except PermissionError:
                if attempt == 4:
                    raise
                time.sleep(0.02)
    except Exception:
        if os.path.exists(tmp_name):
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
        raise


def _append_jsonl(path: Path, record: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(record, ensure_ascii=False) + "\n"
    with path.open("a", encoding="utf-8") as handle:
        handle.write(line)
        handle.flush()


@contextlib.contextmanager
def _orch_lock(orch_dir: Path) -> Iterator[None]:
    orch_dir.mkdir(parents=True, exist_ok=True)
    lock_path = orch_dir / ".ledger.lock"
    handle = lock_path.open("a+b")
    locked_win = False
    try:
        if msvcrt is not None:
            handle.seek(0, os.SEEK_END)
            if handle.tell() == 0:
                handle.write(b"0")
                handle.flush()
            deadline = time.monotonic() + 15.0
            while True:
                handle.seek(0)
                try:
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)  # type: ignore[attr-defined]
                    locked_win = True
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise
                    time.sleep(0.01)
        elif fcntl is not None:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        yield
    finally:
        if locked_win and msvcrt is not None:
            try:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)  # type: ignore[attr-defined]
            except OSError:
                pass
        elif fcntl is not None:
            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
        handle.close()


def _resolve_git_common_root(path: Path) -> Optional[Path]:
    """Resolve the main repository root from a linked git worktree via --git-common-dir."""
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "--git-common-dir"],
            cwd=str(path),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=5,
        )
    except Exception:
        return None
    if proc.returncode != 0:
        return None
    raw_common = proc.stdout.strip()
    if not raw_common:
        return None
    common_path = Path(raw_common)
    if not common_path.is_absolute():
        common_path = (path / common_path).resolve()
    else:
        common_path = common_path.resolve()
    if common_path.name == ".git":
        return common_path.parent
    return None


def find_workspace_orch_root(cwd: Optional[str] = None) -> Optional[Path]:
    """Walk up from cwd to find the workspace root containing .orch/active_run.json."""
    current = Path(cwd or os.getcwd()).resolve()
    if current.is_file():
        current = current.parent
    while True:
        if (current / ".orch" / "active_run.json").exists():
            return current
        git_marker = current / ".git"
        if git_marker.is_file():
            main_root = _resolve_git_common_root(current)
            if main_root is not None and (main_root / ".orch" / "active_run.json").exists():
                return main_root
            return None
        if git_marker.exists() or current.parent == current:
            return None
        current = current.parent


def _validate_state_shape(state: Any) -> Dict[str, Any]:
    if not isinstance(state, dict):
        raise CorruptedLedgerError("Ledger state must be a JSON object.")
    for key in REQUIRED_STATE_KEYS:
        if key not in state:
            raise CorruptedLedgerError("Ledger state missing required key: {0}".format(key))
    if state.get("active_mode") not in VALID_MODES:
        raise CorruptedLedgerError("Invalid active_mode in ledger state.")
    if state.get("phase") not in VALID_PHASES:
        raise CorruptedLedgerError("Invalid phase in ledger state.")
    if state.get("integrity_mode") not in VALID_INTEGRITY_MODES:
        raise CorruptedLedgerError("Invalid integrity_mode in ledger state.")
    if not isinstance(state.get("counters"), dict) or not isinstance(state.get("limits"), dict):
        raise CorruptedLedgerError("Ledger counters and limits must be JSON objects.")
    if not isinstance(state.get("circuit_breaker"), dict):
        raise CorruptedLedgerError("Ledger circuit_breaker must be a JSON object.")
    return state


def _read_json_strict(path: Path, label: str) -> Dict[str, Any]:
    try:
        raw = path.read_text(encoding="utf-8")
        data = json.loads(raw)
    except Exception as exc:
        raise CorruptedLedgerError("Failed to parse {0} at {1}: {2}".format(label, path, exc))
    if not isinstance(data, dict):
        raise CorruptedLedgerError("{0} at {1} is not a JSON object.".format(label, path))
    return data


class RunLedger:
    """Manages state transitions, counters, and circuit breakers for a single run."""

    def __init__(self, workspace_root: Path, run_id: str) -> None:
        self.workspace_root = workspace_root.resolve()
        self.orch_dir = self.workspace_root / ".orch"
        self.run_id = run_id
        self.run_dir = self.orch_dir / "runs" / run_id
        self.state_path = self.run_dir / "state.json"
        self.events_path = self.run_dir / "events.jsonl"
        self.active_path = self.orch_dir / "active_run.json"

    def load(self) -> Dict[str, Any]:
        if not self.state_path.exists():
            raise RunNotFoundError("Run state not found: {0}".format(self.state_path))
        state = _read_json_strict(self.state_path, "state.json")
        return _validate_state_shape(state)

    def _save(self, state: Dict[str, Any]) -> Dict[str, Any]:
        state["updated_at"] = utc_now_iso()
        _atomic_write_json(self.state_path, state)
        if self.active_path.exists():
            try:
                active = _read_json_strict(self.active_path, "active_run.json")
            except CorruptedLedgerError:
                active = {}
            if active.get("run_id") == self.run_id:
                active["phase"] = state["phase"]
                active["updated_at"] = state["updated_at"]
                _atomic_write_json(self.active_path, active)
        return state

    def _log_event(self, event_type: str, payload: Optional[Dict[str, Any]] = None) -> None:
        entry: Dict[str, Any] = {
            "timestamp": utc_now_iso(),
            "run_id": self.run_id,
            "event": event_type,
        }
        if payload:
            entry["data"] = payload
        _append_jsonl(self.events_path, entry)

    def assert_mode(self, expected_mode: str) -> Dict[str, Any]:
        state = self.load()
        actual = state["active_mode"]
        if actual != expected_mode:
            raise ModeConflictError(
                "Active run '{0}' holds mode '{1}', cannot run '{2}'.".format(
                    self.run_id, actual, expected_mode
                )
            )
        return state

    def _read_plan(self, state: Dict[str, Any]) -> plan.ValidatedPlan:
        path = state.get("plan_path")
        if not path:
            raise InvalidTransitionError("Record a valid plan with orchctl scope --plan-path first.")
        try:
            return plan.load(self.workspace_root, path, self.run_id)
        except (OSError, ValueError) as exc:
            raise InvalidTransitionError("Invalid plan: {}".format(exc)) from exc

    def _apply_plan_scope(self, state: Dict[str, Any], spec: plan.ValidatedPlan) -> None:
        scope = spec["scope"]
        state["allowed_write_paths"] = scope["allowed_files"]
        state["locked_tests"] = list(dict.fromkeys(state["locked_tests"] + scope["locked_tests"]))
        state["negative_constraints"] = list(dict.fromkeys(
            state["negative_constraints"] + spec["negative_constraints"]
        ))

    def _capture_baselines(self, paths: List[str]) -> None:
        if paths:
            try:
                evidence.capture_baselines(
                    self.workspace_root, self.run_dir, paths, preserve=True,
                    previously_locked=self.load()["locked_tests"] if self.state_path.exists() else [],
                )
            except (OSError, ValueError) as exc:
                raise LedgerError("Could not snapshot locked tests: {}".format(exc)) from exc

    def update_scope(
        self,
        plan_path: Optional[str] = None,
        allowed_write_paths: Optional[List[str]] = None,
        locked_tests: Optional[List[str]] = None,
        negative_constraints: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        with _orch_lock(self.orch_dir):
            state = self.load()
            if state["phase"] != "PLANNING":
                raise InvalidTransitionError("Scope can change only in PLANNING. Replan first.")
            try:
                if locked_tests is not None:
                    locked = plan.normalize_paths(self.workspace_root, locked_tests)
                    state["locked_tests"] = list(dict.fromkeys(state["locked_tests"] + locked))
                if allowed_write_paths is not None:
                    state["allowed_write_paths"] = plan.normalize_paths(
                        self.workspace_root, allowed_write_paths, patterns=True
                    )
            except ValueError as exc:
                raise LedgerError(str(exc)) from exc
            if negative_constraints is not None:
                state["negative_constraints"] = list(negative_constraints)
            if plan_path is not None:
                state["plan_path"] = plan_path
            if state.get("plan_path"):
                spec = self._read_plan(state)
                if allowed_write_paths is not None and set(state["allowed_write_paths"]) != set(spec["scope"]["allowed_files"]):
                    raise LedgerError("--allow-write must match the plan's allowed_files.")
                self._apply_plan_scope(state, spec)
                state["planned_sha256"] = spec["sha256"]
            self._capture_baselines(state["locked_tests"])
            self._log_event(
                "scope_updated",
                {
                    "plan_path": state["plan_path"],
                    "allowed_write_paths": state["allowed_write_paths"],
                    "locked_tests": state["locked_tests"],
                },
            )
            return self._save(state)

    def transition_phase(self, target_phase: str, reason: str = "") -> Dict[str, Any]:
        if target_phase not in VALID_PHASES:
            raise InvalidTransitionError("Unknown phase: {0}".format(target_phase))
        with _orch_lock(self.orch_dir):
            state = self.load()
            current = state["phase"]
            if state["circuit_breaker"].get("tripped") or current == "HALTED":
                raise CircuitBreakerTrippedError(
                    "Run '{0}' is HALTED: {1}".format(
                        self.run_id, state["circuit_breaker"].get("reason") or "circuit breaker tripped"
                    )
                )
            allowed = ALLOWED_TRANSITIONS.get(current, ())
            swarm = state["active_mode"] == "orch-swarm"
            reopening_integration = swarm and current == "REVIEWING" and target_phase == "EXECUTING"
            if target_phase not in allowed and not reopening_integration:
                raise InvalidTransitionError(
                    "Illegal transition from '{0}' to '{1}' (allowed: {2}).".format(
                        current, target_phase, ", ".join(allowed) or "none"
                    )
                )
            if target_phase == "COMPLETED":
                self.require_completion(state)
            if current == "AWAITING_USER":
                if target_phase in ("EXECUTING", "REVIEWING") and state.get("resume_phase") != target_phase:
                    raise InvalidTransitionError("Resume the phase saved before waiting for the user.")
                state.pop("resume_phase", None)
            elif target_phase == "AWAITING_USER":
                state["resume_phase"] = current
            if target_phase == "EXECUTING" and current == "PLANNING":
                spec = self._read_plan(state)
                if state.get("planned_sha256") and state["planned_sha256"] != spec["sha256"]:
                    raise InvalidTransitionError("Plan changed after scope registration. Record it again in PLANNING.")
                self._apply_plan_scope(state, spec)
                if state["active_mode"] == "orch-teamwork":
                    locked = teamwork.load_scope_lock(self.run_dir)
                    milestone = teamwork.milestone_state(self.run_dir)["current_milestone"]
                    if not milestone:
                        raise InvalidTransitionError("Teamwork has no current milestone to execute.")
                    outside = [path for path in spec["scope"]["allowed_files"]
                               if not plan.matches_path(path, locked["in_scope"])
                               or plan.matches_path(path, locked["out_of_scope"])]
                    if outside:
                        raise InvalidTransitionError("Plan exceeds milestone scope: " + ", ".join(outside))
                    spec["scope"]["forbidden_files"] += locked["out_of_scope"]
                    state["milestone_id"] = milestone
                    state["executor_sessions"] = []
                missing = [path for path in state["locked_tests"] if not (self.workspace_root / path).is_file()]
                if missing:
                    raise InvalidTransitionError("Missing locked tests: " + ", ".join(missing))
                self._capture_baselines(state["locked_tests"])
                state["execution"] = dict(spec, id=uuid.uuid4().hex)
                if spec["test_collection"]:
                    state["execution"]["test_inventory"] = self._collect_tests(state, spec["test_collection"])
                state["verification_by_command"] = {}
                state["latest_verification"] = None
                state["counters"]["execution_steps"] = 0
                state["counters"]["consecutive_failures"] = 0
            if reopening_integration or (swarm and target_phase == "EXECUTING" and current == "PLANNING"):
                state.pop("integration_review", None)
                state["verification_by_command"] = {}
                state["latest_verification"] = None
                if reopening_integration:
                    self._frozen_execution(state)["id"] = uuid.uuid4().hex
            if swarm and current == "EXECUTING" and target_phase == "REVIEWING":
                state["integration_review"] = self._freeze_integration_review(state)
                state["verification_by_command"] = {}
                state["latest_verification"] = None
            state["phase"] = target_phase
            self._log_event(
                "phase_transition",
                {"from_phase": current, "to_phase": target_phase, "reason": reason},
            )
            return self._save(state)

    def _trip_circuit_breaker(
        self, state: Dict[str, Any], trigger: str, reason: str
    ) -> Dict[str, Any]:
        now = utc_now_iso()
        state["phase"] = "HALTED"
        state["circuit_breaker"] = {
            "tripped": True,
            "reason": reason,
            "trigger": trigger,
            "tripped_at": now,
        }
        self._log_event(
            "circuit_breaker_tripped",
            {"trigger": trigger, "reason": reason, "counters": dict(state["counters"])},
        )
        return self._save(state)

    def trigger_replan(
        self,
        trigger: str,
        reason: str,
        details: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        if trigger not in VALID_TRIGGERS:
            raise LedgerError(
                "Unknown replan trigger '{0}'. Must be one of: {1}".format(
                    trigger, ", ".join(VALID_TRIGGERS)
                )
            )
        with _orch_lock(self.orch_dir):
            state = self.load()
            if state["circuit_breaker"].get("tripped") or state["phase"] == "HALTED":
                raise CircuitBreakerTrippedError(
                    "Run '{0}' is already HALTED.".format(self.run_id)
                )
            from_phase = state["phase"]
            state["counters"]["escalations"] += 1
            esc_num = state["counters"]["escalations"]
            entry: Dict[str, Any] = {
                "escalation_number": esc_num,
                "trigger": trigger,
                "reason": reason,
                "from_phase": from_phase,
                "timestamp": utc_now_iso(),
            }
            if details:
                entry["details"] = details
            state["escalation_history"].append(entry)
            self._log_event("replan_triggered", entry)

            max_esc = int(state["limits"]["max_escalations"])
            if esc_num >= max_esc:
                return self._trip_circuit_breaker(
                    state,
                    trigger,
                    "Hard circuit breaker tripped: escalations reached {0}/{1} on trigger '{2}' ({3}).".format(
                        esc_num, max_esc, trigger, reason
                    ),
                )

            if state["phase"] != "COMPLETED":
                state["phase"] = "REPLAN_REQUIRED"
            return self._save(state)

    def record_step(self, tool_name: str = "", summary: str = "") -> Dict[str, Any]:
        with _orch_lock(self.orch_dir):
            state = self.load()
            if state["circuit_breaker"].get("tripped") or state["phase"] == "HALTED":
                return state
            state["counters"]["execution_steps"] += 1
            steps = state["counters"]["execution_steps"]
            max_steps = int(state["limits"]["max_steps_per_execution"])
            self._log_event(
                "execution_step",
                {"step": steps, "tool": tool_name, "summary": summary},
            )
            state = self._save(state)
        if steps >= max_steps and state["phase"] == "EXECUTING":
            return self.trigger_replan(
                "budget_or_stall",
                "Execution step budget reached ({0}/{1}) without completion.".format(
                    steps, max_steps
                ),
                details={"tool": tool_name, "steps": steps},
            )
        return state

    def record_tool_result(
        self, success: bool, command: str = "", error: str = ""
    ) -> Dict[str, Any]:
        with _orch_lock(self.orch_dir):
            state = self.load()
            if state["circuit_breaker"].get("tripped") or state["phase"] == "HALTED":
                return state
            if success:
                state["counters"]["consecutive_failures"] = 0
                self._log_event("tool_succeeded", {"command": command})
                return self._save(state)

            state["counters"]["consecutive_failures"] += 1
            failures = state["counters"]["consecutive_failures"]
            max_failures = int(state["limits"]["max_consecutive_failures"])
            self._log_event(
                "tool_failed",
                {
                    "consecutive_failures": failures,
                    "command": command,
                    "error": error[:500],
                },
            )
            if failures >= max_failures:
                state["counters"]["consecutive_failures"] = 0
            state = self._save(state)

        if not success and failures >= max_failures:
            return self.trigger_replan(
                "consecutive_failures",
                "Consecutive failures reached {0}/{1} (last error: {2}).".format(
                    failures, max_failures, error[:200] or "unknown error"
                ),
                details={"command": command, "failures": failures},
            )
        return state

    def record_challenge_round(self, reason: str = "") -> Dict[str, Any]:
        with _orch_lock(self.orch_dir):
            state = self.load()
            if state["circuit_breaker"].get("tripped") or state["phase"] == "HALTED":
                raise CircuitBreakerTrippedError("Run '{0}' is already HALTED.".format(self.run_id))
            state["counters"]["challenge_rounds"] += 1
            rounds = state["counters"]["challenge_rounds"]
            max_rounds = int(state["limits"]["max_challenge_rounds"])
            self._log_event("challenge_round", {"round": rounds, "reason": reason})
            if rounds >= max_rounds:
                return self._trip_circuit_breaker(
                    state,
                    "max_challenge_rounds",
                    "Hard circuit breaker tripped: challenge_rounds reached {0}/{1} ({2}).".format(
                        rounds, max_rounds, reason
                    ),
                )
            return self._save(state)

    def record_verifier_rejection(self, reason: str = "") -> Dict[str, Any]:
        with _orch_lock(self.orch_dir):
            state = self.load()
            if state["circuit_breaker"].get("tripped") or state["phase"] == "HALTED":
                raise CircuitBreakerTrippedError("Run '{0}' is already HALTED.".format(self.run_id))
            state["counters"]["verifier_rejections"] += 1
            rejections = state["counters"]["verifier_rejections"]
            max_rej = int(state["limits"]["max_verifier_rejections"])
            self._log_event("verifier_rejection", {"rejection": rejections, "reason": reason})
            if rejections >= max_rej:
                return self._trip_circuit_breaker(
                    state,
                    "max_verifier_rejections",
                    "Hard circuit breaker tripped: verifier_rejections reached {0}/{1} ({2}).".format(
                        rejections, max_rej, reason
                    ),
                )
            return self._save(state)

    def _frozen_execution(self, state: Dict[str, Any]) -> Dict[str, Any]:
        execution = state.get("execution")
        if not execution:
            raise InvalidTransitionError(
                "This run has no frozen plan. Replan, register a plan, and run verification again."
            )
        frozen_sha = execution["sha256"]
        try:
            unchanged = self._read_plan(state)["sha256"] == frozen_sha
        except InvalidTransitionError:
            unchanged = False
        if not unchanged:
            raise InvalidTransitionError("Frozen plan changed or is unavailable. Replan and verify again.")
        return execution

    def verification_workspace(self, state: Dict[str, Any]) -> Path:
        integration = state.get("integration")
        return Path(integration["path"]) if integration else self.workspace_root

    def _workspace_fingerprint(self, state: Dict[str, Any]) -> str:
        try:
            root = self.verification_workspace(state)
            if not root.is_dir():
                raise LedgerError("Verification worktree is missing: " + str(root))
            execution = state.get("execution") or {}
            return evidence.workspace_fingerprint(
                root, state["locked_tests"], execution.get("scope", {}).get("allowed_files", []),
                execution.get("verification_inputs", []),
            )
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            raise LedgerError("Could not fingerprint the worktree: {}".format(exc)) from exc

    def _collect_tests(self, state: Dict[str, Any], argv: List[str]) -> Dict[str, List[str]]:
        before = self._workspace_fingerprint(state)
        try:
            inventory = evidence.collect_tests(self.verification_workspace(state), argv)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            raise LedgerError("Could not collect test inventory: {}".format(exc)) from exc
        if before != self._workspace_fingerprint(state):
            raise LedgerError("Workspace changed during test collection.")
        return inventory

    def audit_locked_tests(self, state: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        state = self.load() if state is None else state
        return evidence.check_locked_tests(
            self.verification_workspace(state), self.run_dir, state["locked_tests"], state["integrity_mode"]
        )

    def require_completion(self, state: Dict[str, Any], milestones: bool = True) -> None:
        """Check the same delivery contract for Stop, phase COMPLETED and close."""
        execution = self._frozen_execution(state)
        if state["active_mode"] == "orch-swarm":
            self._check_integration_review(state)
        audit = self.audit_locked_tests(state)
        if not audit["ok"]:
            raise InvalidTransitionError("Locked test integrity check failed: " + audit["violations"][0]["file"])
        fingerprint = self._workspace_fingerprint(state)
        records = state.get("verification_by_command", {})
        issues = []
        for index, command in enumerate(execution["commands"]):
            if command["required"]:
                result = records.get(str(index), {})
                if not result:
                    issues.append("missing: " + command["command"])
                elif (result.get("fingerprint_version") != evidence.FINGERPRINT_VERSION
                      or result.get("fingerprint") != fingerprint
                      or result.get("execution_id") != execution["id"]
                      or result.get("plan_sha256") != execution["sha256"]
                      or result.get("integration_review") != state.get("integration_review")
                      or result.get("argv") != command["argv"]
                      or result.get("expected_exit_code") != command["expected_exit_code"]):
                    issues.append("stale: " + command["command"])
                elif not result.get("passed"):
                    issues.append("failed: " + command["command"])
        if issues:
            raise InvalidTransitionError("Run orchctl verify for required commands (" + "; ".join(issues) + ").")

        if milestones and state["active_mode"] == "orch-teamwork":
            scope = teamwork.load_scope_lock(self.run_dir)
            completed = teamwork.milestone_state(self.run_dir)["completed_milestones"]
            pending = [item for item in scope["milestones"] if item not in completed]
            if pending:
                raise InvalidTransitionError("Complete milestone reviews before closing: " + ", ".join(pending))
            final = scope["milestones"][-1]
            handoff = _read_json_strict(self.run_dir / "handoffs" / (final + ".json"), "final milestone handoff")
            review = handoff.get("review", {})
            binding = self._review_binding(execution, scope, fingerprint)
            verdicts = review.get("verdicts", {})
            evidence_ids = {item.get("evidence_id") for item in handoff["evidence_refs"]} - {None}
            stale = [
                gate for gate in teamwork.FOUR_GATES
                if review.get("binding") != binding
                or verdicts.get(gate, {}).get("passed") is not True
                or not verdicts[gate].get("reviewer")
                or verdicts[gate].get("evidence_ref") not in evidence_ids
                or any(verdicts[gate].get(key) != value for key, value in binding.items())
            ]
            if stale:
                raise InvalidTransitionError(
                    "Stale or historical final gates: {}. Run teamwork --action reopen-review --milestone {}.".format(
                        ", ".join(stale), final
                    )
                )

    def verify(self, argv: List[str], timeout: int, adhoc: bool = False) -> Tuple[int, Dict[str, Any]]:
        state = self.load()
        if state["phase"] not in ("EXECUTING", "REVIEWING"):
            raise InvalidTransitionError("Verification requires EXECUTING or REVIEWING.")
        execution = self._frozen_execution(state)
        if state["active_mode"] == "orch-swarm" and state["phase"] == "REVIEWING":
            self._check_integration_review(state)
        index = next((i for i, item in enumerate(execution["commands"]) if item["argv"] == argv), None)
        if index is None and not adhoc:
            raise LedgerError("Command is not in the frozen plan. Use verify --adhoc -- for diagnostics.")
        audit = self.audit_locked_tests(state)
        if not audit["ok"]:
            return 3, {"ok": False, "audit": audit, "phase": state["phase"]}
        test_inventory = None
        if not adhoc and execution.get("test_collection"):
            test_inventory = self._collect_tests(state, execution["test_collection"])
            baseline = execution["test_inventory"]
            lost = sorted(set(baseline["tests"]) - set(test_inventory["tests"]))
            skipped = sorted(set(test_inventory["skipped"]) - set(baseline["skipped"]))
            if lost or skipped:
                raise InvalidTransitionError("Test inventory changed. Missing: {}. Newly skipped: {}.".format(lost, skipped))
        binding = {
            "execution_id": execution["id"],
            "plan_sha256": execution["sha256"],
            "plan_id": execution["plan_id"],
            "workspace": str(self.verification_workspace(state)),
            "locked_tests": state["locked_tests"],
            "allowed_files": execution["scope"]["allowed_files"],
            "verification_inputs": execution.get("verification_inputs", []),
            "fingerprint_version": evidence.FINGERPRINT_VERSION,
            "fingerprint": self._workspace_fingerprint(state),
            "adhoc": adhoc,
        }
        if "integration_review" in state:
            binding["integration_review"] = state["integration_review"]
        if test_inventory is not None:
            binding["test_inventory"] = test_inventory
        expectation = 0 if adhoc or index is None else execution["commands"][index]["expected_exit_code"]
        try:
            result = evidence.run_and_record(
                self.verification_workspace(state), self.run_dir, argv, timeout=timeout,
                expected_exit_code=expectation, binding=binding,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise LedgerError("Could not record verification: {}".format(exc)) from exc
        with _orch_lock(self.orch_dir):
            current = self.load()
            if (current["phase"] not in ("EXECUTING", "REVIEWING")
                    or current.get("integration_review") != state.get("integration_review")
                    or self._frozen_execution(current)["id"] != execution["id"]):
                raise InvalidTransitionError("Run changed during verification. Run the command again.")
            if not adhoc:
                record = {key: value for key, value in result.items() if key not in (
                    "stdout_summary", "stderr_summary", "locked_tests"
                )}
                current["latest_verification"] = record
                current.setdefault("verification_by_command", {})[str(index)] = record
                self._log_event("verification_recorded", record)
                self._save(current)
        return (0 if result["passed"] else 1), {
            "ok": result["passed"], "evidence": result, "audit": audit, "phase": current["phase"],
        }

    def lock_milestones(self, scope: Dict[str, Any], amend: bool, confirmation: str) -> Dict[str, Any]:
        with _orch_lock(self.orch_dir):
            state = self.load()
            if state["active_mode"] != "orch-teamwork" or state["phase"] != "PLANNING":
                raise InvalidTransitionError("Lock milestones in the PLANNING phase of teamwork.")
            if amend and confirmation != self.run_id:
                raise InvalidTransitionError("Amending the scope requires explicit confirmation of the run ID.")
            return teamwork.lock_scope(self.run_dir, scope, allow_amend=amend)

    def record_executor(self, session: str) -> None:
        with _orch_lock(self.orch_dir):
            state = self.load()
            if state["phase"] == "EXECUTING" and state["active_mode"] == "orch-teamwork":
                sessions = state.setdefault("executor_sessions", [])
                if session not in sessions:
                    sessions.append(session)
                    self._save(state)

    def _review_binding(self, execution: Dict[str, Any], scope: Dict[str, Any], fingerprint: str) -> Dict[str, Any]:
        return {
            "scope_sha256": scope["scope_sha256"],
            "execution_id": execution["id"],
            "plan_sha256": execution["sha256"],
            "fingerprint": fingerprint,
        }

    def reopen_milestone_review(self, milestone: str) -> Dict[str, Any]:
        with _orch_lock(self.orch_dir):
            state = self.load()
            if state["active_mode"] != "orch-teamwork" or state["phase"] != "REVIEWING" or state.get("milestone_id") != milestone:
                raise InvalidTransitionError("Reopen the final milestone from REVIEWING.")
            progress = teamwork.reopen_final_review(self.run_dir, milestone)
            self._log_event("milestone_review_reopened", {"milestone": milestone})
            return progress

    def _review_context(self, state: Dict[str, Any], milestone: str) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
        if state["active_mode"] != "orch-teamwork" or state["phase"] != "REVIEWING":
            raise InvalidTransitionError("Milestone gate reviews require a REVIEWING teamwork run.")
        scope = teamwork.load_scope_lock(self.run_dir)
        if milestone != state.get("milestone_id") or milestone != teamwork.milestone_state(self.run_dir)["current_milestone"]:
            raise InvalidTransitionError("Review the current milestone: " + str(state.get("milestone_id")))
        self.require_completion(state, milestones=False)
        execution = self._frozen_execution(state)
        fingerprint = self._workspace_fingerprint(state)
        records = [
            item for item in state.get("verification_by_command", {}).values()
            if item.get("passed") and item.get("fingerprint") == fingerprint
            and item.get("execution_id") == execution["id"] and item.get("evidence_id")
        ]
        return self._review_binding(execution, scope, fingerprint), records

    def record_milestone_gate(
        self, milestone: str, gate: str, passed: bool, reviewer: str, evidence_ref: str, notes: str
    ) -> Dict[str, Any]:
        with _orch_lock(self.orch_dir):
            state = self.load()
            binding, records = self._review_context(state, milestone)
            if reviewer in state.get("executor_sessions", []):
                raise InvalidTransitionError("Choose a reviewer independent from this milestone's executor.")
            if evidence_ref not in {record["evidence_id"] for record in records}:
                raise InvalidTransitionError("Use the evidence_id of a passing check for the current milestone.")
            return teamwork.record_gate_verdict(
                self.run_dir, milestone, gate, passed, reviewer, evidence_ref, notes, binding=binding,
            )

    def check_milestone(self, milestone: str) -> Dict[str, Any]:
        with _orch_lock(self.orch_dir):
            binding, records = self._review_context(self.load(), milestone)
            return teamwork.check_milestone_gates(
                self.run_dir, milestone, binding, [record["evidence_id"] for record in records]
            )

    def rotate_milestone(
        self, milestone: str, summary: str, completed_steps: List[str], remaining_steps: List[str],
        modified_files: List[str], next_milestone: Optional[str],
    ) -> Dict[str, Any]:
        with _orch_lock(self.orch_dir):
            state = self.load()
            progress = teamwork.milestone_state(self.run_dir)
            if milestone in progress["completed_milestones"]:
                path = self.run_dir / "handoffs" / (milestone + ".json")
                report = {"handoff": _read_json_strict(path, "milestone handoff"), "handoff_path": str(path),
                          "current_milestone": progress["current_milestone"],
                          "completed_milestones": progress["completed_milestones"]}
            else:
                binding, records = self._review_context(state, milestone)
                gates = teamwork.check_milestone_gates(
                    self.run_dir, milestone, binding, [record["evidence_id"] for record in records]
                )
                if not gates["all_passed"]:
                    raise teamwork.GateAuditError("Missing or stale gates: " + ", ".join(
                        gates["missing_gates"] + gates["failed_gates"]
                    ))
                report = teamwork.rotate_milestone(
                    self.run_dir, self.run_id, milestone, summary, completed_steps, remaining_steps,
                    modified_files, evidence_refs=[
                        {key: record[key] for key in ("command", "exit_code", "stdout_sha256", "evidence_id")}
                        for record in records
                    ], negative_constraints=state["negative_constraints"], next_milestone=next_milestone,
                    review={"binding": binding, "verdicts": gates["verdicts"]},
                )
            if state["phase"] == "REVIEWING" and state.get("milestone_id") == milestone and report["current_milestone"]:
                state["phase"] = "PLANNING"
                state["plan_path"] = None
                state.pop("planned_sha256", None)
                state.pop("execution", None)
                state["latest_verification"] = None
                state["verification_by_command"] = {}
                state["counters"] = dict.fromkeys(state["counters"], 0)
                self._log_event("milestone_rotated", {"completed": milestone, "next": report["current_milestone"]})
                self._save(state)
            return report

    def set_session(self, session: str, delegate: bool = False) -> Dict[str, Any]:
        with _orch_lock(self.orch_dir):
            state = self.load()
            if delegate:
                if not state.get("owner_session"):
                    raise LedgerError("The active run has no owner session to delegate from.")
                delegates = state.setdefault("delegate_sessions", [])
                if session != state["owner_session"] and session not in delegates:
                    delegates.append(session)
                    self._log_event("session_delegated", {"session": session})
            elif not state.get("owner_session") and state["phase"] == "PLANNING":
                state["owner_session"] = session
                self._log_event("session_claimed", {"session": session})
            return self._save(state)

    def should_inject(self, session: str, summary: str) -> bool:
        digest = hashlib.sha256(summary.encode("utf-8")).hexdigest()
        path = self.run_dir / "injections.json"
        with _orch_lock(self.orch_dir):
            previous = _read_json_strict(path, "injections") if path.exists() else {}
            if previous.get(session) == digest:
                return False
            previous[session] = digest
            _atomic_write_json(path, previous)
            return True

    def _snapshot_path(self, call_key: str) -> Path:
        return self.run_dir / "snapshots" / (hashlib.sha256(call_key.encode("utf-8")).hexdigest() + ".json")

    def begin_tool_snapshot(self, key: str, root: Path, state: Dict[str, Any]) -> None:
        path = self._snapshot_path(key)
        with _orch_lock(self.orch_dir):
            started = time.time()
            concurrent = False
            for pending in path.parent.glob("*.json"):
                if pending == path:
                    continue
                old = _read_json_strict(pending, "tool snapshot")
                if started - old["started"] > 300:
                    pending.unlink()
                elif old["root"] == str(root):
                    concurrent = True
                    if not old["concurrent"]:
                        old["concurrent"] = True
                        _atomic_write_json(pending, old)
            version, files = evidence.workspace_snapshot(root, state["locked_tests"])
            _atomic_write_json(path, {
                "root": str(root), "started": started, "concurrent": concurrent,
                "version": version, "files": files, "phase": state["phase"],
            })

    def finish_tool_snapshot(self, key: str, state: Dict[str, Any]) -> Optional[List[str]]:
        path = self._snapshot_path(key)
        with _orch_lock(self.orch_dir):
            if not path.is_file():
                return None
            before = _read_json_strict(path, "tool snapshot")
            path.unlink()
            if time.time() - before["started"] > 300:
                return None
            version, after = evidence.workspace_snapshot(Path(before["root"]), state["locked_tests"])
            files = before["files"]
            changed = sorted(name for name in files.keys() | after.keys() if files.get(name) != after.get(name))
            if before["concurrent"] or before["phase"] != state["phase"]:
                if changed or version != before["version"]:
                    self._log_event("tool_changes_need_review", {"worktree": before["root"], "files": changed})
                return None
            if changed or version != before["version"]:
                self._log_event("tool_changes_detected", {
                    "worktree": before["root"], "files": changed, "git_version_changed": version != before["version"],
                })
            return changed

    def register_worktree(
        self, worker_id: str, worktree_path: str, base_commit: Optional[str] = None
    ) -> Dict[str, Any]:
        """Record an active worker worktree path mapping in the run ledger."""
        resolved_wt = Path(worktree_path).resolve().as_posix()
        with _orch_lock(self.orch_dir):
            state = self.load()
            worktrees = dict(state.get("worktrees") or {})
            worktrees[resolved_wt] = str(worker_id)
            state["worktrees"] = worktrees
            if base_commit is not None:
                branch = worktree.checked_out_branch(Path(resolved_wt))
                if not branch:
                    raise InvalidTransitionError("Register a checked-out worker branch: " + worker_id)
                state.setdefault("worker_details", {})[worker_id] = {
                    "path": resolved_wt, "base_commit": base_commit, "branch": branch,
                }
            self._log_event(
                "worktree_registered",
                {"worker_id": str(worker_id), "path": resolved_wt},
            )
            return self._save(state)

    def set_worker_assignments(self, assignments: Dict[str, List[str]], shared_base: List[str]) -> Dict[str, Any]:
        with _orch_lock(self.orch_dir):
            state = self.load()
            if state["active_mode"] != "orch-swarm" or state["phase"] != "PLANNING":
                raise InvalidTransitionError("Set worker assignments in the PLANNING phase of swarm.")
            return worktree.write_parallel_lock(
                self.workspace_root, assignments, shared_base=shared_base, lock_path=self.run_dir / "parallel-lock.json"
            )

    def _check_integration_scope(self, state: Dict[str, Any], head: str) -> None:
        # Conflict resolutions and direct fixes can add changes outside worker diffs.
        integration = state["integration"]
        scope = state["execution"]["scope"]
        paths = worktree.changed_paths(Path(integration["path"]), integration["base_commit"], head)
        outside = [path for path in paths if not plan.matches_path(path, scope["allowed_files"])
                   or plan.matches_path(path, scope["forbidden_files"])]
        if outside:
            raise InvalidTransitionError("Integration changed paths outside the plan: " + ", ".join(outside))

    def _freeze_integration_review(self, state: Dict[str, Any]) -> Dict[str, Any]:
        self._frozen_execution(state)
        lock = worktree.load_parallel_lock(self.workspace_root, run_dir=self.run_dir) or {}
        integration = state.get("integration")
        if not integration or not lock.get("workers"):
            raise InvalidTransitionError("Integrate the assigned workers before entering REVIEWING.")
        integration_root = Path(integration["path"])
        head = worktree.commit_id(integration_root, "HEAD")
        if not worktree.is_checked_out_branch(integration_root, integration["branch"], head):
            raise InvalidTransitionError("Integration branch must be checked out before entering REVIEWING.")
        if worktree.has_uncommitted_changes(integration_root):
            raise InvalidTransitionError("Commit integration changes before entering REVIEWING.")
        self._check_integration_scope(state, head)
        workers = {}
        branches = {}
        for name in sorted(lock["workers"]):
            detail = state.get("worker_details", {}).get(name)
            merged = integration["merged"].get(name)
            if not detail or not merged or not Path(detail["path"]).is_dir():
                raise InvalidTransitionError("Missing worker worktree or integration: " + name)
            worker_root = Path(detail["path"])
            if worktree.has_uncommitted_changes(worker_root):
                raise InvalidTransitionError("Uncommitted worker changes: " + name)
            # Earlier CLI ledgers used this branch namespace without storing it.
            branch = detail.get("branch") or "orch/{}/{}".format(self.run_id, name)
            if not worktree.is_checked_out_branch(worker_root, branch, merged) or not worktree.includes_commit(integration_root, merged, head):
                raise InvalidTransitionError("Integrate the latest commit for worker: " + name)
            workers[name] = merged
            branches[name] = branch
        return {
            "branch": integration["branch"], "commit": head, "workers": workers, "worker_branches": branches,
            "fingerprint": self._workspace_fingerprint(state),
        }

    def _check_integration_review(self, state: Dict[str, Any]) -> None:
        review = state.get("integration_review")
        if not review or not review.get("worker_branches"):
            raise InvalidTransitionError("No frozen worker commits. Enter EXECUTING, confirm and integrate workers, then enter REVIEWING.")
        root = self.verification_workspace(state)
        if not worktree.is_checked_out_branch(root, review["branch"], review["commit"]):
            raise InvalidTransitionError("Integration branch changed after review started. Return to EXECUTING.")
        self._check_integration_scope(state, review["commit"])
        if self._workspace_fingerprint(state) != review["fingerprint"]:
            raise InvalidTransitionError("Integration changed after review started. Return to EXECUTING and enter REVIEWING again.")

    def integrate_worker(self, worker: str) -> Dict[str, Any]:
        with _orch_lock(self.orch_dir):
            state = self.load()
            if state["active_mode"] != "orch-swarm" or state["phase"] != "EXECUTING":
                raise InvalidTransitionError("Worker integration requires an EXECUTING swarm run.")
            execution = self._frozen_execution(state)
            detail = state.get("worker_details", {}).get(worker)
            lock = worktree.load_parallel_lock(self.workspace_root, run_dir=self.run_dir) or {}
            if detail is None or worker not in lock.get("workers", {}):
                raise LedgerError("Worker needs a registered worktree and a write assignment: " + worker)
            root = Path(detail["path"])
            base = detail["base_commit"]
            if worktree.has_uncommitted_changes(root):
                raise worktree.DirtyWorktreeError("Commit the worker's changes before integration: " + worker)
            branch = detail.get("branch") or "orch/{}/{}".format(self.run_id, worker)
            if worktree.checked_out_branch(root) != branch:
                raise InvalidTransitionError("Check out the registered worker branch before integration: " + branch)
            head = worktree.commit_id(root, "refs/heads/" + branch)
            if not worktree.includes_commit(root, base, head):
                raise LedgerError("Worker HEAD no longer descends from its registered base.")
            paths = worktree.changed_paths(root, base, head)
            scope = execution["scope"]
            outside = [
                path for path in paths
                if not plan.matches_path(path, lock["workers"][worker])
                or not plan.matches_path(path, scope["allowed_files"])
                or plan.matches_path(path, scope["forbidden_files"])
            ]
            if outside:
                raise LedgerError("Worker changed paths outside its assignment: " + ", ".join(outside))
            integration = state.get("integration")
            if integration is None:
                integration = worktree.create_integration(self.workspace_root, self.run_id, base)
                state["integration"] = integration
                self._save(state)
            if integration["base_commit"] != base:
                raise LedgerError("Worker base differs from the pinned integration base.")
            integration_root = Path(integration["path"])
            previous = integration["merged"].get(worker)
            if previous and not worktree.includes_commit(root, previous, head):
                raise LedgerError("Worker branch rewrote a commit already merged into integration.")
            previous_head = worktree.commit_id(integration_root, "HEAD")
            integrated_head = worktree.integrate_commit(integration_root, head)
            integration["merged"][worker] = head
            if integrated_head != previous_head:
                state["verification_by_command"] = {}
                state["latest_verification"] = None
            self._log_event("worker_integrated", {"worker": worker, "commit": head, "integration": integrated_head, "files": paths})
            self._save(state)
            return {"worker": worker, "commit": head, "integration": integration, "head": integrated_head, "files": paths}

    def unregister_worktree(self, worker_id: str) -> Dict[str, Any]:
        """Remove registered worktree path mappings for worker_id from the run ledger."""
        with _orch_lock(self.orch_dir):
            state = self.load()
            worktrees = dict(state.get("worktrees") or {})
            removed = [p for p, wid in worktrees.items() if wid == str(worker_id)]
            for path_key in removed:
                del worktrees[path_key]
            state["worktrees"] = worktrees
            self._log_event(
                "worktree_unregistered",
                {"worker_id": str(worker_id), "removed_paths": removed},
            )
            return self._save(state)

    def close_run(
        self, status: str = "COMPLETED", reason: str = "", clear_active: bool = True
    ) -> Dict[str, Any]:
        if status not in TERMINAL_PHASES:
            raise LedgerError("Close status must be COMPLETED or HALTED.")
        with _orch_lock(self.orch_dir):
            state = self.load()
            current = state["phase"]
            if status == "COMPLETED":
                if current == "HALTED" or state["circuit_breaker"].get("tripped"):
                    raise CircuitBreakerTrippedError(
                        "Cannot close HALTED run '{0}' as COMPLETED; recover via human-only 'orchctl unhalt' first.".format(
                            self.run_id
                        )
                    )
                if "COMPLETED" not in ALLOWED_TRANSITIONS.get(current, ()):
                    raise InvalidTransitionError(
                        "Cannot close run '{0}' as COMPLETED from phase '{1}'; transition to REVIEWING first.".format(
                            self.run_id, current
                        )
                    )
                self.require_completion(state)
            elif status == "HALTED" and current == "COMPLETED":
                raise InvalidTransitionError(
                    "Cannot close COMPLETED run '{0}' as HALTED.".format(self.run_id)
                )

            state["phase"] = status
            if status == "HALTED" and not state["circuit_breaker"].get("tripped"):
                state["circuit_breaker"] = {
                    "tripped": True,
                    "reason": reason or "Run manually halted.",
                    "trigger": None,
                    "tripped_at": utc_now_iso(),
                }
            self._log_event("run_closed", {"status": status, "reason": reason})
            state = self._save(state)
            if clear_active and self.active_path.exists():
                try:
                    active = _read_json_strict(self.active_path, "active_run.json")
                except CorruptedLedgerError:
                    active = {"run_id": self.run_id}
                if active.get("run_id") == self.run_id:
                    self.active_path.unlink()
            return state

    def unhalt(self, confirm_run_id: str, note: str = "") -> Dict[str, Any]:
        """Recover a HALTED run back to PLANNING after explicit human confirmation."""
        with _orch_lock(self.orch_dir):
            state = self.load()
            if state["phase"] != "HALTED" and not state["circuit_breaker"].get("tripped"):
                raise InvalidTransitionError(
                    "Run '{0}' is not HALTED (current phase: {1}).".format(
                        self.run_id, state["phase"]
                    )
                )
            if str(confirm_run_id) != self.run_id:
                raise LedgerError(
                    "Confirmation run_id '{0}' does not match '{1}'.".format(
                        confirm_run_id, self.run_id
                    )
                )

            prev_cb = dict(state["circuit_breaker"])
            prev_counters = dict(state["counters"])
            state["phase"] = "PLANNING"
            state["counters"] = {
                "consecutive_failures": 0,
                "escalations": 0,
                "challenge_rounds": 0,
                "verifier_rejections": 0,
                "execution_steps": 0,
            }
            state["circuit_breaker"] = {
                "tripped": False,
                "reason": None,
                "trigger": None,
                "tripped_at": None,
            }
            self._log_event(
                "run_unhalted",
                {
                    "note": note,
                    "previous_circuit_breaker": prev_cb,
                    "previous_counters": prev_counters,
                },
            )
            return self._save(state)

    def get_diagnostic_report(self) -> Dict[str, Any]:
        state = self.load()
        report: Dict[str, Any] = {
            "run_id": state["run_id"],
            "active_mode": state["active_mode"],
            "phase": state["phase"],
            "integrity_mode": state["integrity_mode"],
            "counters": state["counters"],
            "limits": state["limits"],
            "circuit_breaker": state["circuit_breaker"],
            "escalation_history": state["escalation_history"],
            "latest_verification": state["latest_verification"],
            "integration": state.get("integration"),
            "integration_review": state.get("integration_review"),
        }
        if state["phase"] == "COMPLETED":
            latest = state.get("latest_verification") or {}
            version = latest.get("fingerprint_version")
            if version == evidence.FINGERPRINT_VERSION:
                report["evidence_scope"] = "git, locked tests and declared inputs"
            elif version == 2:
                report["evidence_scope"] = "historical v2 fingerprint (limited directory symlink coverage)"
            else:
                report["evidence_scope"] = "historical fingerprint (before declared inputs)"
        if state.get("model_config") is not None:
            report["model_config"] = state["model_config"]
        return report


def init_run(
    workspace: str,
    mode: str,
    run_id: Optional[str] = None,
    integrity_mode: str = "development",
    locked_tests: Optional[List[str]] = None,
    allowed_write_paths: Optional[List[str]] = None,
    negative_constraints: Optional[List[str]] = None,
    limits: Optional[Dict[str, int]] = None,
    model_config: Optional[Dict[str, Any]] = None,
) -> RunLedger:
    """Initialize a new orchestration run while enforcing the active_mode mutex lock."""
    if mode not in VALID_MODES:
        raise LedgerError("Invalid mode '{0}'. Expected one of: {1}".format(mode, ", ".join(VALID_MODES)))
    if integrity_mode not in VALID_INTEGRITY_MODES:
        raise LedgerError(
            "Invalid integrity_mode '{0}'. Expected one of: {1}".format(
                integrity_mode, ", ".join(VALID_INTEGRITY_MODES)
            )
        )

    ws_root = Path(workspace).resolve()
    orch_dir = ws_root / ".orch"
    active_path = orch_dir / "active_run.json"

    with _orch_lock(orch_dir):
        gitignore_path = orch_dir / ".gitignore"
        if not gitignore_path.exists():
            gitignore_path.write_text("*\n", encoding="utf-8")
        if active_path.exists():
            active = _read_json_strict(active_path, "active_run.json")
            existing_id = active.get("run_id")
            if not existing_id:
                raise CorruptedLedgerError("active_run.json missing run_id.")
            existing_ledger = RunLedger(ws_root, str(existing_id))
            existing_state = existing_ledger.load()
            existing_phase = existing_state["phase"]
            if existing_phase == "HALTED" or existing_state["circuit_breaker"].get("tripped"):
                raise CircuitBreakerTrippedError(
                    "Active run '{0}' is HALTED. Inspect diagnostics and clear explicitly before starting a new run.".format(
                        existing_id
                    )
                )
            if existing_phase != "COMPLETED":
                raise ModeConflictError(
                    "Active run '{0}' (mode '{1}', phase '{2}') holds the mutex lock.".format(
                        existing_id, existing_state["active_mode"], existing_phase
                    )
                )

        new_run_id = run_id or "{0}-{1}".format(
            datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d%H%M%S"),
            uuid.uuid4().hex[:6],
        )
        merged_limits = dict(DEFAULT_LIMITS)
        if limits:
            for k, v in limits.items():
                if k in merged_limits:
                    merged_limits[k] = int(v)

        now = utc_now_iso()
        state: Dict[str, Any] = {
            "schema_version": SCHEMA_VERSION,
            "run_id": new_run_id,
            "workspace_root": str(ws_root),
            "created_at": now,
            "updated_at": now,
            "active_mode": mode,
            "phase": "PLANNING",
            "integrity_mode": integrity_mode,
            "plan_path": None,
            "locked_tests": list(locked_tests or []),
            "allowed_write_paths": list(allowed_write_paths or []),
            "negative_constraints": list(negative_constraints or []),
            "counters": {
                "consecutive_failures": 0,
                "escalations": 0,
                "challenge_rounds": 0,
                "verifier_rejections": 0,
                "execution_steps": 0,
            },
            "limits": merged_limits,
            "circuit_breaker": {
                "tripped": False,
                "reason": None,
                "trigger": None,
                "tripped_at": None,
            },
            "escalation_history": [],
            "latest_verification": None,
            "worktrees": {},
        }
        if model_config is not None:
            state["model_config"] = model_config

        ledger = RunLedger(ws_root, new_run_id)
        try:
            state["locked_tests"] = plan.normalize_paths(ws_root, state["locked_tests"])
        except ValueError as exc:
            raise LedgerError(str(exc)) from exc
        ledger._capture_baselines(state["locked_tests"])
        _atomic_write_json(ledger.state_path, state)
        _atomic_write_json(
            active_path,
            {
                "run_id": new_run_id,
                "active_mode": mode,
                "phase": "PLANNING",
                "updated_at": now,
            },
        )
        init_payload: Dict[str, Any] = {
            "active_mode": mode,
            "integrity_mode": integrity_mode,
            "locked_tests": state["locked_tests"],
            "allowed_write_paths": state["allowed_write_paths"],
        }
        if model_config is not None:
            init_payload["model_config"] = model_config
        ledger._log_event("run_initialized", init_payload)
        return ledger


def load_active_run(cwd: Optional[str] = None) -> Optional[RunLedger]:
    """Locate and load the active RunLedger for cwd, or return None if none exists."""
    ws_root = find_workspace_orch_root(cwd)
    if ws_root is None:
        return None
    active_path = ws_root / ".orch" / "active_run.json"
    active = _read_json_strict(active_path, "active_run.json")
    run_id = active.get("run_id")
    if not isinstance(run_id, str) or not run_id:
        raise CorruptedLedgerError("active_run.json missing valid run_id.")
    ledger = RunLedger(ws_root, run_id)
    ledger.load()
    return ledger
