# OrchLedger v0.5.0 验收记录

2026-12-30 UTC。本版解决统一命名、按客户端安装、旧任务续接和按发布包验收。对应[官方规范调研](platforms-0.5.0.zh-CN.md)、[计划及验收条件](plan-0.5.0.zh-CN.md)与[用户指南](../README.zh-CN.md)。

## 客户端实测

测试在独立主目录、临时项目和独立客户端配置中进行。安装、发现、钩子执行和文件读写由实际程序完成。需要模型响应的检查使用回环地址上的固定响应。没有接入用户日常配置，没有用旧版在线模型结果为本版背书。

| 客户端或组件 | 本版观察到的行为 | 复查入口 |
| --- | --- | --- |
| Claude Code 2.1.358、Claude Desktop 配套 Code 2.1.325 | 临时市场安装并启用。发现 5 个技能、2 个代理，MCP 已连接。无任务时写入成功，规划时同一写入被拒，文件未产生。卸载后列表清空该插件。 | [真实 CLI 测试](../tests/smoke_claude.py) |
| Codex CLI 0.180.0、ChatGPT 桌面端配套 Codex 0.180.0-alpha.5.1 | 从含空格的本地路径安装，逐文件比对缓存。读到 5 个技能、8 个工具和 4 个钩子。仅在测试目录信任核对过的命令。验证规划拒写、角色复用、受限写入、关闭及清理。卸载后清单和钩子无残留。旧版手工路径由 CI 用 0.177.4 复查。 | [市场与手工测试](../scripts/smoke_codex.py) |
| Claude Desktop MCPB | 官方 @anthropic-ai/mcpb 2.1.2 检查、解包、验证，按清单在包外启动 Python。发现 8 个工具，官方 Python MCP SDK 2.3.0 分别通过新版发现和旧版握手实调全部工具，核对活动任务、依赖和看板写入回读。 | [发布包测试](../tests/smoke_packages.py)、[SDK 测试](../tests/smoke_mcp_sdk.py) |
| Antigravity CLI 1.6.4 | 对轻量包和完整包分别严格验证 ZIP，解压后从目录安装，检查钩子、技能差异、控制器版本及卸载。 | [发布包测试](../tests/smoke_packages.py) |
| OpenCode 1.19.6 和 2.7.0 | V1 文件入口和 V2 目录入口均能拦截规划写入，尊重宿主拒绝，执行阶段授权写入后验证并关闭。 | [两代 CLI 测试](../tests/smoke_opencode.py) |
| Hermes Agent 源码标签 v1.1.2 | 使用官方 YAML 读取器、钩子解析器和子进程执行器。无任务放行，规划时允许读取，拦截 terminal、write_file 和 patch 三种改动。 | [宿主组件测试](../tests/smoke_hermes.py) |

**范围**。本机验证了桌面应用配套的执行程序和扩展包，没有在登录的桌面 GUI 中逐屏安装或验证账号策略。MCPB 是自定义未签名包，Windows 的启动命令经过清单检查。Hermes 使用真实组件和构造的事件输入。没有运行付费模型对话、发布商店审核、组织分发、远程 HTTP 服务或全协议认证。

## 标准与迁移

