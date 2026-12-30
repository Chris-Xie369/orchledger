---
name: orchestrator
description: >-
  Run a single-session, dual-role planning and execution loop with a deterministic
  ledger, read-only planning gate, five automatic replan triggers, hard circuit
  breakers, and evidence-gated review delivery. Use when a task benefits from
  strict plan-first execution, automatic escalation on repeated failures or
  scope drift, and verified test integrity before completion.
license: MIT
compatibility: Cross-platform (Agent Skills 1.0, Claude Code, Codex CLI, OpenCode, Hermes-Agent, Antigravity)
metadata:
  version: "0.6.0"
  mode: orch-loop
  schema_version: "1.0.0"
allowed-tools: Bash Read Grep Glob Edit Write AskUserQuestion
---

# `orchestrator`: Dual-Model Bidirectional Planning & Execution Loop

`orchestrator` enforces the deterministic `orch-loop` four-phase state machine
backed by `core/orchctl.py` and `.orch/runs/<run-id>/state.json`:

1. **`PLANNING` (Read-Only)** — Explore the codebase, lock test baselines,
   define allowed write paths, and emit a structured plan conforming to
   `schemas/plan.schema.json`.
2. **`EXECUTING` (Scoped Write)** — Implement the approved plan inside
   `allowed_write_paths`, tracking tool outcomes and step budget.
3. **`REPLAN_REQUIRED` (Automatic Escalation)** — Any of the five replan
   triggers immediately halts mutation, increments `escalations`, and hands back
   to `PLANNING` via a compact `schemas/handoff.schema.json` payload.
4. **`REVIEWING` → `COMPLETED` (Evidence-Gated Delivery)** — Run real
   verification commands (`orchctl.py verify`), audit locked tests for
   tampering, and obtain planner sign-off before closing the run.

## Locating `orchctl.py` Across Hosts & External Repos

Use the absolute path to the installed controller. For a plugin, locate the trusted root two directories above this skill's directory (the parent of `skills/`). Pass that root as `ORCHLEDGER_ROOT` if the host does not expose a plugin root. For standalone skills, set `ORCHCTL` to the separate installation. Never guess the controller from an unrelated project checkout.

```bash
for p in \
  "${ORCHCTL:-}" \
  "${ORCHLEDGER_ROOT:+$ORCHLEDGER_ROOT/core/orchctl.py}" \
  "${PLUGIN_ROOT:+$PLUGIN_ROOT/core/orchctl.py}" \
  "${CLAUDE_PLUGIN_ROOT:+$CLAUDE_PLUGIN_ROOT/core/orchctl.py}" \
  "$HOME/.orchledger/bundle/core/orchctl.py" \
  "$HOME/.claude/plugins/orchledger/core/orchctl.py" \
  "$HOME/.gemini/config/plugins/orchledger/core/orchctl.py" \
  "$HOME/.codex/orchledger/core/orchctl.py" \
  "$HOME/.config/opencode/orchledger/core/orchctl.py" \
  "$HOME/.hermes/plugins/orchledger/core/orchctl.py"; do
  if [ -n "$p" ] && [ -f "$p" ]; then ORCHCTL="$p"; break; fi
done
```

If no controller is found, stop and explain the installation step. Check `python3 "$ORCHCTL" version` before initializing a project. Where several installations exist, confirm the path matches the enabled hooks.

## Model & Effort Configuration (Cross-Host)

Built-in vendor-neutral defaults are `planner: inherit (effort=high)` and `executor: inherit (effort=medium)`. Precedence is strictly: **single-run override > project config (`.orchledger.json`) > global config (`~/.orchledger/config.json`) > defaults**. Open model identifiers (any host-configured model ID or `inherit`) and efforts (`low`, `medium`, `high`, `xhigh`, `max`, `inherit`) are supported.

