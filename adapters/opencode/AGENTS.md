# OpenCode Adapter Instructions (OrchLedger)

1. Use `python3 core/orchctl.py route --prompt "<task>"` or follow `skills/route/SKILL.md` to select the orchestration mode.
2. Manage active runs via `python3 core/orchctl.py` (`init`, `phase`, `replan`, `challenge`, `verifier-reject`, `verify`, `board`, `worktree`, `close`).
3. Use the `orchledger` local MCP server (`python3 core/mcp_bridge.py`) when querying status, test audits, static wave dependencies, or the SQLite WAL board.
4. Respect read-only planning gates, `.parallel-lock.json` write scopes, and hard circuit breakers (`HALTED`).
