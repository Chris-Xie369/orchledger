# Specification Compliance Rules (OrchLedger)

All contributions and generated artifacts in this repository MUST obey these non-negotiable constraints:

1. **Vendor-Neutral Naming**:
   - Plugin `name` and `displayName` in `plugin.json` and adapter manifests MUST NOT start with `Antigravity`, `Gemini`, `Claude`, or `Cursor` (case-insensitive).
2. **Portable `SKILL.md` Frontmatter**:
   - `skills/*/SKILL.md` YAML frontmatter MUST ONLY contain the 6 portable `agentskills.io` fields: `name`, `description`, `license`, `compatibility`, `metadata`, `allowed-tools`.
   - No host-specific private fields in `SKILL.md` frontmatter.
   - `SKILL.md` body MUST NOT exceed 500 lines.
3. **Zero Third-Party Dependencies in `core/` & `scripts/validate_all.py`**:
   - `core/*.py` and `scripts/validate_all.py` MUST use ONLY the Python 3.9+ standard library.
   - Keep full Python 3.9+ syntax compatibility (no `match`/`case`, no unguarded Python 3.10+ `X | Y` union type expressions at runtime; use `from __future__ import annotations` and `typing`).
4. **Adapter Guardrails**:
   - Claude Code subagent markdown files (`adapters/claude-code/agents/*.md`) MUST NOT include `hooks` or `permissionMode` in YAML frontmatter.
   - Antigravity uses `{"decision":"allow"}` for a neutral PreToolUse or Stop and `{}` for a neutral PostToolUse or PreInvocation. Preserve the host permission flow. Verify actual responses with the protocol probes.
5. **Plugin Layout Compliance**:
   - Keep the portable Agent Plugins manifest at the root, Claude Code metadata under `.claude-plugin/` and rules under `rules/AGENTS.md`. Generate both native Antigravity archives separately and run `agy plugin validate --strict` on each. Run `python3 scripts/gen_manifests.py --check` before release.
