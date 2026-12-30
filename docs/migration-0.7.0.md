# OrchLedger 0.7 upgrade notice · 升级前请读

**0.7 changes the default marketplace plugin to five standalone skills.** Updating a checkout that follows the default branch can remove the old write guards, local tools and automatic checks. If you rely on them, pause updates and finish or pause the active run with the old installation first. Preserve the project directory and `.orch/`. Save the run ID, phase, plan digest, execution ID and last verification. Stop other writers before switching.

**0.7 起，项目市场默认提供五个独立技能。** 跟随主分支更新会移除原先的写入限制、本地工具和自动检查。依赖这些功能时，先暂停更新，用原版完成或暂停当前任务。保留项目目录和 `.orch/`，记下任务编号、阶段、计划摘要、执行编号和最近的验证记录。换客户端前暂停其他写入者。

| Previous source · 原来源 | Safe switch · 切换方法 |
| --- | --- |
| Git marketplace · 仓库市场 | Disable automatic updates. Remove the plugin and project marketplace in that client. To keep the old integration, use the same release tag as before. 暂停自动更新。在原客户端移除插件和项目市场。要保留旧能力，请固定原标签。 |
| 0.6 desktop preview · 桌面预览版 | In the [original preview](https://github.com/Chris-Xie369/orchledger/releases/tag/v0.6.0), select the same client and **Uninstall**. Verify absence before adding a new source. 打开原程序，选原客户端并点「卸载」。检查已移除后再加新来源。 |
| Manual integration · 手动配置 | Keep your original backup. Disable the exact old entry before installing a replacement. 保留原备份，先停用原条目再安装。 |

## Keep or restore the old market · 保留或恢复旧市场

Choose one client. Replace `v0.5.0` with `v0.6.0` for the preview. Both require the original prerequisites. Do not add two sources with the same ID.

下列命令任选一组。预览版改用 `v0.6.0`，仍需满足旧版运行条件。不要同时启用同名来源。

```sh
claude plugin marketplace add Chris-Xie369/orchledger#v0.5.0
claude plugin install orchledger@orchledger-marketplace
```

```sh
codex plugin marketplace add Chris-Xie369/orchledger --ref v0.5.0
codex plugin add orchledger@orchledger-marketplace
```

## If removal stops · 卸载受阻

Keep any backup under `~/.orchledger/desktop/` private. Leave changed files in place. Compare the current settings with the backup and restore only entries that still point to the old installation. If ownership is unclear, stop. Never turn off system protections.

妥善保管 `~/.orchledger/desktop/` 下的备份。遇到冲突先保留现场，对照备份只恢复仍指向原安装目录的条目。来源不明就停止，不要关闭系统保护。

- Claude Code / Codex — remove `orchledger@orchledger-marketplace` and the matching project market. 移除该插件和对应的项目市场。
- Claude Chat — remove only the matching extension or `mcpServers.orchledger` in `claude_desktop_config.json`. 仅移除对应扩展或服务。
- Antigravity — uninstall the matching `orchledger` plugin. 仅卸载对应插件。
- OpenCode / Hermes — compare `~/.config/opencode/opencode.json` or `~/.hermes/config.yaml` with the backup. Check plugin, instruction, skill, hook and MCP entries. 对照备份检查插件、指令、技能、钩子和服务，保留其他设置。

Restart. Check that the five skills appear once. For the optional local integration, compare `status --brief` with the saved run before continuing. If guards are required, verify the planning refusal on a disposable project first. A chat summary cannot close a recorded run.

重启后确认五个技能各出现一次。使用本地增强功能时，用 `status --brief` 核对原任务，并在临时项目验证规划阶段确实拒写。对话摘要不能给原任务结项。
