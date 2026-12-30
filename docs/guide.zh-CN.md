[English](guide.md) | 简体中文

# OrchLedger 安装与技术手册

[返回首页](../README.zh-CN.md) · [文档索引](README.md)

[升级与回退](migration-0.7.0.md) · [SHA256SUMS](https://github.com/Chris-Xie369/orchledger/releases/download/v0.7.0/SHA256SUMS)

## 五个独立技能

### ChatGPT 网页版

下载[插件 ZIP](https://github.com/Chris-Xie369/orchledger/releases/download/v0.7.0/OrchLedger-0.7.0-plugin.zip)，不要解压。打开[插件页](https://chatgpt.com/plugins)，点 **添加 → 上传插件压缩包 → 点击上传**，选文件后点 **添加插件**。看到 OrchLedger、版本 0.7.0 和 5 个技能后，点 **连接 → 在聊天中试用**。也可以在新对话输入 `@OrchLedger`。

没有上传菜单时请查看[账号和工作区限制](https://help.openai.com/en/articles/20001256-plugins-in-chatgpt)。导入的个人副本不会自动更新。移除前先在 **更多操作** 里断开连接，只删除自己的副本。普通聊天看不到本地项目时，粘贴去除敏感信息的交接摘要即可。

### 技能目录

只接收技能目录的客户端可解压 [skills.zip](https://github.com/Chris-Xie369/orchledger/releases/download/v0.7.0/OrchLedger-0.7.0-skills.zip) 并导入五个目录。拉取源码时客户端可能需要 Git。同一客户端只启用一个来源。

### Claude Code

桌面端见[首页](../README.zh-CN.md#安装)。也可以在 Claude Code 对话框输入 `/plugin install orchledger --marketplace Chris-Xie369/orchledger`。固定版本时在终端执行下列命令。

```sh
claude plugin marketplace add Chris-Xie369/orchledger#v0.7.0
claude plugin install orchledger@orchledger-marketplace
```

卸载　`claude plugin uninstall orchledger@orchledger-marketplace --keep-data` → `claude plugin marketplace remove orchledger-marketplace`

### Codex

```sh
codex plugin marketplace add Chris-Xie369/orchledger --ref v0.7.0
codex plugin add orchledger@orchledger-marketplace
```

卸载　`codex plugin remove orchledger@orchledger-marketplace` → `codex plugin marketplace remove orchledger-marketplace`

### 其他客户端

| 客户端 | 安装 | 卸载 |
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

- **Kimi Code**　在对话框输入表中命令。版本链接包含 Kimi 需要的 `kimi.plugin.json`。ChatGPT 用的插件 ZIP 缺少这份清单。卸载后 Kimi 仍保留下载的文件。
- **Grok Build**　先审阅源码，确认可信后再用 `--trust`。
- **Antigravity**　先将 [antigravity.zip](https://github.com/Chris-Xie369/orchledger/releases/download/v0.7.0/OrchLedger-0.7.0-antigravity.zip) 解压到 `orchledger`。
- **OpenCode V1**　可加载 [source.zip](https://github.com/Chris-Xie369/orchledger/releases/download/v0.7.0/OrchLedger-0.7.0-source.zip) 中的 `index.js`，请先完整解压并保留目录结构。

未固定版本的仓库安装跟随默认分支。更换标签前先移除旧插件和对应项目市场，更新后重启客户端。

Qwen Code 也可用 `qwen extensions sources add Chris-Xie369/orchledger` 添加项目市场，用 `qwen extensions sources remove orchledger-marketplace` 移除来源。添加来源后还需选择插件安装。同一客户端只安装一份。

## 本地增强版

按需启用。将 [local.zip](https://github.com/Chris-Xie369/orchledger/releases/download/v0.7.0/OrchLedger-0.7.0-local.zip) 连同隐藏文件解压到固定目录，按[说明](../adapters/local/README.md)安装到 Claude Code 或 Codex。需要 Python 3.9+ 和 `python3`。检查四个钩子与八项 MCP 工具，并先在临时项目验证规划阶段拒写。Antigravity 选 [antigravity-full.zip](https://github.com/Chris-Xie369/orchledger/releases/download/v0.7.0/OrchLedger-0.7.0-antigravity-full.zip) 或不含技能的 [antigravity-ledger.zip](https://github.com/Chris-Xie369/orchledger/releases/download/v0.7.0/OrchLedger-0.7.0-antigravity-ledger.zip)。

其他增强适配器　[OpenCode V1](../adapters/opencode/README.md) · [V2](../adapters/opencode-v2/README.md) · [Hermes](../adapters/hermes/README.md) · [角色会话与模型用量](roles.zh-CN.md)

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
