[English](CHANGELOG.md) | 简体中文

# 更新日志（Changelog）

本文件记录 OrchLedger 的所有重要变更。

## [Unreleased]

- 修复本地增强版遗漏接手请求、误判否定句中的里程碑问题。更正配置和双人并行示例。

## [0.7.0] - 2026-12-30

- 通过客户端市场安装五个技能，移除独立安装器、捆绑运行时和聊天扩展。基础技能无需额外依赖。
- 接手前核对项目和任务记录，验收时区分通过、失败和未验证。
- **升级注意**　钩子、代理和 MCP 服务改为本地增强版提供。依赖这些检查的项目请先看[迁移说明](docs/migration-0.7.0.md)。

[验收记录](docs/release-0.7.0.zh-CN.md)

## [0.6.0] - 2026-12-30

- Claude Chat 可自动登记本地 MCP 服务，供没有 Extensions 入口的客户端使用，卸载时保留其他偏好。
- 新增中英文桌面安装器，内置运行环境，支持本地编程客户端隔离试装、检查、更新和卸载。
- 为 Apple 芯片 Mac 和 Windows x64 提供独立的 Claude 聊天扩展，保留原有 Python 开发者下载。
- 增加文件改动保护、默认配置备份、失败回滚测试、原生构建检查和从 0.4.0、0.5.0 延续进行中任务的测试。
- 桌面下载处于试用阶段。发布者签名、公共目录上架和登录后的客户端验收仍未完成，详见[验收记录](docs/release-0.6.0.zh-CN.md)。

## [0.5.0] - 2026-12-30

- 插件 ID、Python 项目及新安装目录统一为 `orchledger`，两个项目市场都叫 `orchledger-marketplace`。保留 `orchctl`、原有工具名和各项目的 `.orch/` 记录。
- Claude Code 和 Codex 支持从 GitHub 或本地插件包安装。新增 Claude Desktop 的 MCPB 扩展和独立技能包，Antigravity 分发原生轻量包与完整包。[安装指南](README.zh-CN.md) 区分桌面端、网页和云端会话。
- 为 Hermes 生成 Shell 钩子和 MCP 配置片段。保留 OpenCode V1 和 V2 两种入口。修复在外部项目中查找已安装控制器的路径。
- MCP 支持 2026-07-28 的服务发现和逐请求元数据，兼容旧版初始化和 ping。新增 `orch_version`、`orch_usage`，校验工具参数，读取不存在的看板时不再建库。
- 新路径无设置时回读旧配置。脚本安装支持暂存升级、备份、显式迁移和卸载。升级前先停止旧写入者，继续任务前重新核对钩子。
- 实测从 v0.4.0 接续任务，用真实客户端和脚本响应验证双市场安装，按 [Click、Packaging 固定改动交接记录](docs/release-0.5.0.zh-CN.md) 核对发布代码。
- 类型检查覆盖全部 26 个核心模块。看板发消息须确认 SQLite 实际写入后才报告成功。支持 mailmap 的 Git 客户端可将历史项目占位署名统一显示为 `orchledger`。

## [0.4.0] - 2026-12-23

- 在线测试结束后核实并归档测试角色会话，清理脚本创建的临时副本。保留正常会话和调用者指定的工作目录。
- Windows 进程退出后若仍有文件被占用，执行暂存目录和测试目录会短暂重试清理。每次重新校验目录身份，避免重复写入或归档。
- 新建 Windows 暂存目录时明确授予当前用户访问权限。验证沙箱能修改指定副本，同样权限的旁边目录仍无法写入。
- 打包时可核对两份实测记录、验收用例和三个 ZIP 中的核心代码，防止沿用过期的验收报告。
- 修复 Codex 开启钩子后原生补丁被误拒的问题。隔离测试核对四条钩子命令，确认都已启用，再执行多文件写入和交付验证。
- 在两个公开项目上验证跨角色开发、修复、跨宿主交接和交付拦截。新增[验收记录与升级说明](docs/release-0.4.0.zh-CN.md)和[本地打包脚本](scripts/build_release.py)。

