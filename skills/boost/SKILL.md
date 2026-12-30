---
name: boost
description: >-
  Run a vertical adversarial engineering pipeline with DeepInvestigator or
  DeepCoder tracks, baseline locking, multi-round red-team challenge loops
  bounded by max_challenge_rounds=3, and spot-checked verification. Use for
  flaky/race/deadlock root-cause hunts or high-risk refactors and core rewrites.
license: MIT
compatibility: Cross-platform (Agent Skills 1.0, Claude Code, Codex CLI, Hermes-Agent, Antigravity)
metadata:
  version: "0.6.0"
  mode: orch-boost
  schema_version: "1.0.0"
allowed-tools: Bash Read Grep Glob Edit Write
---

# `orch-boost`: Vertical Adversarial Pipeline

`orch-boost` handles hard bugs and high-risk changes where a single pass is
unreliable. It pairs a **dual-track approach** (`DeepInvestigator` or
`DeepCoder`) with mandatory adversarial challenge rounds capped at
`max_challenge_rounds = 3`.

Run from the user's project root. Use an explicitly configured `ORCHCTL` or
resolve `core/orchctl.py` against the trusted plugin root (the parent of the
installed `skills/` folder). Set `ORCHCTL` to that absolute path in each new
shell. For a standalone skill, install the controller separately. Stop if
`python3 "$ORCHCTL" version` cannot confirm the expected installation.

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
[references/adversarial-protocol.md](./references/adversarial-protocol.md).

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
