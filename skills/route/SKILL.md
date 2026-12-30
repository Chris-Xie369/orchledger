---
name: route
description: >-
  Classify a task request deterministically and route it to direct execution,
  orch-loop, orch-boost (DeepInvestigator or DeepCoder), orch-swarm, or
  orch-teamwork while respecting the active run mutex lock. Use when starting a
  non-trivial task and choosing the right orchestration mode.
license: MIT
compatibility: Cross-platform (Agent Skills 1.0, Claude Code, Codex CLI, Hermes-Agent, Antigravity)
metadata:
  version: "0.5.0"
  mode: orch-route
  schema_version: "1.0.0"
allowed-tools: Bash Read Grep Glob
---

# `orch-route`: Deterministic Intent Router

`orch-route` prevents under-orchestrating high-risk work and over-orchestrating
simple questions by scoring the user request through `core/orchctl.py route`
and checking `.orch/active_run.json` before launching any mode.

Run from the user's project root. Use an explicitly configured `ORCHCTL` or
resolve `core/orchctl.py` against the trusted plugin root (the parent of the
installed `skills/` folder). Set `ORCHCTL` to that absolute path in each new
shell. For a standalone skill, install the controller separately. Stop if
`python3 "$ORCHCTL" version` cannot confirm the expected installation.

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

See [references/routing-matrix.md](./references/routing-matrix.md) for the full
bilingual signal table and tie-breaking rules.
