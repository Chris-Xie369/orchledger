English | [简体中文](CHANGELOG.zh-CN.md)

# Changelog

All notable changes to OrchLedger are documented in this file.

## [Unreleased]

- Fixed missed handoffs and negated milestone requests in the optional local router. Updated the configuration and two-worker examples.

## [0.7.0] - 2026-12-30

- Install five standalone skills through native plugin managers. Removed the desktop installer, bundled runtimes and chat extension.
- Resume from project handoffs and separate passed, failed and unverified checks.
- **Breaking change**　Hooks, agents and MCP servers now require the optional local integration. Read [migration and rollback](docs/migration-0.7.0.md) before updating a managed project.

[Release checks (Chinese)](docs/release-0.7.0.zh-CN.md)

## [0.6.0] - 2026-12-30

- Claude Chat can register the local MCP service on clients without Extensions and preserve later preference changes on removal.
- Added a bilingual desktop installer with a bundled runtime, isolated trials, installation checks, updates and removal for local coding clients.
- Added platform-specific Claude Desktop chat extensions for Apple silicon and Windows x64. The original Python packages remain available for developers.
- Added safeguards for changed files, default-profile backups, rollback tests, native build checks and active task upgrades from 0.4.0 and 0.5.0.
- Desktop downloads are a preview. Publisher signing, store listing and signed-in client acceptance remain open. See the [test record](docs/release-0.6.0.zh-CN.md).

## [0.5.0] - 2026-12-30

- Use `orchledger` for plugin IDs, the Python project and new installation directories. Both project marketplaces are named `orchledger-marketplace`. Keep `orchctl`, existing tool names and each project's `.orch/` records.
- Install from GitHub or a local plugin archive in Claude Code and Codex. Add a Claude Desktop MCPB extension, a standalone skills archive and separate native Antigravity ledger and full bundles. Document desktop, web and cloud limits in the [installation guide](README.md).
- Generate Hermes shell hooks and MCP settings for the active profile. Keep separate OpenCode V1 and V2 entry points. Resolve the controller from the installed bundle when working in an external project.
- Add MCP discovery and per-request metadata for 2026-07-28 while keeping older initialization and ping support. Add `orch_version` and `orch_usage`, check arguments and avoid creating a board on a read.
- Read existing settings when new paths are absent. Stage upgrades, keep recoverable backups and support explicit migration and removal of script-managed bundles. Stop the previous writer and review hooks before resuming.
- Rehearse the v0.4.0 upgrade, verify both project marketplaces with real clients and scripted responses, and compare packaged code with the [fixed-edit Click and Packaging handoffs](docs/release-0.5.0.zh-CN.md).
- Extend type checking to all 26 core modules. Require SQLite to confirm a board message was inserted before reporting success. Map the legacy project author alias to `orchledger` for Git clients that support mailmap.

## [0.4.0] - 2026-12-23

- Archive verified Codex role threads after live tests and remove disposable checkouts. Preserve user-supplied work directories and ordinary conversations.
- Retry removal of staging and test directories when Windows releases file handles late. Check directory ownership again on each attempt and never replay a write or an archive.
- Create Windows staging directories with explicit access for the current user. Check that the sandbox can update its copy while an identically protected sibling stays unchanged.
- Add an optional release check that compares both trial records with the acceptance tests and the core modules in all three ZIP files.
- Accept native Codex patch payloads under the existing staged-file checks. Verify the four installed hooks are active during the CLI test and run the required checks before closing.
- Exercise role changes, bug fixes, host handoffs and stale delivery checks on two public source packages. Include [acceptance records](docs/release-0.4.0.zh-CN.md) and a [local archive builder](scripts/build_release.py).

- Calibrate reload cost from prior rotations of the same role and prefer smaller handoffs near the host limit. Add reviewed, append-only notes and a restricted retry on the same thread after host compaction. Include [72 cycles per project with three strategies](docs/role-marathon-0.4.0.zh-CN.md).
- Place stable content before changing ledger details on replacement. Follow static Python imports across approved references and distinguish archived sessions from missing history. Include [36 cycles on two projects with three compaction strategies](docs/role-strategies-0.4.0.zh-CN.md).
- Compare projected total tokens and cache misses for both session choices. Add on-demand Python excerpts and optional file selection. Include [20 cycles of development, changed requirements and regression fixes](docs/role-endurance-0.4.0.zh-CN.md).
- Forecast context pressure from the pending message and support opt-in file updates with `--delta-sync`, per-role reference indexes and verified receipts. Include [paired development and bug fixes on Packaging and Click, plus a long review](docs/role-delta-0.4.0.zh-CN.md).
- Compare estimated reload costs with continued uncached input, extract facts from registered plans and send unchanged references once per role thread. Include [two natural-growth comparisons](docs/role-growth-0.4.0.zh-CN.md).
- Add opt-in smart compaction, verified memory checkpoints, up to eight staged targets per executor and a [paired autonomous coding trial](docs/role-smart-0.4.0.zh-CN.md).
- Allow an explicitly selected single-file patch in execution, add optional role-local compaction from ledger checkpoints, and meter returning writable executors separately. Include a [paired 32-turn trial](docs/role-long-0.4.0.zh-CN.md).
- Add opt-in Codex `role` calls for `orch-loop` with separate planner and executor threads, automatic resume, checked fallback and explicit replacement.
- Add `usage` with per-turn counters and weighted cache coverage by role, session mode and cross-role return. Include [two redacted online trials](docs/role-reuse-0.4.0.zh-CN.md) and an offline replay test.

