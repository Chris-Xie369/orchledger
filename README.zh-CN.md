[English](README.md) | 简体中文

# OrchLedger

让不同的 AI 编程助手接着做同一个任务。比如用 Claude Code 定计划，换到 Codex 改代码，再回来检查测试。它们打开同一个项目，就能看到允许改哪些文件、做到了哪一步、哪些测试已经通过。代码或计划又变了，旧的验证结果就不能用来结项。

[下载 v0.5.0](https://github.com/Chris-Xie369/orchledger/releases/tag/v0.5.0) · [SHA256SUMS](https://github.com/Chris-Xie369/orchledger/releases/download/v0.5.0/SHA256SUMS) · [更新日志](CHANGELOG.zh-CN.md) · [平台规范](docs/platforms-0.5.0.zh-CN.md) · [验收记录](docs/release-0.5.0.zh-CN.md)

## 该装哪个版本

**在 Claude Code 或 ChatGPT 的本地 Codex 项目里写代码，选插件。只想在 Claude 桌面聊天里查进度，选扩展。** 每个客户端只启用一套相同的钩子和工具。

| 使用场景 | 建议安装 | 可以做什么 |
| --- | --- | --- |
| Claude Desktop 的 Code 标签页、Claude Code CLI | Claude Code 插件 | 5 个技能、2 个子代理、4 个钩子和 8 个本地工具 |
| ChatGPT 桌面端的本地 Codex、Codex CLI | Codex 插件 | 5 个技能、4 个需审核的钩子和 8 个本地工具 |
| Claude Desktop 普通聊天 | [下载 .mcpb](https://github.com/Chris-Xie369/orchledger/releases/download/v0.5.0/OrchLedger-0.5.0-claude-desktop.mcpb) | 8 个本地工具，无编程钩子 |
| Antigravity | [轻量包](https://github.com/Chris-Xie369/orchledger/releases/download/v0.5.0/OrchLedger-0.5.0-antigravity-ledger.zip) 或 [完整包](https://github.com/Chris-Xie369/orchledger/releases/download/v0.5.0/OrchLedger-0.5.0-antigravity-full.zip) | 账本和原生钩子，完整版另含 5 个技能 |
| OpenCode V1 / V2、Hermes Agent | [源码包](https://github.com/Chris-Xie369/orchledger/releases/download/v0.5.0/OrchLedger-0.5.0-source.zip) 中的安装器 | 生成对应平台的配置、技能、工具和调用前后检查 |
| 只支持 Agent Skills 的客户端 | [技能包](https://github.com/Chris-Xie369/orchledger/releases/download/v0.5.0/OrchLedger-0.5.0-skills.zip) | 5 份操作说明，执行完整流程还需要本地控制器 |

**插件**负责把功能一起装进客户端。**技能（Skill）**告诉助手如何做事。**钩子（Hook）**在工具调用前后等时机检查操作。**MCP** 是客户端调用本地工具的协议。共用的 Python 控制器 `orchctl.py` 把任务记录在项目的 `.orch/` 目录里。不同客户端可读取这份记录，聊天历史仍留在各自的客户端。

## 安装和第一次检查

本地运行需要 Python 3.9 及以上，核心只用标准库。Git 市场和工作树功能还需要 Git。在终端执行下面的命令。两个市场插件都要能在客户端的 PATH 中找到 `python3`。Windows 只有 `python` 时，可用下方的手工安装方式。请先检查代码来源、钩子命令及工具权限。

### Claude Desktop 的 Code 标签页或 Claude Code CLI

```sh
claude plugin install orchledger --marketplace "Chris-Xie369/orchledger#v0.5.0"
claude plugin list
```

同一电脑上使用相同设置的本地 Code 会话共享用户级安装。新开一个本地项目，在输入框旁点 **+ → Add plugins**，或从 **Plugins → Manage plugins** 查看已启用的插件。终端会话可检查 `/plugin`、`/hooks`、`/mcp`。在测试项目里试用 `/orchledger:route 帮我判断这个任务需要先做计划吗`。[官方安装说明](https://code.claude.com/docs/en/plugins/install) · [手工加载和卸载](adapters/claude-code/README.md)

### Claude Desktop 的普通聊天

1. 下载上表中的 `.mcpb` 文件，保持原样。macOS 使用 `python3`，Windows 使用 `python`。
2. 打开 **Settings → Desktop app → Extensions → Manage**。旧版可直接进入 **Settings → Extensions**。
3. 点 **Advanced settings → Extension Developer → Install Extension…**，选择文件并检查权限。组织策略可能限制安装未签名的自定义扩展。
4. 新开聊天，查看 **+ → Connectors**，让 Claude “调用 `orch_version` 报告版本，再用 `orch_status` 查看项目绝对路径下的进度”。没有活动任务时返回 `active: false` 属于正常情况。

[Claude 桌面扩展官方指南](https://support.claude.com/en/articles/10949351-getting-started-with-local-mcp-servers-on-claude-desktop)

### ChatGPT 桌面端的本地 Codex 或 Codex CLI

```sh
codex plugin marketplace add Chris-Xie369/orchledger --ref v0.5.0
codex plugin add orchledger@orchledger-marketplace
codex plugin list
```

1. 用与桌面端相同的本地主机和 Codex 配置运行命令。重新打开本地项目，在 **Plugins** 中查看 OrchLedger，CLI 可用 `/plugins`。支持仓库市场的桌面端也可打开下方解压的插件目录，从 **Plugins** 的本地来源里安装。
2. 在 **Settings → Hooks** 或 `/hooks` 逐条核对四个命令的安装路径，确认后才信任。更新后重新审核。
3. 新开会话，检查 `/mcp` 和五个带 `orchledger` 前缀的技能，请助手调用 `orch_version`，应看到 `0.5.0`。能查版本只说明工具已连通。另用临时项目初始化一次规划，确认尝试写入时有 OrchLedger 的只读提示。

本项目通过 GitHub 项目市场分发，尚未上架公共插件目录。ChatGPT 网页或云端会话无法直接读取这台电脑的 STDIO 服务。本版没有公网 MCP 地址。[OpenAI 插件说明](https://developers.openai.com/plugins/build/plugins) · [Codex 配置和卸载](adapters/codex/README.md)

### 其他支持本地 MCP 的客户端

选择 STDIO 传输，启动命令填 `python3`，参数填源码解压目录中 `core/mcp_bridge.py` 的绝对路径，整个路径作为一个参数。Windows 可用 `python`。先用 `orch_version` 确认连接，再查询项目。这个入口只提供工具。

### 离线包、其他客户端和独立控制器

- **本地插件包**。解压 [plugin.zip](https://github.com/Chris-Xie369/orchledger/releases/download/v0.5.0/OrchLedger-0.5.0-plugin.zip) 到固定目录，保留隐藏目录。进入解压根目录，按 `INSTALL.md` 为对应客户端添加 `./` 市场，再安装 `orchledger@orchledger-marketplace`。不要同时添加 Git 和本地两个同名市场。
- **Antigravity**。把轻量包或完整包解压到单独的 `orchledger` 目录，运行 `agy plugin validate --strict ./orchledger`、`agy plugin install ./orchledger` 和 `agy plugin list`。使用内置编排时优先选轻量包。仓库根目录提供通用清单，Antigravity 的原生钩子随专用包提供。
- **OpenCode**。从源码根目录运行 `python3 scripts/install.py install --host opencode`。将 `OPENCODE_CONFIG` 指向安装目录下的 [V1](adapters/opencode/README.md) `opencode.json` 或 [V2](adapters/opencode-v2/README.md) `opencode-v2.json`，重启。V2 误用 V1 配置时可能启动成功却没有拦截。
- **Hermes**。从源码根目录运行 `python3 scripts/install.py install --host hermes`。按 [Hermes 指南](adapters/hermes/README.md) 把 `config.fragment.yaml` 的条目合并到当前配置，保留已有设置，重启后确认授权。只有 `pre_tool_call` 能拦截操作。
- **只装技能**。将技能包的五个目录复制到客户端支持的技能目录。另从源码根目录运行 `python3 scripts/install.py install --host all`，将 `ORCHCTL` 设为 `$HOME/.orchledger/bundle/core/orchctl.py`。这条命令只准备本地文件，不会替各客户端启用插件。
- **Windows 或手工安装**。在源码根目录用 `python scripts/install.py install --host claude-code` 或 `python scripts/install.py install --host codex` 生成适合本机的文件，再按上方对应指南加载。手动合并配置前先备份，勿覆盖整个客户端配置文件。

## 可以怎样用

用 [route](skills/route/SKILL.md) 分流任务，用 [orchestrator](skills/orchestrator/SKILL.md) 规划和交付，用 [boost](skills/boost/SKILL.md) 排查复杂问题，用 [swarm](skills/swarm/SKILL.md) 拆分并行工作，或用 [teamwork](skills/teamwork/SKILL.md) 逐个验收里程碑。

MCP 提供 `orch_version`、`orch_usage`、`orch_route`、`orch_status`、`orch_audit_tests`、`orch_worktree_analyze`、`orch_board_read`、`orch_board_post`。查询项目时显式传入 `workspace` 绝对路径。发消息会写入指定的 SQLite 看板，读取也可能生成 SQLite 辅助文件。只向可信客户端开放所需目录。登记计划、执行测试、调用模型及关闭任务使用控制器。

## 在外部项目中完成一次交付

在你的项目根目录运行以下命令。将 `ORCHCTL` 设为已安装控制器的绝对路径。示例使用 pytest，并假设项目已有 `tests/unit/test_target.py` 和 `src/target.py`。请按项目调整这两个路径，并在进入执行阶段前确认计划。

```bash
ORCHCTL="/path/to/installed/orchledger/core/orchctl.py"
python3 "$ORCHCTL" version
python3 "$ORCHCTL" init --mode orch-loop --lock-test tests/unit/test_target.py --allow-write src/target.py
```

把下面的示例保存为项目根目录的 `plan.json`。将 `<run-id>` 替换为 `init` 输出的编号，填入当前时间，并按任务调整计划。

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
python3 "$ORCHCTL" phase --to EXECUTING --reason "计划已确认"
```

按计划修改 `src/target.py`。

```bash
python3 "$ORCHCTL" phase --to REVIEWING --reason "实现完成，进入评审"
python3 "$ORCHCTL" verify -- python3 -m pytest tests/ -v
python3 "$ORCHCTL" audit-tests
```

验证命令和锁定测试审计均通过后，再运行关闭命令。

```bash
python3 "$ORCHCTL" close --status COMPLETED --reason "已验证通过"
```

任务范围有变化时先重新规划。计划、代码或验证输入有变更时，重新运行必测命令。`verify --adhoc -- <命令>` 只记录诊断结果。验证依赖的本地配置、文件、目录或通配符可写入计划的 `verification_inputs`。所有条目都要匹配。计划允许写入的文件也参与指纹检查，包括被 Git 忽略的文件。

## 升级、回退和卸载

1. 停止旧的写入者，保留项目的 `.orch/`。通过市场安装的旧版请先在原客户端停用并卸载，保留数据，移除不用的旧市场。上面的命令固定到 v0.5.0。切换固定版本时先移除当前插件和对应市场，再按目标标签安装。卸载 Claude 聊天扩展请在 **Extensions** 中操作，Antigravity 原生安装使用 `agy plugin uninstall orchledger`。
2. 通过脚本安装的旧版，先运行 `python3 scripts/install.py install --host antigravity --migrate --dry-run`。将宿主换成实际名称，完整版补上 `--bundle full`。确认旧目录和目标正确后去掉 `--dry-run`。仅支持相邻的旧版独立目录，目标必须不存在。自定义目录、旧版 `--host all` 和冲突目录须分开处理，避免移动用户全局配置。
3. 同名脚本安装可重复运行安装命令更新。卸载用 `python3 scripts/install.py uninstall --host antigravity`，自定义路径沿用原来的 `--dest`。移除手工添加的配置项。安装器将旧文件移动到输出中的 `backup`。回退时停止客户端，移开新目录，把备份移回原路径，恢复相应配置。
4. 在原项目核对 `version`、`status --brief` 和 `audit-tests`，确认任务、计划和执行编号一致，再继续工作。没有冻结计划的旧任务请先重新规划。旧版验收与恢复见 [0.4.0](docs/release-0.4.0.zh-CN.md) 和 [0.3.0](docs/release-0.3.0.zh-CN.md)。

`python3 "$ORCHCTL" config show` 查看设置，`config ui` 调整。优先级从高到低依次为单次参数、项目 `.orchledger.json`、全局 `~/.orchledger/config.json` 和默认值。规划默认 `inherit/high`，执行默认 `inherit/medium`。缺少新配置时会回读旧版同层文件，修改和重置写入新路径，旧文件保留。详见[迁移约定](docs/plan-0.5.0.zh-CN.md)。

## 多轮工作和使用边界

- 仅在需要额外模型调用时使用 `role`。它会消耗 Codex 模型额度。默认只读，规划和评审复用同一条会话，执行使用另一条。切换阶段本身不调用模型。`close` 保留日常会话。只发送获准的计划和文件。[会话复用、受限写入、压缩与用量](docs/roles.zh-CN.md)
- 钩子检查客户端交给它的操作。Shell 命令识别有局限，系统权限和隔离仍由宿主负责。没有活动任务时沿用客户端权限。结项时由控制器检查冻结计划、锁定测试和验证证据。
- 查不到工具时，先检查客户端能否运行 Python、是否选择了正确的本地主机、有无同名旧插件，再新建会话。找不到进度时检查项目绝对路径。能查进度却没拦截写入时检查钩子授权和任务阶段。
- 源码目录可运行 `python3 scripts/install.py doctor`。这会检查运行环境和模拟事件。还应在真实客户端检查安装是否生效。详见[开发计划](docs/plan-0.5.0.zh-CN.md)和[复测命令](docs/release-0.5.0.zh-CN.md)。
