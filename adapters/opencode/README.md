# Optional local integration for OpenCode V1

For the five standalone skills, see the [installation guide](https://github.com/Chris-Xie369/orchledger/blob/main/docs/guide.md#other-clients). Use one edition per client.

**Choose the config for your client.** The installed bundle contains
`opencode.json` for V1 and `opencode-v2.json` for V2. A V2 client using the
V1 file can start without the guard. Follow the [V2 instructions](../opencode-v2/README.md)
when using V2. In the installed bundle, see `plugins/orch-guard-v2/README.md`.

The OpenCode V1 adapter provides the orchestration instructions, planner and
executor definitions, a local MCP server, and pre- and post-tool checks. The
tool checks call the same Python policy as the other hosts.

Install the bundle with `python3 scripts/install.py install --host opencode --all --dest "/path/to/OrchLedger bundle"`.
Merge the generated `opencode.json` entries into your OpenCode configuration,
or point `OPENCODE_CONFIG` at that file for the current shell. Restart OpenCode
after changing the configuration. Set `ORCHLEDGER_PYTHON` to an absolute Python
path when the default `python3` or Windows `python` is unavailable.

The adapter delegates successful checks to OpenCode's permission settings.
It can reject a recognized write before execution and report a scope change
afterward. Use `orchctl close` for delivery. The OpenCode adapter currently
implements tool hooks for V1, including the named server entrypoint supported
by OpenCode 1.19.6.

MCP exposes version, usage, route, status, locked-test audit, dependency analysis and the
shared board. Lifecycle commands such as scope, verify and close use the
installed CLI. See [OpenCode plugin migration documentation](https://opencode.ai/docs/build/plugins/migrate-v1).
