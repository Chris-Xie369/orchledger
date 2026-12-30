# Optional local integration for OpenCode V2

For the five standalone skills, see the [installation guide](https://github.com/Chris-Xie369/orchledger/blob/main/docs/guide.md#other-clients). Use one edition per client.

Install with `python3 scripts/install.py install --host opencode --all --dest "/path/to/OrchLedger bundle"`.
For V2, point `OPENCODE_CONFIG` at the generated `opencode-v2.json` and restart
OpenCode. Keep the installed directory together. The V2 plugin uses the
sibling `orch-guard.js` to invoke the same Python checks as V1.

Use the configuration for your installed major version. If a V2 client
loads the V1 `opencode.json`, it can load the instructions and skip the
guard. A warning that the configured plugin path must be a directory
indicates this problem. Check with
`opencode debug config --standalone --print-logs` and confirm a planning
write is blocked in a disposable project.

The [V2 tool hooks](https://opencode.ai/docs/build/plugins/server) check
recognized actions before execution and report scope changes afterward.
OpenCode still applies its own permissions. Use the installed
`core/orchctl.py` for verification and closure. Tool hooks cover observed
tool calls only. Background work can outlive the post-tool check.

## Repeat the client check from the repository

Use a native CLI executable. The smoke test installs the bundle in a
temporary directory, uses a loopback model with scripted responses, and
exercises a real shell tool in a disposable Git project.

```sh
python3 tests/smoke_opencode.py /path/to/v2/bin/opencode
```

For V1, prepare the matching SDK in an empty directory with npm. Keep
both `node_modules` and `package-lock.json` for the isolated test.

```sh
npm install --prefix /path/to/test-sdk --ignore-scripts --save-exact @opencode-ai/plugin@1.19.6
python3 tests/smoke_opencode.py /path/to/v1/bin/opencode --v1-sdk /path/to/test-sdk
```
