---
name: swarm
description: >-
  Coordinate horizontal multi-worker execution using a non-coding commander,
  static import dependency wave analysis, .parallel-lock.json write scopes,
  isolated git worktrees, an append-only SQLite WAL board, independent
  @verifier QA, and @monitor stall checks. Use for multi-file parallel work.
license: MIT
compatibility: Cross-platform (Agent Skills 1.0, Claude Code, Codex CLI, OpenCode, Hermes-Agent, Antigravity)
metadata:
  version: "0.5.0"
  mode: orch-swarm
  schema_version: "1.0.0"
allowed-tools: Bash Read Grep Glob Edit Write
---

# `orch-swarm`: Horizontal Shared-Board Parallelism

`orch-swarm` orchestrates parallel changes safely by separating a **non-coding
commander** from **write-scoped workers** backed by `core/worktree.py` and
`core/board.py`.

Run from the user's project root. Use an explicitly configured `ORCHCTL` or
resolve `core/orchctl.py` against the trusted plugin root (the parent of the
installed `skills/` folder). Set `ORCHCTL` to that absolute path in each new
shell. For a standalone skill, install the controller separately. Stop if
`python3 "$ORCHCTL" version` cannot confirm the expected installation.

## Commander Rules

1. The commander **does not edit application code directly** during parallel
   waves; it analyzes dependencies, partitions write locks, assigns tasks on
   the board, integrates verified branches, and runs final verification.
2. Only one orchestration mode may hold `.orch/active_run.json` at a time.

## Execution Pipeline

### Stage 1: Static Wave Pre-Check & Lock Partition (`PLANNING`)

Initialize the run in `orch-swarm` mode and analyze static imports before
spawning workers:

```bash
python3 "$ORCHCTL" init --mode orch-swarm --lock-test tests/test_target.py
python3 "$ORCHCTL" worktree --action analyze --files src/base.py src/a.py src/b.py --fan-in 2
```

- **Wave 0 (`shared_base`)**: High fan-in files (`fan_in >= 2`) MUST complete
  sequentially before parallel waves start.
- **Wave 1+ (`parallel_leaves`)**: Disjoint files receive non-overlapping
  `.parallel-lock.json` assignments:

```bash
python3 "$ORCHCTL" worktree --action lock \
  --assignments-json '{"worker-a": ["src/a.py"], "worker-b": ["src/b.py"]}' \
  --shared-base src/base.py
```

### Stage 2: Worktree Isolation & Board Registration (`EXECUTING`)

Create isolated worktrees per worker and register workers plus `@verifier` and
`@monitor` on the SQLite WAL board:

```bash
python3 "$ORCHCTL" scope --plan-path ".orch/runs/<run-id>/artifacts/plan.json"
python3 "$ORCHCTL" phase --to EXECUTING --reason "Wave 1 locks partitioned"
python3 "$ORCHCTL" worktree --action create --worker worker-a
python3 "$ORCHCTL" board --action register --name worker-a --group leaves --state waiting
python3 "$ORCHCTL" board --action register --name verifier --group qa --state waiting
python3 "$ORCHCTL" board --action register --name monitor --group ops --state waiting
```

Each worker uses its registered worktree and commits changes there. The guard
checks scoped tool calls during execution. The worker updates its state (`waiting` → `working`
→ `blocked` → `done`), and posts updates with `@verifier` / `@all`:

```bash
python3 "$ORCHCTL" board --action set-state --name worker-a --state working
python3 "$ORCHCTL" board --action post --sender worker-a --body "@verifier src/a.py implemented; ready for review"
```

### Stage 3: Independent `@verifier` & `@monitor` Checks (`REVIEWING`)

- `@monitor` periodically checks for silent stalled workers:
  ```bash
  python3 "$ORCHCTL" board --action check-stall --timeout 300
  ```
- `@verifier` inspects diffs and test integrity independently. If `@verifier`
  rejects a worker's output, record the rejection:
  ```bash
  python3 "$ORCHCTL" verifier-reject --reason "Missing edge-case validation in src/a.py"
  ```
  Reaching `max_verifier_rejections = 2` trips the `HALTED` hard circuit breaker.

### Stage 4: Clean Merge, Safe Teardown & Verification

While executing, merge each worker's committed result through the controller.
Merge checks the worker's pinned base and write assignment. It reports conflicts
without deleting either branch. Move to review after integrating the expected
workers, then run the plan checks in the integration worktree via the controller.
After successful checks, clean up the worker worktrees and close the run.
The report includes the integration branch and commit to hand off.

```bash
python3 "$ORCHCTL" worktree --action merge --worker worker-a
python3 "$ORCHCTL" phase --to REVIEWING --reason "All worker branches merged"
python3 "$ORCHCTL" verify -- pytest tests/ -v
python3 "$ORCHCTL" worktree --action remove --worker worker-a
python3 "$ORCHCTL" close --status COMPLETED --reason "Swarm wave verified"
```

See [references/swarm-protocol.md](./references/swarm-protocol.md) for board
addressing syntax, four-state lifecycle rules, and stall recovery.


Entering `REVIEWING` freezes the integrated commit for each assigned worker. If a worker has uncommitted changes or a newer commit, resolve those changes and merge before reviewing. Commits added after review starts belong to the next delivery. To include them now, transition back to `EXECUTING`, merge, then enter `REVIEWING` and rerun verification.