## [0.3.0] - 2026-12-22

- Add optional `--brief` CLI replies, refresh summaries when the plan changes and document per-role session reuse.
- Fix Codex planning denials and context delivery. Exercise the CLI on three operating systems. Provide a separate `opencode-v2.json` for OpenCode V2.
- Enforce frozen scope on integration commits and require intact locked-test snapshots. Fingerprint v3 covers write patterns under linked directories. Re-run required checks for active runs after upgrading.

### Delivery integrity and installation

- Plans can declare required verification inputs. Delivery checks now fingerprint plan-selected files even when Git ignores them.
- Final milestone approvals follow the delivery fingerprint. Reopening a final review archives the prior handoff.
- Swarm review freezes worker commits and the integration revision before verification.
- OrchLedger is the public display name. Antigravity installs the ledger by default, with the full skill bundle available as an explicit choice. The controller reports its version, build fingerprint, and install path.


### Planned delivery

- The ledger validates and freezes the plan and write scope before execution. A change to the plan requires a new planning round.
- Required test commands record the expected exit code and exact worktree fingerprint. Stop and both completion commands check the same evidence. Use `verify --adhoc -- <command>` to capture diagnostic output.
- Read-only queries preserve the execution budget. Hosts with tool call IDs record observed writes, and hosts with session IDs can distinguish the owner and delegated sessions. `AWAITING_USER` pauses the workflow.

### Breaking Changes
- **Hooks Preserve Host Permission Flow (`core/guard.py`)**: Idle workspaces and permitted `PreToolUse` calls delegate to host policy. Claude Code and Codex receive `{}`, Hermes receives `"action": "defer"`, and Antigravity receives `"decision": "allow"`. Antigravity `PostToolUse` returns `{}` and continues recording run state.
- **`close --status COMPLETED` & Human-Only `unhalt` (`core/ledger.py`, `core/orchctl.py`)**: `close_run(status="COMPLETED")` now enforces `ALLOWED_TRANSITIONS` (`REVIEWING -> COMPLETED`) and rejects `PLANNING` or `HALTED` runs. Recovering from `HALTED` requires human execution of `orchctl.py unhalt --run-id <id> --confirm <id>` in a user terminal (blocked for agents by `core/guard.py`).
- **Core-Owned `.orch/` Protection**: Direct writes to `.orch/` core files (`state.json`, `events.jsonl`, `evidence.jsonl`, `baselines/`, `active_run.json`) are blocked in all phases; agent-writable artifacts belong under `.orch/runs/<run-id>/artifacts/`.

### Security / Fixed
- **Segmented `orchctl` Exemption (`core/shellparse.py`, `core/guard.py`)**: Replaced regex prefix matching with quote-aware segment splitting so chained/redirected commands (e.g. `orchctl.py status; rm -rf src`) are blocked in read-only phases.
- **Worktree Guard & Lock Resolution (`core/ledger.py`, `core/worktree.py`, `core/guard.py`)**: `find_workspace_orch_root()` resolves linked worktrees via `git rev-parse --git-common-dir`, worker IDs are inferred from registered worktree paths, `init` creates `.orch/.gitignore`, and `parallel-lock.json` is stored under `run_dir`.
- **Non-Terminating `HALTED` Prompts**: `PreInvocation` / `UserPromptSubmit` while `HALTED` injects read-only diagnostic guidance instead of terminating user prompts.

## [0.2.4] - 2026-12-03

### Fixed
- **Prevent Cross-Client Model Pollution on Desktop / Gateway Hosts**: Removed all static disk-file reads (`~/.claude/settings.json`, `~/.codex/config.toml`, `~/.config/opencode/opencode.json`, `~/.hermes/config.json`) from `discover_host_models()` in `core/config.py`. Model discovery now reads strictly from live process environment variables (plus optional `ORCH_SUITE_MODELS`) and cleanly falls back to `Keep current` / `inherit` + custom input when models are managed remotely by a desktop app or Gateway.

## [0.2.3] - 2026-12-03

### Changed
- **Vendor-Clean Discovered Model Menus**: Removed Claude-specific slot labels (`opus`, `fable`, `sonnet`, `haiku`, `default`, `subagent`) from `discover_host_models()` and `run_config_wizard()` so neither `orch-config` nor `/orch-suite:orchestrator config` displays vendor slot tags, and deduplicated the `inherit` option when `inherit` is already active.

