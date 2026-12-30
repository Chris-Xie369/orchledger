English | [简体中文](README.zh-CN.md)

# OrchLedger

A cross-host agent delivery ledger for plans, verification evidence, and review decisions. It uses the Python 3.9+ standard library and supports Antigravity, Claude Code, Codex CLI, OpenCode, and Hermes. The full bundle includes five orchestration skills.

[Download v0.4.0 and SHA256SUMS](https://github.com/Chris-Xie369/orchledger/releases/tag/v0.4.0) · [Changelog](CHANGELOG.md)

## Architecture

1. **Portable Skill Layer (`skills/`)**: Five composable skills strictly conforming to the 6 portable `agentskills.io` YAML frontmatter fields (`<= 500` lines each).
2. **Deterministic Core (`core/`)**: Pure Python 3.9+ standard-library modules (zero third-party runtime dependencies) governing run mutex locks, ledger counters, hard circuit breakers, AST/diff test anti-tampering, SQLite WAL message boards, Git Worktree wave isolation, four-gate milestone auditing, and four-host hook wire protocols.
3. **Platform Adapters (`adapters/` & root `plugin.json`/`hooks.json`)**: Thin native mappings for Antigravity, Claude Code, Codex CLI, OpenCode, and Hermes-Agent.

## Skills

| Skill | Role | Core Guarantees |
| :--- | :--- | :--- |
| [`route`](skills/route/SKILL.md) | Bilingual intent router | Routes prompts to `direct`, `orch-loop`, `orch-boost`, `orch-swarm`, or `orch-teamwork` (`core/router.py`). |
| [`orchestrator`](skills/orchestrator/SKILL.md) | Dual-role planning & execution loop | Read-only `PLANNING`, scoped `EXECUTING`, 5 automatic replan triggers, `max_escalations = 3` circuit breaker. |
| [`boost`](skills/boost/SKILL.md) | Vertical adversarial pipeline | `DeepInvestigator` / `DeepCoder` tracks, baseline locks, red-team rounds capped at `max_challenge_rounds = 3`. |
| [`swarm`](skills/swarm/SKILL.md) | Horizontal shared-board parallelism | Non-coding commander, static import Wave 0/1 split, `.parallel-lock.json`, Git Worktrees, SQLite WAL board, `@verifier` (`max_verifier_rejections = 2`) & `@monitor`. |
| [`teamwork`](skills/teamwork/SKILL.md) | Long-horizon milestone delivery | Immutable `scope_lock.json`, four independent audit gates, `development`/`demo`/`benchmark` integrity tiers, compact handoffs. |

## Quickstart

### Install

Use Antigravity's built-in Orchestrator, `/boost`, `/swarm`, and `/teamwork` for native orchestration. To record cross-host delivery evidence, install the ledger bundle with its CLI, plan schema, and hooks. The hooks enforce delivery checks once a workspace run is active.

```bash
python3 scripts/install.py install --host antigravity
python3 scripts/install.py install --host antigravity --bundle full
```

The first command installs the ledger. The second explicitly selects the full skill bundle. Exit Antigravity before switching an existing installation. The installer moves the prior bundle to the reported `backup` path. To roll back, exit Antigravity, move the current bundle outside the plugin directory, and move `backup` back to the reported `dest`. Restart the client to load that bundle. Run records live under each project's `.orch/`.

Claude Code users can install from the project marketplace or use the installer. For other hosts, select the matching `--host`.

```text
/plugin install orchledger --marketplace Chris-Xie369/orchledger
```

```bash
python3 scripts/install.py install --host claude-code --all --dest /path/to/claude-plugin
python3 scripts/install.py install --host codex --all --dest /path/to/codex-orch
python3 scripts/install.py install --host opencode --all --dest /path/to/opencode-orch
python3 scripts/install.py install --host hermes --all --dest /path/to/hermes-orch
```

After installation, [activate and review the Codex hooks](adapters/codex/README.md). Set OpenCode’s `OPENCODE_CONFIG` to the installed [V1](adapters/opencode/README.md) `opencode.json` or [V2](adapters/opencode-v2/README.md) `opencode-v2.json`. V2 may start without the guard if given the V1 configuration.

### Health Check (`doctor`)

```bash
python3 scripts/install.py doctor
```

### Complete a task from an external project

From your project root, point `ORCHCTL` to the absolute path of the installed controller. This example assumes your project uses pytest and already has `tests/unit/test_target.py` and `src/target.py`. Adapt the two paths to your project and confirm the plan before switching to execution.

```bash
ORCHCTL="/path/to/plugin-dir/core/orchctl.py"
python3 "$ORCHCTL" init --mode orch-loop --lock-test tests/unit/test_target.py --allow-write src/target.py
```

Save the following as `plan.json` in your project root for this terminal walkthrough. Replace `<run-id>` with the ID from `init`, set the current timestamp, and adapt the plan to your task.

```json
{
  "schema_version": "1.0.0",
  "plan_id": "fix-target",
  "run_id": "<run-id>",
  "goal": "Fix target behavior",
  "created_at": "2026-12-05T00:00:00Z",
  "scope": {
    "allowed_files": ["src/target.py"],
    "forbidden_files": [],
    "locked_tests": ["tests/unit/test_target.py"]
  },
  "steps": [
    {"id": "1", "title": "Fix target", "files": ["src/target.py"], "changes": "Fix the reported defect", "verification": "Run pytest"}
  ],
  "verification_commands": [
    {"command": "python3 -m pytest tests/ -v", "expected_exit_code": 0, "required": true}
  ],
  "replan_conditions": [],
  "negative_constraints": []
}
```

```bash
python3 "$ORCHCTL" scope --plan-path plan.json
python3 "$ORCHCTL" phase --to EXECUTING --reason "Plan approved"
```

Apply the planned change to `src/target.py`.

```bash
python3 "$ORCHCTL" phase --to REVIEWING --reason "Implementation ready for review"
python3 "$ORCHCTL" verify -- python3 -m pytest tests/ -v
python3 "$ORCHCTL" audit-tests
```

Close only after verification and the locked-test audit succeed.

```bash
python3 "$ORCHCTL" close --status COMPLETED --reason "Verified"
```

Use `python3 "$ORCHCTL" config show` or `python3 "$ORCHCTL" config ui` to inspect or change model settings.

In chat, `/orchledger:orchestrator` also supports `config` inspection/updates (`config`, `config set ...`, `config reset`) using your active host's live discovered models and per-run overrides (e.g. `/orchledger:orchestrator <planner-model>:high <executor-model>:low <task>`). Defaults are vendor-neutral (`planner: inherit/high`, `executor: inherit/medium`) with 3-tier precedence (`override > .orchledger.json > ~/.orchledger/config.json > defaults`).

During execution, change the scope through a replan. If the plan or code changes after verification, run the required checks again. For an older in-progress run without a frozen plan, replan and register its plan before verifying. Use `verify --adhoc -- <command>` for diagnostic evidence.

Existing project settings in `.orch/config.json` remain readable when the shared config is absent.

Add `verification_inputs` to the plan for local configuration or fixtures used by verification. Workspace-relative files, directories, and glob patterns must match, and directories are collected recursively. The fingerprint also includes files in the plan's write scope, including Git-ignored files. Run `python3 "$ORCHCTL" version` to identify the version, build fingerprint, and actual installation path.

## Upgrading to 0.4.0

Keep the project’s `.orch/` directory. Stop the old writer, install the new bundle separately and check `version`, `status --brief` and `audit-tests` before continuing. Check the run, plan and execution identifiers on both hosts. Re-run required checks after inputs change. A host switch shares the ledger. Model sessions stay with their provider.

Only the live **test drivers** archive their own Codex role threads. They verify the run, workspace, role and last turn. One-shot trials clean up their own temporary checkouts. Directories you supply to multi-step trials remain available. Ordinary `close` leaves conversations alone. See [release checks and recovery](docs/release-0.4.0.zh-CN.md) and [the test driver](tests/live_handoff.py).

## Reuse Codex role sessions

In an active `orch-loop`, run these commands from the project root. Each `role` call uses model quota. Changing phase alone makes no model request.

```bash
python3 "$ORCHCTL" role --context-file src/target.py --prompt "Suggest the next step for the current phase."
python3 "$ORCHCTL" usage --details
```

The controller selects the planner for planning, replanning and review, and the executor for execution. Each role resumes its own run-local thread. The default is read-only. During execution, repeat `--write-file` to authorize edits to up to eight existing files in the frozen scope. Inspect the diff and verify before closing. Changing permissions or the set of targets requires an explicit new thread.

Opt in per call with `--smart-compact` to compare total tokens and uncached input for the next few calls with and without rotation. Recent reloads of the same role inform the estimate. A rotation for savings needs at least 5% projected savings on both measures. Near the host window limit, preserving space takes priority and the controller can rotate early when the replacement is smaller. Use `--context-budget N` for a soft limit or `--compact-after N` alone for a fixed schedule. See the [72-cycle comparison across two projects](docs/role-marathon-0.4.0.zh-CN.md).

For changing decisions and pending checks, preview `notes --file handoff.txt` locally. After review, pass `--notes-file handoff.txt --approve-notes <reviewed-sha256>` for each role on first use and after appending records. The controller flags missing or stale marked lines before dispatch. Unmarked conversation can still be lost. See [handoff notes](adapters/codex/README.md#reviewing-changes-before-handoff).

With `--on-demand`, name Python definitions in the prompt to load them and their dependencies. Use `--sync-file` for required files with full-text fallback. Approve optional files with `--candidate-file`. They can be included by path, symbol or a chain of static imports from selected code. See the [36-cycle comparison of three compaction strategies](docs/role-strategies-0.4.0.zh-CN.md) and the [earlier 20-cycle trial](docs/role-endurance-0.4.0.zh-CN.md).

For small edits across repeated calls, add `--delta-sync` with one or more `--sync-file path` options. A role can receive verified updates against its own last confirmed reference. Full text is sent when the base is unavailable or the update would save too little. Smart compaction estimates space from the pending message after file reuse. See the [cross-project coding, bug fix and long review trials](docs/role-delta-0.4.0.zh-CN.md).

Repeat `--auto-memory` per role to derive requirements, decisions, pending checks and anchor codes from an approved registered plan. Details mentioned only in conversation can disappear when the thread changes. Pin extra facts with `--memory-file facts.json` for each role. Repeat `--sync-file path` for current references. An unchanged file from the previous confirmed turn of this thread needs only a short reference. Use only material approved for the provider. Check `usage --details` for decisions, file reuse, receipts and token counters. See [Codex setup and recovery](adapters/codex/README.md#role-consultations) and [paired long-task trials](docs/role-growth-0.4.0.zh-CN.md).

## Upgrading to 0.3.0

- Re-run required verification for active runs using the older fingerprint. For Swarm already in review, return to `EXECUTING`, check the integration diff and enter `REVIEWING` again. Reopen stale final Teamwork reviews and repeat the gates and handoff. Completed receipts remain readable.
- Restore the original locked-test snapshots if they are damaged or missing. The ledger now blocks delivery until it can verify them.
- Use `status --brief` or `verify --brief -- <command>` to reduce context. Place the flag after the subcommand. Successful replies include key fields. Stored evidence, failure diagnostics and default output stay intact.

## Threat Model & Guarantees

OrchLedger is a **deterministic drift-prevention guardrail** for honest-but-fallible agents (including shortcutting around failing tests); it is **not a security sandbox** — OS/filesystem isolation belongs to the host runtime.

- **Enforced in core**: mode mutex locks, `.orch/` core-owned state integrity (`state.json`, `events.jsonl`, `evidence.jsonl`, `baselines/`), locked-test anti-tampering, `close COMPLETED` / `unhalt` state-machine preconditions, and segmented `orchctl` exemption checks.
- **Best-effort pre-tool**: shell mutation heuristics before execution. When no run is active or a `PreToolUse` check passes, the guard **defers** to the host's built-in permission flow instead of auto-approving (`{}` on Claude Code and Codex, `"allow"` on Antigravity `PreToolUse`). Antigravity uses `"auto_approve"` for automatic approval and expects `{}` from `PostToolUse`.
- **Prompted**: negative constraints and context reminders injected on prompt submission.

## Verification & Compliance

```bash
pytest tests/unit/ tests/hooks/ tests/triggers/ tests/e2e/ tests/adversarial/ -v
python3 scripts/validate_all.py
python3 scripts/install.py doctor
agy plugin validate --strict .
```
