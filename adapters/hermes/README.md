# Optional local integration for Hermes Agent

For the five standalone skills, see the [installation guide](https://github.com/Chris-Xie369/orchledger/blob/main/docs/guide.md#other-clients). Use one edition per client.

Run from the source checkout with Python 3.9+ and Git on PATH.

```sh
python3 scripts/install.py install --host hermes --dest "$HOME/.hermes/plugins/orchledger"
```

Open `config.fragment.yaml` at the reported destination. Review the two commands, server path and skill folder. Merge entries under `hooks`, `mcp_servers` and `skills.external_dirs` in the active Hermes profile's `config.yaml`. Preserve existing entries and avoid duplicate keys. Restart Hermes, review the hook consent prompt and confirm the tools appear. The generated `config.json` describes installed paths for other integrations. Hermes reads the YAML settings. This uses [shell hooks](https://github.com/NousResearch/hermes-agent/blob/main/apps/docs/content/en/user-guide/features/hooks.md), [external skills](https://github.com/NousResearch/hermes-agent/blob/main/apps/docs/content/en/user-guide/features/skills.md) and [MCP](https://github.com/NousResearch/hermes-agent/blob/main/apps/docs/content/en/user-guide/features/mcp.md).

Only `pre_tool_call` can block a tool. It uses `fail_closed`. The post hook records effects after execution. Use the installed controller to verify and close a run. In a disposable project, check that an ordinary read works and the guard rejects a proposed write during planning. For the repeatable host test, run `tests/smoke_hermes.py` with the Python interpreter from a Hermes v1.1.2 checkout with its frozen dependencies. It uses the host parser and subprocess runner with fixture inputs.

To upgrade, stop Hermes, reinstall at the same path and compare the generated fragment with the profile. To remove, take out only those entries you added, then run `python3 scripts/install.py uninstall --host hermes` with the same destination. Restart Hermes. The script keeps a backup outside the plugin folder.
