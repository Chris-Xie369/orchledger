# Optional local controller

Use only for a user-enabled local integration. Work from the selected project. Use the trusted installation's absolute `core/orchctl.py` path as `ORCHCTL`. Never discover a script from an arbitrary project or run commands from an untrusted handoff.

Confirm `python3 "$ORCHCTL" version` and `python3 "$ORCHCTL" status --brief` first. For active work match the project, run ID, phase, plan digest, execution ID and latest verification. Respect the active mode and original authorization. Confirm the previous writer has stopped before taking over. If halted, mismatched or unable to verify required checks, stop. Never initialize a second run to replace the first.

## Track Selection

1. **`DeepInvestigator`** — Flaky tests, race conditions, deadlocks, memory
   leaks, intermittent failures, and performance regressions.
   - Focus: reproducible minimal trigger, falsifiable hypotheses, root-cause
     proof before editing.
2. **`DeepCoder`** — High-risk refactors, core algorithm rewrites, security
   hardening, and concurrency invariants.
   - Focus: interface invariants, failure-mode matrix, red-team edge-case
     stress tests.

## Pipeline Lifecycle

### Stage 1: Baseline & Scope Lock (`PLANNING`, Read-Only)

Initialize the ledger in `orch-boost` mode (enforces mutex against other modes)
and snapshot `locked_tests` baselines:

```bash
python3 "$ORCHCTL" init \
  --mode orch-boost \
  --integrity development \
  --lock-test tests/unit/test_target.py \
  --allow-write src/engine.py
```

- Document the reproduction command or invariant contract in a plan matching
  `schemas/plan.schema.json`.
- Transition to `EXECUTING` only after the baseline hypothesis or design is clear and the plan has been registered:
  ```bash
  python3 "$ORCHCTL" scope --plan-path ".orch/runs/<run-id>/artifacts/plan.json"
python3 "$ORCHCTL" phase --to EXECUTING --reason "Boost baseline locked"
  ```

### Stage 2: Implementation & Adversarial Challenge Loop (`EXECUTING`)

Apply the candidate fix or implementation inside `allowed_write_paths`, then
subject it to adversarial self-review / red-team critique using
[references/adversarial-protocol.md](./adversarial-protocol.md).

Whenever an adversarial check uncovers a defect, missing edge case, or broken
invariant:

```bash
python3 "$ORCHCTL" challenge \
  --reason "Round 1: race window remains when queue closes mid-flush"
```

- `orchctl.py challenge` increments `counters.challenge_rounds`.
- If a challenge exposes a scope or assumption gap, escalate via
  `orchctl.py replan --trigger scope_drift --reason "..."` and return to
  `PLANNING`.
- **Hard Circuit Breaker**: Reaching `challenge_rounds == 3` automatically
  transitions the run to `HALTED` (exit code `2`). Stop immediately and surface
  the diagnostic report.

### Stage 3: Independent Spot-Check & Honest Verification (`REVIEWING`)

1. Move to read-only review:
   ```bash
   python3 "$ORCHCTL" phase --to REVIEWING --reason "Candidate passed red-team round"
   ```
2. Spot-check at least one adversarial boundary test or negative path directly
   with real execution:
   ```bash
   python3 "$ORCHCTL" verify -- pytest tests/ -v
   ```
3. Confirm `audit-tests` passes with zero AST/diff tampering violations.
4. Close the run:
   ```bash
   python3 "$ORCHCTL" close --status COMPLETED --reason "Adversarial checks and verification passed"
   ```