- 按同角色历史用量校准重建成本，在接近上下文上限时选择较小的交接时点。新增可预览、按摘要确认的交接笔记和宿主压缩后受限的原会话重试。附[两个项目各连续 72 轮开发的三策略实测](docs/role-marathon-0.4.0.zh-CN.md)。
- 会话重建时前置稳定内容，按需追踪已授权文件之间的 Python 导入关系，区分已归档与历史缺失。附[两个项目连续 36 轮的三种压缩策略对照](docs/role-strategies-0.4.0.zh-CN.md)。
- 压缩前同时估算两种会话选择的总 Token 和未命中输入。支持按任务选择文件和 Python 代码片段。附[连续 20 轮开发、需求变更和修错对照](docs/role-endurance-0.4.0.zh-CN.md)。
- 按待发消息预测压缩时机，支持 `--delta-sync` 增量更新参考文件、分角色保存索引并校验回执。附[Packaging 和 Click 多轮开发、错误修复与长任务终审对照](docs/role-delta-0.4.0.zh-CN.md)。
- 压缩前比较换新与续接的未命中输入，支持从登记计划自动提取关键事实、复用未变的参考文件。附[两轮上下文自然增长对照](docs/role-growth-0.4.0.zh-CN.md)。
- 支持按上下文压力智能压缩、固定关键事实并验证回执、单次隔离修改最多 8 个文件。附[自主开发对照实测](docs/role-smart-0.4.0.zh-CN.md)。
- 支持执行角色在隔离目录修改指定文件、按角色轮次用账本摘要压缩上下文，并单独统计写入会话切回后的用量。附 [32 轮长任务对照](docs/role-long-0.4.0.zh-CN.md)。
- 新增 Codex `role` 命令。在 `orch-loop` 中为规划和执行分别续接会话，仅在确认历史丢失后自动重建，也可主动换新。
- 新增 `usage` 命令。逐轮记录 Token，按角色、会话方式和跨角色切回计算加权缓存命中率。附[两次在线实测](docs/role-reuse-0.4.0.zh-CN.md)和离线复核测试。

## [0.3.0] - 2026-12-22

- 新增可选的 `--brief`，缩短成功回传，保留失败详情和完整账本。规划与执行会话可分别续接，计划变更时刷新摘要。
- 修复 Codex 规划拒写和上下文注入，增加三个操作系统的真实 CLI 回归。OpenCode V2 使用独立的 `opencode-v2.json`。
- 集成分支的直接提交也要符合冻结范围。锁定测试快照不可用时停止交付。指纹 v3 覆盖软链接目录下的计划通配路径，在途任务须重新验证。
- [验收记录与升级步骤](docs/release-0.3.0.zh-CN.md)。

- 展示名称改为 OrchLedger。Antigravity 安装器默认提供轻量账本，也可显式选择完整包。诊断显示实际安装路径和构建指纹。
- 测试证据覆盖计划声明的本地输入。最终里程碑复核所交付的代码版本，并行评审冻结每个 worker 的集成提交。

## [0.2.4] - 2026-12-03

### 修复
- **避免桌面端 / Gateway 会话串读静态 CLI 模型配置**：从 `core/config.py` 的 `discover_host_models()` 中彻底移除对磁盘静态配置文件（`~/.claude/settings.json`、`~/.codex/config.toml`、`~/.config/opencode/opencode.json`、`~/.hermes/config.json`）的猜测读取，仅读取当前进程实时环境变量（及可选 `ORCH_SUITE_MODELS`）；当模型由桌面端或远端 Gateway 管理且未注入环境变量时，界面仅保留 `Keep current` / `inherit` 与自定义输入，不再展示错误客户端的模型列表。

## [0.2.3] - 2026-12-03

### 变更
- **彻底移除模型菜单中的厂商槽位标签**：从 `discover_host_models()` 与 `run_config_wizard()` 中移除 `opus`/`fable`/`sonnet`/`haiku`/`default`/`subagent` 槽位标签，`orch-config` 与 `/orch-suite:orchestrator config` 均只显示纯净模型名，并在当前值为 `inherit` 时自动去重。

## [0.2.2] - 2026-12-03

### 变更
- **宿主感知的真实模型与思考强度发现**：重构 `core/config.py` 中的 `discover_host_models()` 与 `resolve_config()`（并在 `orchctl.py config` 新增 `--host`），自动识别当前宿主并仅读取该宿主实时配置的模型列表及其真实支持的思考强度档位（兼容 `maxEffortLevel`、Codex `[profiles.*]` 及无独立强度参数的宿主）。
- **全面清除厂商与具体 Agent 模型硬编码**：彻底删除配置向导中硬编码的 `opus`/`sonnet`/`haiku` 兜底选项，并清理 `skills/orchestrator/SKILL.md` 及中英文 README 中的特定厂商模型硬编码；思考强度选项改为随所选宿主与模型动态联动。

## [0.2.1] - 2026-12-02