- 使用 Agent Skills 官方 [skills-ref](https://github.com/agentskills/agentskills/tree/83021e2be457a9b6679148719c1f6074f0ad975e/skills-ref) 分别校验五项技能。使用[固定校验值的官方 Schema](../tests/check_protocol_schemas.py) 检查 Agent Plugins 1.0.0 的 plugin.json、mcp.json 及 MCP 2026-07-28 的发现、工具列表、成功和错误响应。
- 保留 2025-11-25、2025-06-18、2025-03-26 和 2024-11-05 的初始化协商。新版在各请求中提供协议版本与客户端能力。测试包含取消等待中的请求、错误后继续处理和重复调用。已发生的写入不会因取消而回滚。见 [MCP 测试](../tests/unit/test_mcp_bridge.py)。
- [升级演练](../tests/smoke_upgrade.py) 从原标签 v0.4.0 对应的 `b647aa7` 导出代码并安装。旧版登记计划、执行及验证，显式迁移后在新版读取相同任务、计划、执行和验证编号。篡改计划或修改源码会阻止关闭。还原后换到 Claude Code 安装的控制器关闭，旧配置和用户文件仍在。
- [脚本安装回归](../tests/unit/test_bundle_lifecycle.py) 覆盖预演、备份、更新、恢复、卸载、符号链接、双目录冲突和替换失败。旧名只用于迁移、兼容读取、相关测试、历史记录和原始版权归属。仓库根目录的 `.mailmap` 统一旧项目占位署名的显示，既有 Git 对象保持不变。旧配置按同一层级回读，项目层优先读取 `.orchledger.json`，再依次检查 `.orch-suite.json` 和 `.orch/config.json`。全局层先读 `~/.orchledger/config.json`，再读 `~/.orch-suite/config.json`。旧的环境变量仍可作为回退。项目账本始终保留在 `.orch/`。
- 本机使用 Python 3.9.6 检查清单、体检和兼容性，14 个宿主事件探测通过。Python 3.14.9 全量回归 643 项通过，mypy 1.18.2 按 Python 3.9 检查全部 26 个核心模块。中英文 README 的命令分别在新项目中从失败用例跑到结项。

## 跨项目交接

从 PyPI 获取锁定 SHA-256 的公开源码。每个项目做三轮预先编写的改动。每轮先观察新增需求测试失败，再写指定文件，由不同安装目录中的控制器接手。前两轮局部验证，最后一轮运行上游测试及项目附加测试。以下是本次实测结果，跳过和预期失败均单列。

| 项目 | 通过 | 跳过 | 预期失败 | 警告 | 记录 |
| --- | ---: | ---: | ---: | ---: | --- |
| Click 8.2.1 | 745 | 22 | 1 | 1 | [三轮记录](evidence/release-050/click.json) |
| Packaging 25.0 | 26,954 | 1 | 0 | 6 | [三轮记录](evidence/release-050/packaging.json) |

两个项目均拒绝提前关闭、测试文件变动、删除断言、替换冻结计划及验证后改源码。恢复原件后成功关闭，历史记录保留原验证编号。记录中有源码、验收脚本、测试合同及 26 个核心文件的摘要。交接由[固定改动脚本](../tests/smoke_projects.py) 驱动。以往使用在线模型的试验记录见 [0.4.0](release-0.4.0.zh-CN.md)。

## 复现与发布

下列命令从干净的源码提交运行。按需安装 pytest、mypy==1.18.2、jsonschema 和各宿主 CLI。SDK 复测单独使用 Python 3.10+ 和 mcp==2.3.0，不增加用户运行依赖。外部 Schema 校验和公开项目试验需要网络，后者使用 Python 3.14。旧版升级演练需要本地已有 v0.4.0 对应提交。构建使用 Linux 或 macOS，输出目录必须尚不存在。

```sh
python3 scripts/gen_manifests.py --check
python3 scripts/validate_all.py
python3 scripts/install.py doctor
python3 -m mypy --python-version 3.9 core/
python3 -m pytest tests/unit tests/hooks tests/triggers tests/e2e tests/adversarial -q
python3 tests/check_protocol_schemas.py
python3 tests/smoke_upgrade.py
python3 tests/smoke_claude.py
python3 scripts/smoke_codex.py --marketplace
python3 tests/smoke_projects.py dist/recheck-050
python3 scripts/build_release.py dist/v0.5.0 --check-handoff-core docs/evidence/release-050
python3 tests/smoke_packages.py dist/v0.5.0 --agy
python3 tests/smoke_mcp_sdk.py dist/v0.5.0/*.mcpb
(cd dist/v0.5.0 && shasum -a 256 -c SHA256SUMS)
```

审查修正了 Windows 启动程序查找和 ZIP 文件名归一化、后台市场同步干扰、Hermes 事件映射、跨项目控制器路径以及归档中可能出现的 Python 缓存。扩大类型检查后修正了配置向导取消、宿主环境映射与工作区类型，并要求 SQLite 确认实际新增一条看板消息。全部交接记录已按修正后的核心重跑。安装包验收还覆盖真实的 GitHub 市场来源、解压目录中的 `./` 市场、工具启动和卸载回读。

[主开发 PR #5](https://github.com/Chris-Xie369/orchledger/pull/5)、发布前的修正与 [main 的 CI 作业](https://github.com/Chris-Xie369/orchledger/actions/workflows/ci.yml?query=branch%3Amain) 分别核对六项检查。通过后用合并提交构建五个 ZIP、一个 MCPB 和 SHA256SUMS，复验公开下载。请以 [GitHub Release](https://github.com/Chris-Xie369/orchledger/releases/tag/v0.5.0) 的标签、文件和哈希为准。GitHub 自动生成的 Source code 压缩包由平台另行提供。
