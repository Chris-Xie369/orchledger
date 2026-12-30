# OrchLedger for Claude Code

Use the [Claude Code plugin manager](https://code.claude.com/docs/en/plugins/install) from a local shell.

```sh
claude plugin install orchledger --marketplace Chris-Xie369/orchledger
claude plugin list
```

Open a new local Code session or run `/reload-plugins`. Check `/plugin` for the five skills. Run `/orchledger:orchestrator` in a trusted test project. The user-scoped install is shared with local Code sessions on the same computer using the same Claude settings.

The project marketplace loads only the five skills from `plugins/orchledger`. No extra runtime is required.

For two agents, local MCP tools and four guard events, install the [optional local integration](../local/README.md) on a host with Python 3.9+ available as `python3`. Check `/hooks` and `/mcp` before relying on the integration.

For an isolated one-session alternative, generate a standalone directory with `python3 scripts/install.py install --host claude-code --dest /absolute/path/to/bundle`, then use `claude --plugin-dir /absolute/path/to/bundle`. Use one installation at a time.

Update with `claude plugin marketplace update orchledger-marketplace` followed by `claude plugin update orchledger@orchledger-marketplace`. Uninstall with `claude plugin uninstall orchledger@orchledger-marketplace --keep-data`. Remove the market separately with `claude plugin marketplace remove orchledger-marketplace` if no longer used.