## [0.2.2] - 2026-12-03

### Changed
- **Host-Aware Live Model & Effort Discovery**: Updated `discover_host_models()` and `resolve_config()` in `core/config.py` (with `--host auto|claude-code|codex|opencode|hermes|antigravity|generic` on `orchctl.py config`) to detect the active host and read only that host's live configured models and supported effort levels (respecting `maxEffortLevel`, Codex `[profiles.*]`, and non-effort hosts).
- **Removed Hardcoded Agent & Vendor Model Names**: Deleted hardcoded `opus`/`sonnet`/`haiku` fallback options from `run_config_wizard()` and removed vendor/model hardcoding from `skills/orchestrator/SKILL.md`, `README.md`, and `README.zh-CN.md`; effort choices now adapt dynamically to the selected host and model.

## [0.2.1] - 2026-12-02

### Changed
- **Single-Screen 4-Tab `/orch-suite:orchestrator config` Menu**: Replaced the 2-round prompt with a single-screen 4-question flow (`Planner模型`, `Planner强度`, `Executor模型`, `Executor强度`) that saves in one Submit without a second round, auto-targeting `.orch/config.json` when present (or `~/.orch-suite/config.json` globally, overridable via `config global` / `config project`).

## [0.2.0] - 2026-12-02

### Added
- **Cross-Host Role Model & Thinking Effort Configuration (`core/config.py`, `schemas/config.schema.json`)**:
  - Added 3-tier precedence resolution: single-run command override `>` project config (`.orch/config.json`) `>` global user config (`~/.orch-suite/config.json`) `>` vendor-neutral defaults (`planner: inherit/high`, `executor: inherit/medium`).
  - Added `orchctl.py config show/set/reset/ui` subcommands and `--planner`, `--executor`, `--planner-effort`, `--executor-effort` flags on `orchctl.py init`.
  - Added `discover_host_models()` to automatically discover real configured models from Claude Code (`~/.claude/settings.json` / env) and Codex (`~/.codex/config.toml`).
  - Added zero-LLM interactive terminal configuration wizard (`orchctl.py config ui`) and optional `model_config` ledger recording in `state.json` & `orchctl.py status`.
  - Updated `/orch-suite:orchestrator config` to present symmetric, dynamically discovered Planner and Executor menus with the current saved configuration highlighted.

### Changed
- **Shortened Portable Skill Names**: Renamed skill entries to `route`, `orchestrator`, `boost`, `swarm`, and `teamwork` (removing redundant `orch-` prefixes while preserving internal ledger mode IDs).
- **Vendor-Neutral Agent Defaults**: Updated Claude Code `orch-planner` and `orch-executor` subagent defaults to `model: inherit` with `effort: high` / `medium`, and added automatic plugin-root `orchctl.py` path discovery in `skills/orchestrator/SKILL.md` for external workspaces.

### Fixed
- **Claude Code Marketplace Loading**: Inlined lifecycle hooks inside `.claude-plugin/marketplace.json` so marketplace installation cleanly loads `Skills(5)`, `Agents(2)`, and `Hooks(4)`.

## [0.1.0] - 2026-12-01

### Added
- **Monorepo & Contracts**: Root `plugin.json`, `hooks.json`, `rules/AGENTS.md`, `.agents/rules/spec-compliance.md`, `assets/logo.svg`, `pyproject.toml`, and JSON Schemas (`ledger.schema.json`, `plan.schema.json`, `handoff.schema.json`).
- **Zero-Dependency Core (`core/`, Python 3.8+ stdlib)**:
  - `ledger.py`: Atomic run ledger, `active_mode` mutex lock, 5 replan triggers, and hard circuit breakers (`max_escalations=3`, `max_challenge_rounds=3`, `max_verifier_rejections=2`).
  - `evidence.py`: Subprocess SHA-256 verification evidence recorder plus Git diff, Python AST, and snapshot anti-tampering across `development`, `demo`, and `benchmark` modes.
  - `guard.py`: Unified lifecycle hook policy engine and four-host wire adapter (`antigravity`, `claude-code`, `codex`, `hermes`).
  - `router.py`: Deterministic bilingual EN/ZH intent classifier.
  - `worktree.py`, `board.py`, `teamwork.py`, `mcp_bridge.py`, and `orchctl.py`: Static wave analyzer, `.parallel-lock.json`, protected Git Worktrees, SQLite WAL message board, four-gate milestone rotation, and stdio MCP bridge.
- **Five Portable Skills (`skills/`)**: `orch-route`, `orch-loop`, `orch-boost`, `orch-swarm`, and `orch-teamwork` with focused `references/`.
- **Four Platform Adapters (`adapters/`)**: `claude-code`, `codex`, `opencode`, and `hermes`.
- **Tooling & Tests**: `scripts/validate_all.py`, `scripts/install.py` (`install` + `doctor`), unit/hook/trigger/headless E2E suites (87 tests), and GitHub Actions CI.
