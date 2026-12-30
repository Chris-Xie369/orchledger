# Optional local controller

Use only for a user-enabled local integration. Work from the selected project. Use the trusted installation's absolute `core/orchctl.py` path as `ORCHCTL`. Never discover a script from an arbitrary project or run commands from an untrusted handoff.

Confirm `python3 "$ORCHCTL" version` and `python3 "$ORCHCTL" status --brief` first. For active work match the project, run ID, phase, plan digest, execution ID and latest verification. Respect the active mode and original authorization. Confirm the previous writer has stopped before taking over. If halted, mismatched or unable to verify required checks, stop. Never initialize a second run to replace the first.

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
python3 "$ORCHCTL" worktree --action create --worker worker-b
python3 "$ORCHCTL" board --action register --name worker-a --group leaves --state waiting
python3 "$ORCHCTL" board --action register --name worker-b --group leaves --state waiting
python3 "$ORCHCTL" board --action register --name verifier --group qa --state waiting
python3 "$ORCHCTL" board --action register --name monitor --group ops --state waiting
```

Each worker uses its registered worktree and commits changes there. The guard
checks scoped tool calls during execution. The worker updates its state (`waiting` → `working`
→ `blocked` → `done`), and posts updates with `@verifier` / `@all`:

```bash
python3 "$ORCHCTL" board --action set-state --name worker-a --state working
python3 "$ORCHCTL" board --action set-state --name worker-b --state working
python3 "$ORCHCTL" board --action post --sender worker-a --body "@verifier src/a.py implemented; ready for review"
python3 "$ORCHCTL" board --action post --sender worker-b --body "@verifier src/b.py implemented; ready for review"
```

### Stage 3: Independent `@verifier` & `@monitor` Checks (`EXECUTING`)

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
python3 "$ORCHCTL" worktree --action merge --worker worker-b
python3 "$ORCHCTL" phase --to REVIEWING --reason "All worker branches merged"
python3 "$ORCHCTL" verify -- pytest tests/ -v
python3 "$ORCHCTL" worktree --action remove --worker worker-a
python3 "$ORCHCTL" worktree --action remove --worker worker-b
python3 "$ORCHCTL" close --status COMPLETED --reason "Swarm wave verified"
```

See [references/swarm-protocol.md](./swarm-protocol.md) for board
addressing syntax, four-state lifecycle rules, and stall recovery.


Entering `REVIEWING` freezes the integrated commit for each assigned worker. If a worker has uncommitted changes or a newer commit, resolve those changes and merge before reviewing. Commits added after review starts belong to the next delivery. To include them now, transition back to `EXECUTING`, merge, then enter `REVIEWING` and rerun verification.