### 1. Chat-Based Config Inspection & Persistence (No Manual File Edits)
Never tell the user to manually edit config files. Execute via `orchctl.py config`:
- `/orchledger:orchestrator config [global|project]` (without `set` or `reset`):
  1. Run `python3 "$ORCHCTL" config show` first to discover the active host (`host`), current config (`planner`, `executor`, `sources.project_exists`), and live `discovered_models` (including each model's `supports_effort` and `supported_efforts`).
  2. Determine target scope automatically: use `global` or `project` if explicitly requested; otherwise use `project` when `sources.project_exists` is `true`, else `global`.
  3. Launch **ONE single-screen interactive menu** via the host's native interactive selector tool (or numbered text fallback if the host has no interactive selector) with **NO second round**, built **strictly from `discovered_models` and their `supported_efforts`** (never invent or hardcode vendor model names):
     - **Q1 (`Planner模型`, note target scope in prompt)**: `Keep current (<cur>)` + items from `discovered_models` + `inherit` *(Other = any custom model ID)*; if `discovered_models` is empty (e.g. desktop/Gateway sessions where models are managed remotely and not injected via env), show ONLY `Keep current (<cur>)` (plus `inherit` if `<cur>` != `inherit`) and `Other` (for custom ID input) — never guess or read stale models from unrelated CLI config files.
     - **Q2 (`Planner强度`)**: `Keep current (<cur>)` + options from `supported_efforts` for the active host/models (if `supports_effort` is `false` or only `["inherit"]`, show `inherit` / explain effort is host-managed).
     - **Q3 (`Executor模型`)**: `Keep current (<cur>)` + the **exact same `discovered_models` list** + `inherit` *(Other = any custom model ID)*.
     - **Q4 (`Executor强度`)**: `Keep current (<cur>)` + options from `supported_efforts` for the active host/models (if `supports_effort` is `false` or only `["inherit"]`, show `inherit` / explain effort is host-managed).
  4. Immediately run `python3 "$ORCHCTL" config set --scope <scope> ...` once after Submit and print the updated effective config table.
  - *Tip*: For instant zero-LLM terminal setup, users can run `orch-config` or `python3 "$ORCHCTL" config ui`.
- `/orchledger:orchestrator config set ...` or natural-language requests (e.g. "remember my global planner as <model>:high and executor as <model>:medium") → parse flags (`--scope global|project`, default `global`, optional `--mode orch-loop`, `--planner <model[:effort]>`, `--executor <model[:effort]>`, `--planner-effort`, `--executor-effort`) and run `python3 "$ORCHCTL" config set ...`.
- `/orchledger:orchestrator config reset [--global|--project|--all]` → run `python3 "$ORCHCTL" config reset --scope <scope>`.

### 2. Single-Run Overrides & Ledger Recording
Before planning, parse optional leading args before `<task>`:
- Positional: `<planner[:effort]> <executor[:effort]> <task>` (e.g. `<planner-model>:high <executor-model>:low <task>`)
- Key-value: `planner=<model[:effort]> executor=<model[:effort]> <task>`
- No model args: omit flags so resolved global/project/default config applies.

Pass any single-run overrides to `init` (`--planner ... --executor ...`) and report the resolved `model_config` (`model`, `effort`, and source) to the user.

### 3. Cross-Host Runtime Dispatch
- For an authorized Codex text consultation, run `python3 "$ORCHCTL" role --prompt "<task or short handoff>"` from the project root during the appropriate phase. This uses model quota. Let the controller choose and resume the phase's thread. Pass the same optional `--context-file <public-or-approved-file>` on each call for initial or replacement threads. Include changes in the handoff. Check `usage --details` for measured tokens. Stop on uncertain results and inspect before using `--fresh`.
- By default both consultations request read-only access. For a specifically authorized edit in EXECUTING, `role --write-file <existing-in-scope-file> --prompt "<current snippet and intended edit>"` lets the controller publish a staged patch. Inspect the resulting diff and verify again. Repeat `--write-file` for up to eight approved existing files. Keep the same target set for reuse. Changing access or target set requires a new binding. The controller binds the staged role to its copy. It has no general delegation authority.
- For changing references pass repeated `--sync-file` options on each call. Use only files approved for the provider. The controller sends the current text on first use, change or replacement and can reuse unchanged references on the same role thread. Avoid repeating the same material in the prompt.
- For repeated small changes, pass `--delta-sync` alongside `--sync-file` each time. Updates use the same role's last confirmed reference and require a receipt. Treat rejected answers and edits as unusable. Inspect the run before `--fresh`. Smart compaction estimates the pending message after file reuse. Compare actual token counts in `usage --details` separately from bytes saved.
- To select references locally, pass `--on-demand` and name relevant Python definitions in the task. List mandatory sources with `--sync-file` and approved optional sources with `--candidate-file`. Static imports can select other approved files. Check `sync.import_edges` and `sync.ambiguous_imports`. Omit on-demand mode and use explicit required paths when complete context is needed. Compare forecasts under `policy.benefit` with measured usage, including replacement turns. Only host usage establishes actual cache hits.
- For approved plans repeat `--auto-memory` to carry forward constraints, decisions, outstanding checks and nonsecret anchor codes. Register revisions before resuming. Keep extra manual facts in an optional approved `--memory-file` pinned per role. Preserve important conversational decisions in the plan or pinned file.
- For evolving handoffs, preview `notes --file handoff.txt` locally. Check the active facts before passing `--notes-file handoff.txt --approve-notes <reviewed-sha256>` separately for each role on first use and after appending records. Only explicitly marked lines are checked. Keep secrets out of notes.
- If the host compacted during a rejected reference update, inspect `usage --details`. Only a completed rejection marked `resync_allowed` supports repeating the unchanged request with `--resync`. Both calls consume quota. Never rely on the rejected output.
- Pass `--smart-compact` on each call to consider context pressure and the estimated cost in uncached tokens. A user-supplied `--context-budget N` is a soft limit. Use `--compact-after N` separately for fixed intervals. Check `checkpoint_verified` after smart handoff or fact revision. Inspect failed receipts before explicitly starting fresh. Compare total tokens and uncached input including `by_mode.compact`. Do not duplicate a consultation with another model call.
- Delegate `PLANNING` and `REVIEWING` to `orch-planner` (or a read-only subagent if the named agent is unavailable) and `EXECUTING` to `orch-executor` (or a scoped execution subagent).
- When supported, resume the same role's existing thread for this run after verifying its identity, permissions and model settings. Keep planner and executor separate. If an owner session is recorded, the owner must register each child that works directly in the project before work with `python3 "$ORCHCTL" delegate --brief --host <host> --session <raw-session-id>`. If you cannot identify or register the child, keep the work in the owner session and observe each phase's restrictions.
- At handoff, pass the run ID, plan location and a short summary of changes and open issues. Use `status --brief` to check the active phase and execution ID. Re-read the approved plan before editing, especially after a replan. Use full status for troubleshooting. Neither a ledger ID nor thread reuse proves a provider cache hit.
- When the host runtime exposes subagent `model` and/or `effort` parameters, pass the resolved non-`inherit` `model` and supported `effort`.
- If the active host or provider does not support runtime `model` or `effort` overrides (e.g. `supports_effort == false`), gracefully inherit the host/session setting and state explicitly which parameter was inherited or unsupported without failing the run.

## Mode Mutex & Initialization

Only one orchestration mode (`orch-loop`, `orch-boost`, `orch-swarm`,
`orch-teamwork`) may hold `.orch/active_run.json` at a time.

Initialize the run before making any workspace edits:

```bash
python3 "$ORCHCTL" init --brief \
  --mode orch-loop \
  --integrity development \
  --lock-test tests/unit/test_target.py \
  --allow-write src/module.py
```

Choose `--integrity`:
- `development`: protects existing assertions, blocks skips/hollow mocks, allows adding new tests.
- `demo`: adds checks against `DEMO_MODE` / `FAKE_PASS` / bypass flags.
- `benchmark`: enforces strict byte-level read-only locks on `locked_tests`.

## State Machine Workflow

### Phase 1: `PLANNING` (Read-Only)

- Do **not** modify implementation files or tests while `phase == "PLANNING"`.
- Inspect files, identify root causes, and draft a plan matching
  `schemas/plan.schema.json` inside the active run's `artifacts/` directory. Use the exact run ID and record each required command with its expected exit code. Include the goal, `scope`, ordered `steps`,
  `verification_commands`, `replan_conditions`, and `negative_constraints`. Optionally set `test_collection` to a read-only project command that prints JSON arrays named `tests` and `skipped`, each containing stable test IDs.
- Record the scope and transition to `EXECUTING`:

```bash
python3 "$ORCHCTL" scope --brief \
  --plan-path ".orch/runs/<run-id>/artifacts/plan.json"

python3 "$ORCHCTL" phase --brief --to EXECUTING --reason "Plan approved"
```

### Phase 2: `EXECUTING` (Scoped Execution)

- Apply changes strictly within `allowed_write_paths`.
- Keep `negative_constraints` active on every edit and command.
- Record failures or invoke verification commands as steps complete.
- Never delete, weaken, or skip assertions in `locked_tests`.

### Phase 3: `REPLAN_REQUIRED` (Five Automatic Triggers)

Do **not** brute-force past repeated errors or hidden scope assumptions.
Transition to `REPLAN_REQUIRED` whenever any of the five triggers fires (see
[references/replan-triggers.md](./references/replan-triggers.md) for thresholds
and recovery rules):

1. `consecutive_failures` — Two consecutive tool/command failures.
2. `scope_drift` — Needed edit falls outside `allowed_write_paths` or a plan assumption fails.
3. `decision_ambiguity` — Unresolved product/API trade-off not settled in the plan.
4. `integrity_violation` — Locked test tampering or high-risk guard block detected.
5. `budget_or_stall` — Execution step budget (`15`) exhausted without progress.

Trigger command:

```bash
python3 "$ORCHCTL" replan --brief \
  --trigger scope_drift \
  --reason "Fixing bug requires updating core/helper.py outside allowed_write_paths"
```

Once in `REPLAN_REQUIRED`, produce a compact `schemas/handoff.schema.json`
summary and return to read-only planning:

```bash
python3 "$ORCHCTL" phase --brief --to PLANNING --reason "Handoff submitted for replan"
```

### Phase 4: `REVIEWING` & Delivery

Before stopping or claiming completion:

1. Transition to `REVIEWING`:
   ```bash
   python3 "$ORCHCTL" phase --brief --to REVIEWING --reason "Implementation complete; verifying"
   ```
2. Run every required verification command exactly as recorded in the frozen plan:
   ```bash
   python3 "$ORCHCTL" verify --brief -- pytest tests/ -v
   ```
3. Run `python3 "$ORCHCTL" audit-tests --brief` and require a successful exit and `ok: true`.
4. Close the run cleanly:
   ```bash
   python3 "$ORCHCTL" close --brief --status COMPLETED --reason "All checks verified"
   ```

## Hard Circuit Breaker (`HALTED`)

If `counters.escalations` reaches `max_escalations` (`3`), the ledger
automatically trips the circuit breaker and sets `phase = "HALTED"`.

When `HALTED`:
- Stop all edits immediately.
- Run `python3 "$ORCHCTL" status` to print the full diagnostic report.
- Present the escalation history and blockers to the user; never clear or
  re-initialize a halted run without explicit user direction.
- Recovery from `HALTED` is **human-only**: the agent is blocked from running
  `orchctl.py unhalt` or `orchctl.py close` while halted. Ask the user to run
  `python3 "$ORCHCTL" unhalt --run-id <run-id> --confirm <run-id> --note "..."`
  in their own terminal once they have reviewed the diagnostics.
