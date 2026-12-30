English | [简体中文](guide.zh-CN.md)

# OrchLedger setup and technical guide

[Back to overview](../README.md) · [Documentation index](README.md)

[Migration and rollback](migration-0.7.0.md) · [SHA256SUMS](https://github.com/Chris-Xie369/orchledger/releases/download/v0.7.0/SHA256SUMS)

## Five standalone skills

### ChatGPT web

Download [plugin.zip](https://github.com/Chris-Xie369/orchledger/releases/download/v0.7.0/OrchLedger-0.7.0-plugin.zip) without extracting it. Open [Plugins](https://chatgpt.com/plugins), choose **Add** and the ZIP upload option, select the file and add the plugin. Check for OrchLedger, version 0.7.0 and five skills. Choose **Connect → Try in chat** or mention `@OrchLedger` in a new conversation.

If the upload option is missing, check [account and workspace limits](https://help.openai.com/en/articles/20001256-plugins-in-chatgpt). Personal copies do not update automatically. Disconnect from the **More** menu before deleting your own copy. If chat cannot access your project, paste a handoff summary with sensitive details removed.

### Skill folders

For clients that accept skill folders, extract [skills.zip](https://github.com/Chris-Xie369/orchledger/releases/download/v0.7.0/OrchLedger-0.7.0-skills.zip) and import the five folders. Git sources may require Git. Choose one source per client.

### Claude Code

See the [desktop steps](../README.md#install) or enter `/plugin install orchledger --marketplace Chris-Xie369/orchledger` in Claude Code. To pin a release, use the terminal commands below.

```sh
claude plugin marketplace add Chris-Xie369/orchledger#v0.7.0
claude plugin install orchledger@orchledger-marketplace
```

Remove　`claude plugin uninstall orchledger@orchledger-marketplace --keep-data` → `claude plugin marketplace remove orchledger-marketplace`

### Codex

```sh
codex plugin marketplace add Chris-Xie369/orchledger --ref v0.7.0
codex plugin add orchledger@orchledger-marketplace
```

Remove　`codex plugin remove orchledger@orchledger-marketplace` → `codex plugin marketplace remove orchledger-marketplace`

### Other clients

| Client | Install | Remove |
| --- | --- | --- |
| Hermes Agent | `hermes plugins install Chris-Xie369/orchledger/plugins/orchledger --enable` | `hermes plugins remove orchledger` |
| OpenCode V2 | `opencode plugin add github:Chris-Xie369/orchledger#v0.7.0` | `opencode plugin remove github:Chris-Xie369/orchledger#v0.7.0` |
| Gemini CLI | `gemini extensions install https://github.com/Chris-Xie369/orchledger --ref v0.7.0` | `gemini extensions uninstall orchledger` |
| Copilot CLI | `copilot plugin marketplace add Chris-Xie369/orchledger` → `copilot plugin install orchledger@orchledger-marketplace` | `copilot plugin uninstall orchledger` |
| Pi | `pi install git:github.com/Chris-Xie369/orchledger@v0.7.0` | `pi remove git:github.com/Chris-Xie369/orchledger@v0.7.0` |
| Grok Build | `grok plugin install Chris-Xie369/orchledger@v0.7.0 --trust` | `grok plugin uninstall orchledger` |
| Kimi Code | `/plugins install https://github.com/Chris-Xie369/orchledger/releases/tag/v0.7.0` | `/plugins remove orchledger` |
| Muse Code | `muse plugins marketplace add orchledger-marketplace https://github.com/Chris-Xie369/orchledger.git` → `muse plugins install orchledger@orchledger-marketplace` | `muse plugins remove orchledger` → `muse plugins marketplace remove orchledger-marketplace` |
| Factory Droid | `droid plugin marketplace add https://github.com/Chris-Xie369/orchledger` → `droid plugin install orchledger@orchledger` | `droid plugin uninstall orchledger@orchledger` → `droid plugin marketplace remove orchledger` |
| Qwen Code | `qwen extensions install https://github.com/Chris-Xie369/orchledger/releases/download/v0.7.0/OrchLedger-0.7.0-plugin.zip` | `qwen extensions uninstall orchledger` |
| Antigravity | `agy plugin install ./orchledger` | `agy plugin uninstall orchledger` |

- **Kimi Code**　Enter the command in the chat box. The release link includes the required `kimi.plugin.json`. The ChatGPT plugin ZIP lacks this file. Kimi keeps downloaded files after removal.
- **Grok Build**　Review the source before using `--trust`.
- **Antigravity**　Extract [antigravity.zip](https://github.com/Chris-Xie369/orchledger/releases/download/v0.7.0/OrchLedger-0.7.0-antigravity.zip) into `orchledger` first.
- **OpenCode V1**　Load `index.js` from [source.zip](https://github.com/Chris-Xie369/orchledger/releases/download/v0.7.0/OrchLedger-0.7.0-source.zip). Extract the entire archive and keep its directory structure.

Unpinned Git sources follow the default branch. Remove the old plugin and its project marketplace before changing tags. Restart the client after updating.

Qwen Code also supports project marketplaces. Add a source with `qwen extensions sources add Chris-Xie369/orchledger` and remove it with `qwen extensions sources remove orchledger-marketplace`. Adding a source makes the plugin discoverable. Install a single copy.

## Local integration

Optional. Extract [local.zip](https://github.com/Chris-Xie369/orchledger/releases/download/v0.7.0/OrchLedger-0.7.0-local.zip) including hidden files to a permanent folder. Follow the [instructions](../adapters/local/README.md) for Claude Code or Codex. Requires Python 3.9+ as `python3`. Review four hooks and eight MCP tools. Confirm planning blocks writes in a test project first. For Antigravity use [antigravity-full.zip](https://github.com/Chris-Xie369/orchledger/releases/download/v0.7.0/OrchLedger-0.7.0-antigravity-full.zip) or [antigravity-ledger.zip](https://github.com/Chris-Xie369/orchledger/releases/download/v0.7.0/OrchLedger-0.7.0-antigravity-ledger.zip) without skills.

Other local integrations　[OpenCode V1](../adapters/opencode/README.md) · [V2](../adapters/opencode-v2/README.md) · [Hermes](../adapters/hermes/README.md) · [Role sessions and model usage](roles.md)

MCP exposes `orch_version`, `orch_usage`, `orch_route`, `orch_status`, `orch_audit_tests`, `orch_worktree_analyze`, `orch_board_read` and `orch_board_post`. Supply the absolute project root as `workspace` for project queries. Posting writes to the selected SQLite board. Reading can create SQLite sidecar files. Limit access to trusted clients and directories. Use the controller to register plans, run tests, call models and close tasks.

## Complete a task from an external project

From your project root, point `ORCHCTL` to the absolute path of the installed controller. This example assumes your project uses pytest and already has `tests/unit/test_target.py` and `src/target.py`. Adapt the two paths to your project and confirm the plan before switching to execution.

```bash
ORCHCTL="/path/to/installed/orchledger/core/orchctl.py"
python3 "$ORCHCTL" version
python3 "$ORCHCTL" init --mode orch-loop --lock-test tests/unit/test_target.py --allow-write src/target.py
```

Save the following as `plan.json` in your project root for this terminal walkthrough. Replace `<run-id>` with the ID from `init`, set the current timestamp, and adapt the plan to your task.

```json
{
  "schema_version": "1.0.0",
  "plan_id": "fix-target",
  "run_id": "<run-id>",
  "goal": "Fix target behavior",
  "created_at": "2026-12-30T00:00:00Z",
  "scope": {
    "allowed_files": ["src/target.py"],
    "forbidden_files": [],
    "locked_tests": ["tests/unit/test_target.py"]
  },
  "steps": [
    {"id": "1", "title": "Fix target", "files": ["src/target.py"], "changes": "Fix the reported defect", "verification": "Run pytest"}
  ],
  "verification_commands": [
    {"command": "python3 -m pytest tests/ -v", "expected_exit_code": 0, "required": true}
  ],
  "replan_conditions": [],
  "negative_constraints": []
}
```

```bash
python3 "$ORCHCTL" scope --plan-path plan.json
python3 "$ORCHCTL" phase --to EXECUTING --reason "Plan approved"
```

Apply the planned change to `src/target.py`.

```bash
python3 "$ORCHCTL" phase --to REVIEWING --reason "Implementation ready for review"
python3 "$ORCHCTL" verify -- python3 -m pytest tests/ -v
python3 "$ORCHCTL" audit-tests
```

Close only after verification and the locked-test audit succeed.

```bash
python3 "$ORCHCTL" close --status COMPLETED --reason "Verified"
```

Replan before changing scope. Repeat required checks when the plan, source or verification inputs change. Use `verify --adhoc -- <command>` for diagnostics. Include any local configuration, fixtures, directories or globs needed for verification under `verification_inputs`. All entries must match. Fingerprints include files in the plan's write scope even if Git ignores them.
