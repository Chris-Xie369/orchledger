# OpenCode Adapter Instructions (OrchLedger)

Run commands from the user's project root. Set `ORCHCTL` to the absolute path of
`core/orchctl.py` in the trusted OrchLedger installation. Resolve `skills/` and
`schemas/` from that installation. Check `python3 "$ORCHCTL" version` first.
If the controller is unavailable, stop and report the missing installation.

1. Use `python3 "$ORCHCTL" route --prompt "<task>"` or follow `skills/route/SKILL.md` to select the orchestration mode.
2. Manage active runs via `python3 "$ORCHCTL"` (`init`, `phase`, `replan`, `challenge`, `verifier-reject`, `verify`, `board`, `worktree`, `close`).
3. Use the `orchledger` local MCP server when querying status, test audits, static wave dependencies, or the SQLite WAL board.
4. Respect read-only planning gates, `.parallel-lock.json` write scopes, and hard circuit breakers (`HALTED`).
