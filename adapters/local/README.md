# OrchLedger local integration

Opt in only for projects that need local checks. Review the Python 3.9+ code, hook commands and MCP permissions first. The host must find `python3`. Do not enable the standard plugin alongside this one.

Extract the local ZIP including hidden files to a permanent folder. From there use one pair of commands.

```sh
claude plugin marketplace add ./
claude plugin install orchledger@orchledger-marketplace
```

```sh
codex plugin marketplace add ./
codex plugin add orchledger@orchledger-marketplace
```

Start a fresh session and check `/hooks` and `/mcp`. Only trust reviewed commands from the installed version. Check `status --brief` through the installed controller before resuming a run. A missing guard means the host cannot enforce that check. Do a trial in a disposable project first.

Remove this plugin and its local marketplace in the client before switching editions. Keep the project's `.orch/` directory.
