# OrchLedger 0.6.0 桌面安装调研

2026-12-30 UTC 核对。以 0.5.0 的五个宿主和两种桌面聊天入口为范围。用户已装好目标客户端。下面把官方提供的入口和我们自己的交付方案分开。按钮名称、组织策略与版本可能不同。

## ChatGPT 和本地 Codex

- [用户指南](https://learn.chatgpt.com/docs/plugins)与[帮助中心](https://help.openai.com/en/articles/20001256-plugins-in-chatgpt)描述了侧栏 Plugins → 搜索 → 详情 → + 或 Install plugin → 按需授权 → 新会话。个人 ZIP 的 Add ZIP file 是有权限时的网页导入入口。它不会把本地进程放到云端运行。
- [插件打包](https://developers.openai.com/plugins/build/plugins)明确区分公共目录、个人和仓库市场。桌面可识别 `.agents/plugins/marketplace.json`，本地安装会复制到宿主缓存。[工作区管理员](https://learn.chatgpt.com/docs/enterprise/plugin-management)可导入 GitHub 市场，成员按策略安装。项目发布在 GitHub 不代表已上架。
- [本地 MCP 公开提交](https://developers.openai.com/plugins/deploy/desktop-only)目前限获准合作伙伴。插件附带的[钩子](https://learn.chatgpt.com/docs/hooks)要求逐项审核，定义变化需重新信任。网页安装不能部署本地钩子。不能承诺上传 0.5.0 的 ZIP 就得到完整插件。
- 本版针对本地 Codex，图形安装器优先找桌面配套程序，在后台注册本地市场并安装，随后读取已安装列表。找不到可用程序就报告限制。配套程序的位置属于实测的兼容细节，可能随版本变化。不会模拟点击信任，也不会把插件装到公共目录。

## Claude Desktop

- [Claude Code 安装说明](https://code.claude.com/docs/en/plugins/install)列出本地 Code 页的 + → Add plugins 或 Plugins → Browse plugins。可选择作用范围，同机本地会话共享用户级设置。[官方示例](https://learn.chatgpt.com/learn/developers-codex-plugin)还展示在 Claude 设置的 Plugins 中用 Add Marketplace 添加 GitHub 来源。此入口需要可用市场、权限与相应客户端版本。面向本机安装使用带运行环境的本地市场，避免要求用户安装 Git 或准备仓库。
- [普通聊天的桌面扩展](https://support.claude.com/en/articles/10949351-getting-started-with-local-mcp-servers-on-claude-desktop)支持从扩展目录安装，或从 Settings → Desktop app → Extensions → Manage → Advanced settings → Install Extension 选择 MCPB。按[清单标准](https://github.com/modelcontextprotocol/mcpb/blob/main/MANIFEST.md)用 binary 启动本机程序。只提供工具，组织可以禁用自定义扩展。签名和公共上架各有审核要求。

### 实机复核后的调整

Mac 上 Claude Desktop 19.56994.1 的 Plugins → Add → Upload plugin 接受插件 ZIP、.plugin 或技能文件。Add marketplace 要求 Git 地址。Desktop app 页面未显示 Extensions。访达确认 .mcpb 默认由 Claude 打开，但双击和系统打开都未观察到安装提示。Developer 页仍有 Local MCP servers。按 [MCP 官方桌面接入指南](https://modelcontextprotocol.io/docs/2026-07-28/develop/build-server)另提供 Claude Chat 按钮，仅登记本地 `mcpServers.orchledger`，完全退出客户端后再使用。保留独立扩展给支持它的版本，禁止两条路径同时启用。

## 其他宿主

| 宿主 | 官方图形入口、约束与方案 |
| --- | --- |
| Antigravity 桌面 | [Plugins → Marketplace](https://antigravity.google/docs/marketplace/) 可浏览并点击 +，Installed 中开关和卸载。[自定义插件](https://antigravity.google/docs/plugins/)可放到项目 `.agents/plugins/` 或用户 `~/.gemini/config/plugins/`。用独立的用户插件目录，保留原生钩子和五个技能。仅移动端不能部署本机程序。 |
| OpenCode | [Desktop 扩展页](https://opencode.ai/docs/plugins/)的开关只管桌面 UI。[服务端插件](https://opencode.ai/docs/build/plugins/server)涉及工具钩子，[V1 与 V2 入口不同](https://opencode.ai/docs/build/plugins/migrate-v1)，[MCP](https://opencode.ai/docs/mcp-servers/)使用配置。安装器需要区分两代，不改变用户已有的其他插件。 |
| Hermes | [插件和发现](https://github.com/NousResearch/hermes-agent/blob/main/apps/docs/content/en/user-guide/features/plugins.md)按用户或配置档管理，默认不启用第三方插件。我们的[Shell 钩子](https://github.com/NousResearch/hermes-agent/blob/main/apps/docs/content/en/user-guide/features/hooks.md)及 [MCP](https://github.com/NousResearch/hermes-agent/blob/main/apps/docs/content/en/user-guide/features/mcp.md)属于配置式接入。仅 pre_tool_call 可拦截，仍由用户授权。不能把复制一个插件目录当作启用。 |

## 共同限制

[PyInstaller](https://pyinstaller.org/en/stable/operating-mode.html)可把解释器和库打入分平台程序，[许可例外](https://pyinstaller.org/en/stable/license.html)允许随应用分发。只在构建环境安装打包工具。安装 OrchLedger 不应另装 Python，运行用户项目自己的测试仍可能需要项目依赖。不同系统及处理器分别构建，不依赖跨平台模拟。

[Apple 下载应用检查](https://support.apple.com/en-us/102445)会检查 Developer ID 与公证。本机没有找到可用的 Developer ID Application 身份。开发构建可验证安装逻辑，不能代替带下载隔离标记的正式系统放行。发布时标明签名状态，不指导关闭系统保护。没有平台准入、签名材料或登录权限时，按实际测试范围列明未验证项。