### 变更
- **一屏四标签 `/orch-suite:orchestrator config` 交互菜单**：将两轮交互改为一屏 4 个对称标签（`Planner模型`、`Planner强度`、`Executor模型`、`Executor强度`），一次提交直接落盘保存，取消第二轮等待；自动按项目存在与否写入 `.orch/config.json` 或全局 `~/.orch-suite/config.json`（支持 `config global` / `config project` 显式指定）。

## [0.2.0] - 2026-12-02

### 新增
- **跨宿主规划/执行模型与思考强度配置体系（`core/config.py`、`schemas/config.schema.json`）**：
  - 支持严格三级优先级：`单次传参 > 项目级 .orch/config.json > 全局 ~/.orch-suite/config.json > 厂商中立默认值`（规划 `inherit/high`、执行 `inherit/medium`）。
  - 在 `core/orchctl.py` 新增 `config show/set/reset/ui` 子命令，以及 `init` 的 `--planner`、`--executor`、`--planner-effort`、`--executor-effort` 参数。
  - 新增 `discover_host_models()` 自动发现宿主真实配置的模型列表（读取 Claude Code `~/.claude/settings.json` / 环境变量与 Codex `~/.codex/config.toml`）。
  - 新增零大模型消耗的终端交互配置向导（`orchctl.py config ui`），并将每次运行生效的 `model_config` 记录入 `state.json` 与 `orchctl.py status`。
  - 优化 `/orch-suite:orchestrator config` 对话框交互菜单，基于真实模型列表提供规划/执行完全对称的选择体验，并高亮当前生效配置。

### 变更
- **精简技能命名**：将技能入口统一精简为 `route`、`orchestrator`、`boost`、`swarm`、`teamwork`（移除冒号后的冗余 `orch-` 前缀，同时保持底层账本模式 ID 不变）。
- **厂商中立默认配置与外部项目路径自发现**：将 Claude Code `orch-planner` / `orch-executor` 子代理默认模型调整为 `inherit`（分别搭配 `effort: high` / `medium`），并在 `skills/orchestrator/SKILL.md` 增加插件根目录 `orchctl.py` 自动定位逻辑。

### 修复
- **Claude Code 插件市场加载**：将 `.claude-plugin/marketplace.json` 中的生命周期 Hook 改为内联对象，修复 `Hook load failed` 问题并稳定加载 `Skills(5)`、`Agents(2)` 与 `Hooks(4)`。

## [0.1.0] - 2026-12-01

### 新增
- **Monorepo 骨架与契约**：根目录 `plugin.json`、`hooks.json`、`rules/AGENTS.md`、`.agents/rules/spec-compliance.md`、`assets/logo.svg`、`pyproject.toml`，以及 JSON Schema 契约（`ledger.schema.json`、`plan.schema.json`、`handoff.schema.json`）。
- **零依赖确定性内核（`core/`，Python 3.8+ 纯标准库）**：
  - `ledger.py`：原子化运行账本、`active_mode` 四模式互斥锁、五类自动回弹触发器与硬熔断（`max_escalations=3`、`max_challenge_rounds=3`、`max_verifier_rejections=2`）。
  - `evidence.py`：真实命令验证取证留痕（`evidence.jsonl` SHA-256 摘要），以及基于 Git diff、Python AST 与基线快照的锁定测试防篡改审计（支持 `development`、`demo`、`benchmark` 三档诚信模式）。
  - `guard.py`：统一生命周期门控引擎与四宿主 Hook 线协议适配器（`antigravity`、`claude-code`、`codex`、`hermes`）。
  - `router.py`：确定性中英双语意图路由器。
  - `worktree.py`、`board.py`、`teamwork.py`、`mcp_bridge.py` 与 `orchctl.py`：静态导入波次分析、`.parallel-lock.json` 写范围锁、受保护 Git Worktree 生命周期、SQLite WAL 共享消息板、四门禁里程碑轮换与 stdio MCP 桥接服务。
- **五大可移植技能（`skills/`）**：`orch-route`、`orch-loop`、`orch-boost`、`orch-swarm` 与 `orch-teamwork` 及其参考文档 `references/`。
- **四大平台适配层（`adapters/`）**：`claude-code`、`codex`、`opencode` 与 `hermes`。
- **工具链与测试**：`scripts/validate_all.py`、`scripts/install.py`（`install` + `doctor`）、87 项单元/Hook/触发/无头 E2E 回归测试，以及 GitHub Actions 多版本 Python CI 工作流。
