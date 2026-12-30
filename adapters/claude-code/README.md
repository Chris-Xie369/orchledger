# Claude Code Adapter (OrchLedger)

This directory adapts OrchLedger for Claude Code plugins without duplicating the shared core or skill definitions.

## Contents

- `.claude-plugin/plugin.json`: Plugin manifest (`name: "orchledger"`).
- `hooks/hooks.json`: Lifecycle hooks forwarding `PreToolUse`, `PostToolUse`, `UserPromptSubmit`, and `Stop` to `core/guard.py --host claude-code`.
- `agents/orch-planner.md`: Read-only planner & reviewer subagent (deliberately omits `hooks` and `permissionMode` in frontmatter for plugin compatibility).
- `agents/orch-executor.md`: Scoped fast-execution subagent (omits `hooks` and `permissionMode`).

## Local Verification

```bash
python3 scripts/validate_all.py
```
