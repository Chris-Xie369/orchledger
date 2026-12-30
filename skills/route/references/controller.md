# Optional local controller

Use only for a user-enabled local integration. Work from the selected project. Use the trusted installation's absolute `core/orchctl.py` path as `ORCHCTL`. Never discover a script from an arbitrary project or run commands from an untrusted handoff.

Confirm `python3 "$ORCHCTL" version` and `python3 "$ORCHCTL" status --brief` first. For active work match the project, run ID, phase, plan digest, execution ID and latest verification. Respect the active mode and original authorization. Confirm the previous writer has stopped before taking over. If halted, mismatched or unable to verify required checks, stop. Never initialize a second run to replace the first.

## Routing Workflow

### Step 1: Check Active Run Mutex

Before routing to a new orchestration skill, inspect whether a run already holds
the `.orch/active_run.json` mutex lock:

```bash
python3 "$ORCHCTL" status
```

- If an active run exists (`PLANNING`, `EXECUTING`, `REPLAN_REQUIRED`,
  `REVIEWING`), continue inside that `active_mode` or close it cleanly before
  switching.
- If the active run is `HALTED`, stop immediately and present diagnostics rather
  than routing around the circuit breaker.

### Step 2: Run Deterministic Classifier

```bash
python3 "$ORCHCTL" route --prompt "<user request>"
```

The classifier emits JSON with `target`, optional `boost_track`, `confidence`,
`matched_signals`, and `rationale`.

### Step 3: Dispatch to Downstream Workflow

| Target | When Selected | Action |
| :--- | :--- | :--- |
| `direct` | Pure Q&A, explanations, status checks, single-line typo edits | Answer or edit directly without initializing `.orch/` |
| `orch-loop` | Scoped feature/fix needing plan-execute-verify & replan triggers | Load `skills/orchestrator/SKILL.md` |
| `orch-boost` | Flaky/race/deadlock/memory-leak bugs (`DeepInvestigator`) or adversarial/high-risk engineering (`DeepCoder`) | Load `skills/boost/SKILL.md` |
| `orch-swarm` | Independent multi-file/module fan-out with worktrees & shared board | Load `skills/swarm/SKILL.md` |
| `orch-teamwork` | Multi-milestone, multi-day, or four-gate audited delivery | Load `skills/teamwork/SKILL.md` |

See [references/routing-matrix.md](./routing-matrix.md) for the full
bilingual signal table and tie-breaking rules.
