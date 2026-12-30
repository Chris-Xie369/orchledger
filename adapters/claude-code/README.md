# OrchLedger for Claude Code

Use the [Claude Code plugin manager](https://code.claude.com/docs/en/plugins/install) from a local shell.

```sh
claude plugin install orchledger --marketplace Chris-Xie369/orchledger
claude plugin list
```

Open a new local Code session or run `/reload-plugins`. Check `/plugin`, `/hooks` and `/mcp`. Run `/orchledger:orchestrator` in a trusted test project. The user-scoped install is shared with local Code sessions on the same computer using the same Claude settings.

The marketplace entry uses the repository's `.claude-plugin/plugin.json`. It loads two agents, five skills, the local MCP bridge and four guard events. Python 3.9+ must be available as `python3` on the host PATH. A separate Claude Desktop chat extension offers MCP tools only.

For an isolated one-session alternative, generate a standalone directory with `python3 scripts/install.py install --host claude-code --dest /absolute/path/to/bundle`, then use `claude --plugin-dir /absolute/path/to/bundle`. Use one installation at a time.

Update with `claude plugin marketplace update orchledger-marketplace` followed by `claude plugin update orchledger@orchledger-marketplace`. Uninstall with `claude plugin uninstall orchledger@orchledger-marketplace --keep-data`. Remove the market separately with `claude plugin marketplace remove orchledger-marketplace` if no longer used.
