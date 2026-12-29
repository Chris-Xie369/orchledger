[English](README.md) | 简体中文

# OrchLedger

跨宿主 Agent 交付账本。使用 Python 3.9+ 标准库记录计划、验证证据和审核结果，支持 Antigravity、Claude Code、Codex CLI、OpenCode 与 Hermes。完整包另含五个编排技能。

[下载 v0.4.0 和校验文件 SHA256SUMS](https://github.com/Chris-Xie369/orchledger/releases/tag/v0.4.0) · [更新日志](CHANGELOG.zh-CN.md)

## 三层架构

1. **可移植技能层（`skills/`）**：5 个可组合技能，严格遵循 `agentskills.io` 的 6 个可移植 YAML Frontmatter 字段（正文均控制在 500 行以内）。
2. **确定性共享内核层（`core/`）**：100% 仅使用 Python 3.9+ 标准库（零第三方运行时依赖），负责运行互斥锁、状态账本计数、硬熔断、AST/Diff 测试防篡改、SQLite WAL 共享消息板、Git Worktree 波次隔离、四门禁审计与四端 Hook 线协议适配。
3. **平台适配层（`adapters/` 及根目录 `plugin.json`/`hooks.json`）**：针对 Antigravity、Claude Code、Codex CLI、OpenCode 与 Hermes-Agent 的轻量原生映射。

## 五大技能矩阵

| 技能 | 定位 | 核心保障机制 |
| :--- | :--- | :--- |
| [`route`](skills/route/SKILL.md) | 双语意图路由器 | 将任务准确分流至 `direct`、`orch-loop`、`orch-boost`、`orch-swarm` 或 `orch-teamwork`（`core/router.py`）。 |
| [`orchestrator`](skills/orchestrator/SKILL.md) | 双角色规划执行闭环 | 只读 `PLANNING`、写作用域受限 `EXECUTING`、五类自动回弹触发器、`max_escalations = 3` 硬熔断。 |
| [`boost`](skills/boost/SKILL.md) | 纵向对抗攻坚流水线 | `DeepInvestigator` / `DeepCoder` 双轨、基线锁定、红队对抗轮次受 `max_challenge_rounds = 3` 熔断上限保护。 |
| [`swarm`](skills/swarm/SKILL.md) | 横向共享看板并行 | 非编码指挥官、静态导入 Wave 0/1 拆分、`.parallel-lock.json`、Git Worktree 隔离、SQLite WAL 看板、`@verifier`（`max_verifier_rejections = 2`）与 `@monitor`。 |
| [`teamwork`](skills/teamwork/SKILL.md) | 长周期里程碑审计交付 | 不可变 `scope_lock.json`、四道独立审计门禁、`development`/`demo`/`benchmark` 三档诚信模式、紧凑交棒轮换。 |

## 快速开始

### 安装部署

在 Antigravity 中，优先使用官方内置的 Orchestrator、`/boost`、`/swarm` 和 `/teamwork`。需要记录跨宿主交付证据时，安装轻量账本。轻量包包含 CLI、计划格式和 hook。初始化项目任务后，hook 开始执行交付检查。

```bash
python3 scripts/install.py install --host antigravity
python3 scripts/install.py install --host antigravity --bundle full
```

第一条安装轻量包，第二条显式安装含五个技能的完整包。切换前请退出 Antigravity。原安装会移动到安装输出中的 `backup` 路径。回退时先退出 Antigravity，将当前安装目录移到插件目录之外，再把 `backup` 移回输出中的 `dest`。重启后加载该版本。运行账本保存在各项目的 `.orch/`。

Claude Code 用户可通过项目市场安装 OrchLedger（插件 ID 为 `orch-suite`），也可用同一安装器。其他宿主使用对应的 `--host`。

```text
/plugin install orch-suite --marketplace Chris-Xie369/orchledger
```

```bash
python3 scripts/install.py install --host claude-code --all --dest /path/to/claude-plugin
python3 scripts/install.py install --host codex --all --dest /path/to/codex-orch
python3 scripts/install.py install --host opencode --all --dest /path/to/opencode-orch
python3 scripts/install.py install --host hermes --all --dest /path/to/hermes-orch
```

安装后请按 [Codex 指南](adapters/codex/README.md) 合并并审核 hook。OpenCode 的 `OPENCODE_CONFIG` 应指向安装目录中的 [V1 配置](adapters/opencode/README.md) `opencode.json` 或 [V2 配置](adapters/opencode-v2/README.md) `opencode-v2.json`。V2 误用 V1 配置时可能正常启动却没有启用守卫。

### 环境体检（`doctor`）

```bash
python3 scripts/install.py doctor
```

### 在外部项目中完成一次交付

在你的项目根目录运行以下命令。将 `ORCHCTL` 设为已安装控制器的绝对路径。示例使用 pytest，并假设项目已有 `tests/unit/test_target.py` 和 `src/target.py`。请按项目调整这两个路径，并在进入执行阶段前确认计划。

```bash
ORCHCTL="/path/to/plugin-dir/core/orchctl.py"
python3 "$ORCHCTL" init --mode orch-loop --lock-test tests/unit/test_target.py --allow-write src/target.py
```

把下面的示例保存为项目根目录的 `plan.json`。将 `<run-id>` 替换为 `init` 输出的编号，填入当前时间，并按任务调整计划。

```json
{
  "schema_version": "1.0.0",
  "plan_id": "fix-target",
  "run_id": "<run-id>",
  "goal": "Fix target behavior",
  "created_at": "2026-12-05T00:00:00Z",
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

可用 `python3 "$ORCHCTL" config show` 或 `python3 "$ORCHCTL" config ui` 查看或修改模型设置。

在对话框中也可以直接通过 `/orch-suite:orchestrator config` 动态读取当前宿主可用模型并选择规划/执行模型与思考强度（支持 `config set planner=<planner-model>:high executor=<executor-model>:low`），或单次运行传参覆盖（如 `/orch-suite:orchestrator <planner-model>:high <executor-model>:low <任务>`）。内置采用厂商中立默认值（规划 `inherit/high`、执行 `inherit/medium`），优先级为：`单次传参 > 项目级 .orch-suite.json > 全局 ~/.orch-suite/config.json > 默认值`。

执行中需要调整范围时，先走重规划。验证后若计划或代码有变更，须重新运行必测项。旧的在途任务若没有冻结计划，请先重规划并登记计划。临时诊断可用 `verify --adhoc -- <command>`。

共享配置缺省时，会继续读取旧的 `.orch/config.json`。

验证命令还依赖本地配置或测试数据时，在计划中加上 `verification_inputs`。列表中的工作树相对文件、目录和通配符必须能匹配，目录会递归收集。计划可写文件也参与指纹检查，包括被 Git 忽略的文件。运行 `python3 "$ORCHCTL" version` 可查看版本、构建指纹和实际安装路径。

## 升级到 0.4.0

保留项目的 `.orch/` 目录。停止旧的写入者，单独安装新包，用 `version`、`status --brief` 和 `audit-tests` 核对安装和任务。换宿主时核对任务、计划和执行编号，验证输入改变后重跑必测项。宿主之间共享账本，各自保留模型会话。

只有仓库的在线测试脚本会归档自己的 Codex 角色会话。单次试验清理脚本创建的临时副本，分步试验保留调用者指定的目录。日常使用 `close` 不会归档会话。详见[交接验收、清理与恢复](docs/release-0.4.0.zh-CN.md)。

## 自动复用 Codex 角色会话

在已有的 `orch-loop` 任务中，从项目根目录运行下面的命令。每次调用 `role` 会使用模型额度。单纯切换阶段不会调用模型。

```bash
python3 "$ORCHCTL" role --context-file src/target.py --prompt "请根据当前阶段给出下一步建议。"
python3 "$ORCHCTL" usage --details
```

规划、重规划和评审共用一条规划会话，执行使用另一条会话。切回时自动续接，无需手填编号。默认只读。在执行阶段，每个 `--write-file` 指定一个允许修改的已有文件，一次最多 8 个，必须符合冻结计划。变更权限或目标集合需要显式换新。完成后检查差异并重新验证。

每次调用可加 `--smart-compact`，比较续接与换新后几轮的总 Token 和未命中输入，并用同一角色最近的实际重建用量校准估计。为节约用量而换新时，两项都要预计能省至少 5%。临近真实窗口上限时，控制器会优先留出空间，有时会趁当前要重发的内容较少提前换新。可选 `--context-budget N` 指定软预算，也可单独用 `--compact-after N` 固定轮次。参见[两个项目连续 72 轮开发的三组对照](docs/role-marathon-0.4.0.zh-CN.md)。

对会变更的决定和待办，可用 `notes --file handoff.txt` 在本地预览。确认后为每个角色加 `--notes-file handoff.txt --approve-notes <预览中的 SHA-256>`。之后只需在追加新记录时重新确认。已标记但漏记或过时的内容会在发送前被拦住。未标记的闲聊仍可能丢失。见[交接笔记示例](adapters/codex/README.md#reviewing-changes-before-handoff)。

用 `--on-demand` 根据本轮任务选取 Python 定义和依赖。`--sync-file` 指定必读文件，无法定位时使用全文。`--candidate-file` 指定允许按需选取的文件。除了任务点名的路径或定义，控制器也会沿着代码使用的导入关系加载获准依赖。可重复指定文件。参见[连续 36 轮三种压缩策略实测](docs/role-strategies-0.4.0.zh-CN.md)和[早期 20 轮对照](docs/role-endurance-0.4.0.zh-CN.md)。

用 `--auto-memory` 从已登记计划中提取要求、决定、待办和校验值。每个角色启用后需在后续调用中继续指定。只在聊天里说过的细节可能在换会话后丢失。可为每个角色用 `--memory-file facts.json` 固定额外事实。交接时先核对回执，再应用改动。用 `--sync-file 路径` 指定本轮需要的参考文件，同一会话上轮已读且未变化的文件仅发送简短引用。仅选择允许发送给模型的计划和文件。

反复小改同一批文件时，每轮加 `--delta-sync` 和对应的 `--sync-file`。控制器在同一角色会话内发送改动并校验回执。增量不划算或基准失效时重发全文。智能压缩会按本轮实际要发的内容预测空间。详见[跨项目开发、错误修复和长任务终审对照](docs/role-delta-0.4.0.zh-CN.md)。

在 `usage --details` 中查看策略判断、文件复用、回执和每轮用量。另见[自然增长对照](docs/role-growth-0.4.0.zh-CN.md)、[多文件自主开发](docs/role-smart-0.4.0.zh-CN.md)、[固定轮次压缩](docs/role-long-0.4.0.zh-CN.md)和[只读实测](docs/role-reuse-0.4.0.zh-CN.md)。

## 升级到 0.3.0

- **在途任务**使用新版指纹，须重跑计划中的必测命令。Swarm 若已进入评审，请先回到 `EXECUTING`，检查集成改动，再进入 `REVIEWING`。Teamwork 若最终审核失效，请重新审核并交接。已完成的历史记录仍可查看。
- **锁定测试**的原始快照损坏或丢失时，先恢复原件。系统会阻止用当前文件替代原始证据。
- **减少上下文**时可用 `status --brief` 或 `verify --brief -- <命令>`。参数放在子命令后。成功时只显示关键字段，证据原文、失败诊断和默认输出保持不变。参见[实测与升级说明](docs/release-0.3.0.zh-CN.md)。

## 验证与合规检查

```bash
pytest tests/unit/ tests/hooks/ tests/triggers/ tests/e2e/ tests/adversarial/ -v
python3 scripts/validate_all.py
python3 scripts/install.py doctor
agy plugin validate --strict .
```
