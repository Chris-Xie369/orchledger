English | [简体中文](README.zh-CN.md)

# OrchLedger

Pick up the same coding task in a different assistant. Plan in Claude Code, make the change in Codex and review the results back in Claude Code. Both assistants can see the agreed files, current phase and test results in the same project. When the plan or code changes, you need fresh verification to close the task.

[Download v0.6.0](https://github.com/Chris-Xie369/orchledger/releases/tag/v0.6.0) · [SHA256SUMS](https://github.com/Chris-Xie369/orchledger/releases/download/v0.6.0/SHA256SUMS) · [Changelog](CHANGELOG.md) · [Platform references](docs/platforms-0.6.0.zh-CN.md) · [Release checks](docs/release-0.6.0.zh-CN.md)

## Desktop setup (preview)

Already have the client? Download **one file** for your system. Start with the installer. The separate extension is an option for Claude chats on versions with an Extensions menu. These downloads include the runtime. No terminal, Python installation or manual configuration is required.

| System | Desktop installer | Optional Claude chat extension |
| --- | --- | --- |
| macOS 13+, Apple silicon | [Mac installer](https://github.com/Chris-Xie369/orchledger/releases/download/v0.6.0/OrchLedger-0.6.0-macOS-arm64.zip) | [Mac extension](https://github.com/Chris-Xie369/orchledger/releases/download/v0.6.0/OrchLedger-0.6.0-macOS-arm64.mcpb) |
| Windows x64 | [Windows installer](https://github.com/Chris-Xie369/orchledger/releases/download/v0.6.0/OrchLedger-0.6.0-Windows-x64.exe) | [Windows extension](https://github.com/Chris-Xie369/orchledger/releases/download/v0.6.0/OrchLedger-0.6.0-Windows-x64.mcpb) |
| Linux x64 desktop | [Linux installer](https://github.com/Chris-Xie369/orchledger/releases/download/v0.6.0/OrchLedger-0.6.0-Linux-x64.zip) | Unavailable |

**Before downloading.** This project distributes its own preview outside the public directories. Mac builds use an ad hoc signature without Apple notarization. Windows and extension downloads lack publisher signatures. If your system or organization blocks installation, stop and keep those protections enabled. We tested the installer window on a physical Mac. Signed-in conversations remain unverified across clients. [Platform limits and sources](docs/platforms-0.6.0.zh-CN.md) · [Test coverage](docs/release-0.6.0.zh-CN.md)

### Code in ChatGPT or Claude

1. Open a **local Codex project in ChatGPT** or the **Code tab in Claude** first. Regular ChatGPT chat, web and cloud tasks cannot reach this local installation. Pause active work. If upgrading a marketplace install, remove the existing plugin and its old marketplace in the original client first. Keep project data.
2. Extract the ZIP and open **OrchLedger**. On Windows open the downloaded program directly. Choose **ChatGPT · Codex** or **Claude Code**, click **Install or update** (Windows and Linux **Install / update**), review the location and confirm. **Isolated trial** uses temporary profiles that disappear on exit and leave your regular client unchanged.
3. Click **Check**, restart the client, open a local project and find `orchledger` under **Plugins**. In Claude, also check **Plugins → On this computer**. Review permissions and hooks when prompted. Setup uses the client's plugin manager and stops if the local engine is unavailable.
4. Start a new session and ask “Call orch_version and tell me the version.” Expect **0.6.0**. This verifies the tools. Check hook approval in your client before relying on planning restrictions.

**Other coding clients** use the same installer. Restart Antigravity and check **Installed** for skills and hooks. Choose the correct OpenCode generation, 1 or 2. Hermes Agent supports macOS and Linux only. Close OpenCode or Hermes before setup backs up and updates the default profile. Custom paths, JSONC, duplicate plugins and incompatible settings can prevent installation. See the test coverage for details.

**To update or remove**, reopen the installer, choose the same client and select **Install or update** (Windows and Linux **Install / update**) or **Remove**. Setup manages its own installations and preserves project `.orch/` records. It stops if managed files or settings have changed to protect your edits.

### Check progress in a Claude chat

**Mac or Windows**. Quit Claude completely. Open the installer and choose **Claude Chat → Install or update**. Confirm the local settings backup and change. Restart Claude and look for `orchledger` under **Settings → Developer → Local MCP servers**. Ask for `orch_version`. To remove, quit Claude and use the same installer. This registers eight local tools without coding hooks.

**Choose only one method.** On Claude Desktop 19.56994.1, **Plugins → Add → Upload plugin** accepts plugins and skills. We saw no Extensions menu or prompt when opening an MCPB. If your version has **Extensions**, you can instead download the `.mcpb` on the right. **Leave it packed.** Select it under **Settings → Desktop app → Extensions → Manage → Advanced settings → Extension Developer → Install Extension…**. Start a chat, check **+ → Connectors** and ask Claude to call `orch_version`. Remove it in **Extensions**. [Claude's instructions](https://support.claude.com/en/articles/10949351-getting-started-with-local-mcp-servers-on-claude-desktop)

## Developer installation and compatibility downloads

The source and manual options below require a separate runtime. Desktop users can skip this section.

| Client | Install | What you get |
| --- | --- | --- |
| Claude Desktop Code tab or Claude Code CLI | Claude Code plugin | 5 skills, 2 agents, 4 hooks and 8 local tools |
| Local Codex in ChatGPT desktop or Codex CLI | Codex plugin | 5 skills, 4 hooks to review and 8 local tools |
| Claude Desktop chat | [Python .mcpb](https://github.com/Chris-Xie369/orchledger/releases/download/v0.6.0/OrchLedger-0.6.0-claude-desktop.mcpb) | 8 local tools without coding hooks |
| Antigravity | [Ledger](https://github.com/Chris-Xie369/orchledger/releases/download/v0.6.0/OrchLedger-0.6.0-antigravity-ledger.zip) or [full](https://github.com/Chris-Xie369/orchledger/releases/download/v0.6.0/OrchLedger-0.6.0-antigravity-full.zip) | Ledger and native hooks, plus 5 skills in the full bundle |
| OpenCode V1 / V2 or Hermes Agent | Installer in the [source archive](https://github.com/Chris-Xie369/orchledger/releases/download/v0.6.0/OrchLedger-0.6.0-source.zip) | Client configuration, instructions, tools and pre/post tool checks |
| A client that only loads Agent Skills | [Skills archive](https://github.com/Chris-Xie369/orchledger/releases/download/v0.6.0/OrchLedger-0.6.0-skills.zip) | 5 instruction sets. The full workflow needs a local controller |

A **plugin** packages features for a client. **Skills** tell an assistant how to work. **Hooks** check actions at specific points, such as before a tool runs. **MCP** is the protocol clients use to call local tools. A shared Python controller, `orchctl.py`, keeps the task record in the project's `.orch/` directory. Each client keeps its own chat history.

### Source prerequisites

The local runtime uses the Python 3.9+ standard library. Git marketplaces and worktrees also need Git. Run the commands below in a terminal. Both marketplace plugins expect `python3` on the client's PATH. On Windows with only `python`, see the manual options below. Review the source, hook commands and tool permissions before enabling them.

### Claude Desktop Code tab or Claude Code CLI

```sh
claude plugin install orchledger --marketplace "Chris-Xie369/orchledger#v0.6.0"
claude plugin list
```

Local Code sessions that share Claude settings on the same machine use the same user installation. Open a local project. Next to the prompt, select **+ → Add plugins** or **Plugins → Manage plugins** to check the plugin. In a terminal session, check `/plugin`, `/hooks` and `/mcp`. Try `/orchledger:route Does this change need a plan?` in a test project. [Official installation guide](https://code.claude.com/docs/en/plugins/install) · [Manual setup and removal](adapters/claude-code/README.md)

### Python extension for development

1. Download the `.mcpb` file above. Leave it packed. It runs `python3` on macOS and `python` on Windows.
2. Open **Settings → Desktop app → Extensions → Manage**. In older versions open **Settings → Extensions**.
3. Select **Advanced settings → Extension Developer → Install Extension…**. Select the file and review the permissions. Organization policy can restrict unsigned custom extensions.
4. Start a new chat, check **+ → Connectors** and ask Claude to call `orch_version`, then `orch_status` with the absolute project path. If there is no active task, expect `active: false`.

See [Claude's desktop extension instructions](https://support.claude.com/en/articles/10949351-getting-started-with-local-mcp-servers-on-claude-desktop).

### Local Codex in ChatGPT desktop or Codex CLI

```sh
codex plugin marketplace add Chris-Xie369/orchledger --ref v0.6.0
codex plugin add orchledger@orchledger-marketplace
codex plugin list
```

1. Use the same local host and Codex configuration as the desktop app. Reopen the local project and check **Plugins** or `/plugins` in the CLI. On desktop versions with repo marketplaces, you can also open the extracted plugin directory described below and install from the local source in **Plugins**.
2. Review all four commands and their paths under **Settings → Hooks** or `/hooks` before trusting them. Review again after updates.
3. Start a fresh session. Check `/mcp` and the five skills under `orchledger`. Ask for `orch_version` and expect `0.6.0`. This confirms the tool connection. To test hooks separately, initialize a planning run in a disposable project and check that a proposed write produces an OrchLedger read-only message.

Distribution uses the GitHub project marketplace. There is no public directory listing. ChatGPT web and cloud sessions cannot reach this computer's STDIO service directly. This release provides no public MCP endpoint. [OpenAI plugin packaging](https://developers.openai.com/plugins/build/plugins) · [Codex configuration and removal](adapters/codex/README.md)

### Other local MCP clients

Choose the STDIO transport. Set the command to `python3` and pass the absolute path of `core/mcp_bridge.py` from the extracted source as a single argument. Use `python` on Windows if needed. Confirm `orch_version` before querying a project. This path exposes tools only.

### Local packages, other clients and standalone use

- **Local plugin**. Extract [plugin.zip](https://github.com/Chris-Xie369/orchledger/releases/download/v0.6.0/OrchLedger-0.6.0-plugin.zip) into a permanent directory, including dot directories. From its root follow `INSTALL.md` to add the `./` marketplace for your client, then install `orchledger@orchledger-marketplace`. Choose one source per marketplace name.
- **Antigravity**. Extract the ledger or full package into a dedicated `orchledger` folder. Run `agy plugin validate --strict ./orchledger`, `agy plugin install ./orchledger` and `agy plugin list`. Choose the ledger package if you use built-in orchestration. The repository root contains the portable manifest. The dedicated archives include native Antigravity hooks.
- **OpenCode**. From the source root run `python3 scripts/install.py install --host opencode`. Set `OPENCODE_CONFIG` to the installed [V1](adapters/opencode/README.md) `opencode.json` or [V2](adapters/opencode-v2/README.md) `opencode-v2.json` and restart. V2 can start with the V1 file and skip the guard.
- **Hermes**. From the source root run `python3 scripts/install.py install --host hermes`. Follow the [Hermes guide](adapters/hermes/README.md) to merge entries from `config.fragment.yaml` into the active profile. Preserve existing settings, restart and review consent. Only `pre_tool_call` can block an action.
- **Skills only**. Copy all five directories to your client's skills directory. Separately run `python3 scripts/install.py install --host all` from the source root and set `ORCHCTL` to `$HOME/.orchledger/bundle/core/orchctl.py`. This prepares local files. Each client still needs its own setup.
- **Windows or manual installation**. In the source root use `python scripts/install.py install --host claude-code` or `python scripts/install.py install --host codex` to generate files for your OS. Follow the client guide above to load them. Back up your settings before merging individual entries.

## Using OrchLedger

Choose [route](skills/route/SKILL.md) to classify a task, [orchestrator](skills/orchestrator/SKILL.md) to plan and deliver, [boost](skills/boost/SKILL.md) to investigate complex problems, [swarm](skills/swarm/SKILL.md) to split parallel work or [teamwork](skills/teamwork/SKILL.md) to review milestones.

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

## Upgrade, roll back or remove a manual installation

1. Stop the previous writer. Preserve the project's `.orch/` directory. For an older marketplace installation, disable and uninstall through the original client, keep your data and remove unused old marketplaces. The commands above pin v0.6.0. To switch tags, remove the plugin and corresponding market, then install using the target tag. Remove the chat extension in **Extensions**. For a native Antigravity installation use `agy plugin uninstall orchledger`.
2. For an older script installation, preview with `python3 scripts/install.py install --host antigravity --migrate --dry-run`. Substitute your actual host. Add `--bundle full` for the full edition. Review both paths before dropping `--dry-run`. Migration requires an adjacent old standalone directory and an absent new destination. Handle custom locations, old `--host all` installs and conflicting directories separately to preserve global settings.
3. Rerun the same install command to update a script-managed directory. Use `python3 scripts/install.py uninstall --host antigravity` to remove it, retaining any custom `--dest`. Remove manually added settings. The installer moves previous files to the reported `backup`. To roll back, stop the client, move the new installation aside, restore the backup to the original path and restore corresponding settings.
4. In the original project check `version`, `status --brief` and `audit-tests`. Match the run, plan and execution IDs before resuming. Replan older runs that have no frozen plan. See the [0.4.0](docs/release-0.4.0.zh-CN.md) and [0.3.0](docs/release-0.3.0.zh-CN.md) recovery notes.

Inspect settings with `python3 "$ORCHCTL" config show` or edit with `config ui`. In descending priority, settings come from run arguments, project `.orchledger.json`, global `~/.orchledger/config.json` and defaults. The planner defaults to `inherit/high`, the executor to `inherit/medium`. If a new file is missing, the controller reads the previous file for that level. Edits and resets use the new path and preserve the older file. See [migration details](docs/plan-0.5.0.zh-CN.md).

## Longer tasks and limits

- Call `role` only when you want an additional model request. It uses Codex quota and defaults to read-only. Planning and review use one conversation, execution uses another. Changing phase alone makes no model request. `close` leaves ordinary conversations in place. Send only approved plans and files. [Session reuse, scoped writes, compaction and usage](docs/roles.md)
- Hooks cover actions the client reports. Shell command recognition has limits. The host remains responsible for permissions and isolation. Without an active run, normal client permissions apply. At closure the controller checks the frozen plan, locked tests and verification evidence.
- If tools are missing, check the selected client and, for source installs, its Python path, local host and duplicate installations, then open a fresh session. If there is no progress to display, check the absolute project path. If tools work but writes go through, check hook approval and the current phase.
- Run `python3 scripts/install.py doctor` in the source directory to check the environment and simulated events. Also check activation in the real client. See the [development plan](docs/plan-0.6.0.zh-CN.md) and [repeatable release checks](docs/release-0.6.0.zh-CN.md).
