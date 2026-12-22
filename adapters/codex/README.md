# OpenAI Codex CLI Adapter (OrchLedger)

This directory provides Codex CLI profile templates, hook mappings, and workspace instructions backed by `core/guard.py --host codex`.

## Contents

- `config.toml`: Defines `orch-planner` (`read-only`, high reasoning) and `orch-executor` (`workspace-write`, medium reasoning) profiles.
- `hooks.json`: Maps `PreToolUse`, `PostToolUse`, `UserPromptSubmit`, and `Stop` to `core/guard.py --host codex`.
- `AGENTS.md`: Workspace instruction bridge referencing `skills/orchestrator/SKILL.md` and `core/orchctl.py`.

## Activate the generated hooks

Run `python3 scripts/install.py install --host codex --all --dest "/path/to/OrchLedger bundle"`.
This stages a bundle. Codex will not automatically discover an arbitrary
bundle directory. Merge the generated hook entries into `$CODEX_HOME/hooks.json`
without replacing existing hooks. Keep their absolute guard paths intact.
Restart Codex, review the commands in `/hooks` and trust the entries you
recognize. See the [Codex hook reference](https://developers.openai.com/codex/hooks/).
Keep your own project instructions and permissions when adopting the templates.

To verify activation, initialize an isolated planning run in a disposable
project. The guard should reject a proposed write with a planning-phase reason.
An operating-system denial alone does not confirm hook activation.

CI runs `python scripts/smoke_codex.py` on clean runners with Codex CLI 0.177.4.
It uses a temporary home and a scripted loopback endpoint, and trusts enabled
hooks for **that invocation only**. Run it only on a clean machine where all
system hooks have already been reviewed. The test sets effort explicitly and
checks two resumed threads. It does not measure a provider's cache or charges.
