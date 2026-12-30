# OrchLedger 0.5.0 平台与安装规范调研

2026-12-30 UTC。基线为 `5828948`。范围是现有五个宿主、Claude 和 ChatGPT 的桌面使用方式，以及它们依赖的技能、插件与 MCP 标准。官方规范能说明客户端应接受什么，实际结果另记在本版验收记录中。平台滚动更新，以记录中的版本为复测起点。

## 用户应该装什么

要在本机开发项目且需要自动检查，优先选带钩子的插件或原生工具适配器。只查进度、审核测试或使用看板时可选择 MCP。技能解释操作流程。客户端有权禁用技能、服务器或钩子。插件已安装、工具可调用、自动拦截生效需要分别确认。

| 客户端 | 官方入口与边界 | 0.4.0 的差距与本版决定 |
|---|---|---|
| Claude Code、Claude Desktop 的本地 Code 会话 | [安装和范围](https://code.claude.com/docs/en/plugins/install)、[市场](https://code.claude.com/docs/en/plugins/create-marketplace)、[清单](https://code.claude.com/docs/en/plugins/manifest-reference)。同设备本地 Code 会话共享用户级设置。插件市场可用 GitHub 仓库，命令行、会话及桌面入口不同。 | 保留项目市场，更新插件及市场 ID，验证五项技能、两个子代理、四个钩子、插件内 MCP。用插件根目录变量，避免引用仓库外的文件。 |
| Claude Desktop 聊天 | [本地扩展](https://support.claude.com/en/articles/10949351-getting-started-with-local-mcp-servers-on-claude-desktop)、[MCPB 清单](https://github.com/modelcontextprotocol/mcpb/blob/main/MANIFEST.md)。支持扩展的客户端可安装 .mcpb，组织策略可能限制侧载。 | 增加独立 Python 扩展包、声明运行条件和工具边界。手工 STDIO 配置保留为替代方式，不同时启用两份。 |
| ChatGPT 桌面端的本地 Codex、Codex CLI | [插件打包和市场](https://developers.openai.com/plugins/build/plugins)、[钩子](https://learn.chatgpt.com/docs/hooks)、[MCP](https://learn.chatgpt.com/docs/extend/mcp)。根清单的 com.openai 扩展支持钩子，.codex-plugin 仍用于兼容。仓库市场采用 .agents/plugins/marketplace.json，用户需审核钩子。 | 旧安装器只生成配置。新增本地和 Git 市场安装，检查缓存内技能、钩子路径与 MCP。保留手工安装方式。只在同一 Codex 主机、同一配置下共享本地设置。 |
| ChatGPT 网页和云端会话 | [插件可用范围](https://learn.chatgpt.com/docs/plugins)、[工作区导入](https://learn.chatgpt.com/docs/enterprise/plugin-management)、[自定义服务器](https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt)。云端不会直接读取电脑上的 STDIO 配置。 | 本版发布到 GitHub 项目市场和 Releases。未申请公共目录上架，不替组织管理员发布，不开放网络服务。 |
| Antigravity App、CLI | [创建插件](https://antigravity.google/docs/build-plugins/)、[钩子协议](https://antigravity.google/docs/hooks/)。原生插件含 plugin.json 与命名钩子组。App、CLI 对 Agent Plugins 版本支持不同。 | 原生轻量与完整包分别生成、严格校验。避免在同一个根目录放两份互相遮蔽的清单。保留默认轻量安装和升级备份。 |
| OpenCode | [V1 到 V2](https://opencode.ai/docs/build/plugins/migrate-v1)、[服务端插件](https://opencode.ai/docs/build/plugins/server)、[MCP](https://opencode.ai/docs/mcp-servers/)。V2 配置的本地路径应指向目录。 | 保留 V1 文件和 V2 目录两种入口，统一标识，分别用真实 CLI 和脚本化响应试验。 |
| Hermes Agent | [插件](https://github.com/NousResearch/hermes-agent/blob/main/apps/docs/content/en/user-guide/features/plugins.md)、[Shell 钩子](https://github.com/NousResearch/hermes-agent/blob/main/apps/docs/content/en/user-guide/features/hooks.md)、[MCP](https://github.com/NousResearch/hermes-agent/blob/main/apps/docs/content/en/user-guide/features/mcp.md)。Python 插件需 plugin.yaml 及注册代码。配置式 Shell 钩子走 config.yaml，只有 pre_tool_call 支持阻止调用。 | 原有中间 JSON 不能直接当成原生插件。采用官方 config.yaml 配置片段，生成 pre_tool_call、post_tool_call 和 mcp_servers，验证真实输入输出。明确停止条件仍由控制器检查。 |

## 共同标准与选择依据

- [Agent Skills](https://agentskills.io/specification) 规定目录与 SKILL.md，名称、描述、引用和元数据要能跨端读取。五项技能各自包含操作说明，完整流程依赖本地控制器。独立技能包要说明依赖。
- [Agent Plugins](https://agent-plugins.org/specification) 的 [1.0 插件清单](https://agent-plugins.org/schemas/1.0.0/plugin.schema.json) 与 [MCP 清单](https://agent-plugins.org/schemas/1.0.0/mcp.schema.json) 可在多个客户端复用。1.1 引入便携钩子，但宿主支持和事件语义存在差异。选择共同可用的 1.0 布局及宿主原生钩子，按客户端分发，避免未经验证的自动转换。
- [MCP 2026-07-28 变更](https://modelcontextprotocol.io/specification/2026-07-28/changelog)、[版本协商](https://modelcontextprotocol.io/specification/2026-07-28/basic/versioning)、[STDIO](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/stdio)、[工具](https://modelcontextprotocol.io/specification/2026-07-28/server/tools)。新版本按请求携带元数据，支持 server/discover、缓存信息和版本错误，取消旧握手及 ping。兼容 [旧握手](https://modelcontextprotocol.io/specification/2025-11-25/basic/lifecycle) 和 [旧 ping](https://modelcontextprotocol.io/specification/2025-11-25/basic/utilities/ping)。保留标准库实现，按官方 Schema 和真实客户端交叉验证。
- 项目仅通过本地 STDIO 提供工具。避免为自动安装的插件增加任意命令执行、改动范围、自动关闭或消耗模型额度的操作。需要这些操作时走控制器和经审核的项目计划。看板会写 SQLite，发布说明须标明。没有完整协议认证或桌面 GUI 证据时不作对应声明。

## 方案验证

在隔离目录用 Claude Code 2.1.358 和 Codex 0.180.0 实测项目市场可以引用仓库根目录。用 agy 1.6.4 对小样本执行严格验证，原生 .antigravity-plugin 与根清单共存会导致根清单被忽略，根 mcp.json 也不被原生模式读取。采用独立原生发行目录。早期样本只用于选择布局，不能代替正式安装验收。
