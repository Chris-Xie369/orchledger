# Superpowers 调研与 OrchLedger 上架清单

2026-12-30 · [改造方案与验收标准](plan-0.7.0.zh-CN.md)。以下是调研时的拟议渠道。实际提审状态以对应审核单为准。

本文保留改造前的调研和建议。v0.7.0 实际支持范围请看[验收记录](release-0.7.0.zh-CN.md)、[安装手册](guide.zh-CN.md)和[审核进度](https://github.com/Chris-Xie369/orchledger/issues/11)。

## Superpowers 实际交付了什么

固定检查 [obra/superpowers 7.1.0，522986d](https://github.com/obra/superpowers/tree/522986dabe61efd8bee711a6ffe30df679cf6195)。[安装说明](https://github.com/obra/superpowers/blob/522986dabe61efd8bee711a6ffe30df679cf6195/README.md#installation)要求在各宿主分别安装。没有要求用户先装一个跨平台桌面管理器。下表描述仓库实现，不代表所有市场线上版本都与 main 相同。

| 实物 | 可借鉴的做法 |
| --- | --- |
| [skills/](https://github.com/obra/superpowers/tree/522986dabe61efd8bee711a6ffe30df679cf6195/skills) | 15 个技能目录。using-superpowers 引导选用技能。从构思、写计划到测试、调试、评审、验证和收尾，都用可触发的工作场景表达。OrchLedger 复用自己的五个技能，避免照搬 15 项 |
| [hooks/](https://github.com/obra/superpowers/tree/522986dabe61efd8bee711a6ffe30df679cf6195/hooks) | 在支持的宿主会话开始时引导加载技能。它与本项目的前置拒写、完成判定作用不同。不能从“有钩子”推出两边提供相同保证 |
| [Claude](https://github.com/obra/superpowers/tree/522986dabe61efd8bee711a6ffe30df679cf6195/.claude-plugin) 和 [Codex](https://github.com/obra/superpowers/tree/522986dabe61efd8bee711a6ffe30df679cf6195/.codex-plugin) | 插件清单描述能力，市场清单描述去哪里取插件。Claude 源码内的 superpowers-dev 是开发市场，普通用户走官方市场或单独的 [Superpowers 市场](https://github.com/obra/superpowers-marketplace)。Codex 有仓库市场清单与官方目录两条路径 |
| [Codex 打包脚本](https://github.com/obra/superpowers/blob/522986dabe61efd8bee711a6ffe30df679cf6195/scripts/package-codex-plugin.sh) | 从指定 Git 版本构建，默认 ZIP。清单、技能、资产和少量文档直接放压缩包根层。排除其他平台清单、钩子、测试、开发文档，移除 hooks 声明，补齐并检查技能的 agents/openai.yaml。它依赖先前官方包的元数据，我们应在仓库维护自己的元数据，保证干净环境可重建 |
| [OpenCode](https://github.com/obra/superpowers/blob/522986dabe61efd8bee711a6ffe30df679cf6195/.opencode/INSTALL.md)、[Hermes](https://github.com/obra/superpowers/tree/522986dabe61efd8bee711a6ffe30df679cf6195/.hermes-plugin)、[package.json](https://github.com/obra/superpowers/blob/522986dabe61efd8bee711a6ffe30df679cf6195/package.json) | JS 导出、Hermes Python 注册、Pi 扩展分别适配宿主，引用同一个 skills 目录。项目仍有脚本和特定运行环境。参考结构，不直接执行或复制其脚本。[许可证为 MIT](https://github.com/obra/superpowers/blob/522986dabe61efd8bee711a6ffe30df679cf6195/LICENSE)，若后续复用代码需保留声明 |

### v0.6.0 的实际差距

- v0.6.0 本地实物中，技能 ZIP 为 22,120 字节，源码插件 ZIP 为 145,278 字节。三个独立安装器合计 101,570,679 字节，另有两套含解释器的聊天扩展。文件小不能证明能独立使用，五个 SKILL.md 都提到了控制器。[旧版 mcp.json](https://github.com/Chris-Xie369/orchledger/blob/v0.6.0/mcp.json) 也直接启动 python3。
- [Claude 市场](https://github.com/Chris-Xie369/orchledger/blob/v0.6.0/.claude-plugin/marketplace.json)和 [Codex 仓库市场](https://github.com/Chris-Xie369/orchledger/blob/v0.6.0/.agents/plugins/marketplace.json)都已有条目，来源均为 `./`。此前在临时资料中已用两个原生插件管理器从 Git URL 安装、读回五个技能并卸载。Git 地址是项目市场来源，不是公共商店详情链接。没有验证跨所有客户端的一键 URL。
- 本轮 Claude Code 2.1.358 执行 `claude plugin validate . --profile directory --strict` 返回 0，建议补一行安装命令。本地预检不检查所有审核政策。Antigravity 校验根目录显示 5 技能、0 钩子，提示清单兼容和图标问题。专用 full ZIP 能识别钩子。Hermes 尚无原生插件入口。其余对标平台为文档和源码核查，没有逐一实际安装。

## 现有平台怎么装、怎么提审

### ChatGPT 与 Codex

- **用户**　Superpowers 在 Codex 的 Plugins 中可点 +。ChatGPT 与 Codex 共享[公共目录](https://developers.openai.com/plugins/build/plugins)，仓库及个人市场另算。[ChatGPT 网页导入 ZIP](https://help.openai.com/en/articles/20001256-plugins-in-chatgpt)受工作区权限限制，副本不会跟随原作者更新。未上架时，已加载仓库的本地用户选市场来源，CLI 可用 `codex plugin marketplace add Chris-Xie369/orchledger` 再执行 `codex plugin add orchledger@orchledger-marketplace`。
- **提交**　第一选择为长期独立的纯技能版。按[打包规范](https://developers.openai.com/plugins/build/plugins)保留一个有效的根清单和技能目录。去掉 MCP 与依赖本机的钩子声明，核对默认提示、图标、支持地址与许可。由已验证的个人或企业身份、组织所有者或获 Apps Management Write 权限的成员进入 [OpenAI 提交门户](https://platform.openai.com/plugins)，选 Skills only、上传 ZIP、处理自动检查、填写目录展示和审核材料、提交、获批后选择发布。[提交规则](https://developers.openai.com/plugins/deploy/submission)
- **发布资格**　[ChatGPT 帮助中心](https://help.openai.com/en/articles/20001256-plugins-in-chatgpt)说明纯技能公共提审目前只向部分发布者开放。个人 ZIP 导入、开发者身份验证和公共提交资格需要分开核对。
- **先选清楚**　目前不能给已有纯技能条目追加 MCP。若要求公共条目从一开始就有本地 MCP，先联系 OpenAI 代表取得合作伙伴白名单，再在首包声明本地服务。若只是技能必须本地执行，按规范设 requires_local_executor，不会因此获得 MCP 资格。不把项目目录改成公网服务。[桌面专用提交](https://developers.openai.com/plugins/deploy/desktop-only)

### Claude Code、Claude 桌面与普通聊天

- **用户**　Superpowers 可从 claude-plugins-official 安装。OrchLedger 在有相应入口的桌面端用 Plugins → Add → Add marketplace 添加 `https://github.com/Chris-Xie369/orchledger.git`。Claude Code 可用 `/plugin install orchledger --marketplace Chris-Xie369/orchledger`。v0.6.0 的仓库版需要 Python。[安装规则](https://code.claude.com/docs/en/plugins/install)
- **提交**　使用符合条件的付费 Claude 账号，确认 GitHub 仓库权限。在 [Claude 开发者门户](https://claude.ai/directory/manage)选择插件，填仓库、插件路径、跟踪分支或标签。建议为官方渠道建只含技能和素材的独立目录。对同一提交运行严格校验，确认门户读取范围，处理检查、展示和测试材料，再提交审核。按跟踪分支或标签更新，变更后重新验证。[操作步骤](https://claude.com/docs/plugins/submit)
- **限制**　未获 Verified 的组织提交含钩子或本地 MCP 的插件会被拒。获批也要分别核对各客户端的实际组件支持。目录、私有 Git 市场和桌面 MCPB 是不同渠道。实机 19.56994.1 没有显示 Extensions 菜单，双击 MCPB 未出现确认。停止为它另造安装器。[官方发布说明](https://code.claude.com/docs/en/plugins/publish)

### Hermes Agent

- Superpowers 用 `hermes plugins install obra/superpowers --enable`。v0.6.0 通过 YAML 配置接入，不要提前公布同类命令。先验证目标 Hermes 版本能加载的原生布局，优先使用 plugin.yaml 配合可移植 plugin.json。确需 Python 扩展时用当前公开 SDK，不能照抄老式注册逻辑。确认技能发现、禁用、授权和升级行为。
- [官方目录规则](https://github.com/NousResearch/hermes-agent/blob/main/apps/docs/content/en/developer-guide/plugins/catalog-submission.md)要求校验可加载的提交。隔离环境运行 `hermes plugins validate <目录> --install-deps`，Python 方案再查 `--require-sdk`。由项目所有者或主要贡献者向 NousResearch/hermes-agent 提交单文件 `plugin-catalog/orchledger.yaml` PR，固定完整 40 位 SHA、带引号版本和必要的 subdir。按[条目规范](https://github.com/NousResearch/hermes-agent/blob/main/plugin-catalog/README.md)披露权限、依赖、外联及生成代码等。禁止自更新和捆绑编译二进制。更新另提 SHA 变更 PR。列入社区目录不等于官方背书。

### Google Antigravity

- Superpowers 支持 `agy plugin install https://github.com/obra/superpowers`。本项目先保留已验证的专用格式，不能直接把 URL 换成自己的。用 `agy plugin validate --strict` 校验最终包，补齐名称、显示名、说明、版本、作者、标志、建议提示和 README。自测本地安装、列表、更新、卸载，解决所有相关警告，检查同名内置技能冲突。
- 按[发布清单](https://antigravity.google/docs/build-plugins/)进入[合作伙伴申请表](https://forms.gle/2EX5RFYPoJe1UgxR9)。文档已确认该入口，本轮未能读取表内字段。提交审核通过后在 [Marketplace](https://antigravity.google/docs/marketplace/) 核对名称、图标和添加按钮。

### OpenCode

- Superpowers 的 [V1 与 V2 安装说明](https://github.com/obra/superpowers/blob/522986dabe61efd8bee711a6ffe30df679cf6195/.opencode/INSTALL.md)分别使用 plugin 与 plugins。OrchLedger 可复用现有两代 JS 适配器，增加 package.json 与正确导出，先在 npm 包或 Git 子目录安装测试，再发布已核实可用的包名。V2 的候选入口为 `opencode plugin add github:Chris-Xie369/orchledger`，仅在仓库根具备可加载入口后才可对用户公布。
- [官方分发方式](https://opencode.ai/docs/build/plugins)为 npm 等原生包来源。[桌面插件开关](https://opencode.ai/docs/plugins/)仅控制 UI 部分，不能据此判断服务端检查是否已停用。此次未查到等价的官方商店投稿流程。没有经过验证的图形入口时，标明只支持相应开发者渠道。

## Superpowers 的其他平台

下列是扩展候选，并非 OrchLedger 已支持清单。安装方式参考上述固定版本 README。无公开投稿证据的渠道只提供原生分发，不承诺上架。

| 平台 | Superpowers 入口 | OrchLedger 后续渠道 |
| --- | --- | --- |
| Cursor | 市场搜索或 `/add-plugin superpowers` | 生成 Cursor 清单，按[发布条款](https://cursor.com/marketplace-publisher-terms)从[申请页](https://cursor.com/marketplace/publish)送审 |
| Gemini CLI | extensions install 加仓库 URL | 根层 gemini-extension.json，公开仓库加 gemini-cli-extension 主题，等[图库自动索引](https://geminicli.com/docs/extensions/releasing/)并核验 |
| GitHub Copilot CLI | 添加作者市场，再按名称安装 | 先测试市场兼容。向 [awesome-copilot](https://github.com/github/awesome-copilot/blob/main/CONTRIBUTING.md)走外部插件 issue 表单，固定不可变版本，不直接改 external.json |
| Grok Build | xai-official 官方市场 | 按[贡献指南](https://github.com/xai-org/plugin-marketplace/blob/main/CONTRIBUTING.md)提索引 PR，在 .grok-plugin/marketplace.json 添加单个来源 |
| Kimi Code | 内置市场或 /plugins install 加仓库 URL | 验证 .kimi-plugin 后提供 Git 地址。[公开投稿讨论](https://github.com/MoonshotAI/kimi-code/issues/1566)不能视为官方受理入口 |
| Devin CLI、Factory Droid | Devin 用 owner/repo，Droid 添加项目市场后安装 | 先测试各自的清单、安装和更新。尚未核实开放的官方投稿渠道 |
| Pi | pi install 加 Git 来源，package.json 声明技能和扩展 | 先按 Pi 包结构提供 Git 来源，另行核查[包目录](https://pi.dev/packages)收录 |
| Qwen Code | 使用 Claude 市场兼容安装 | 复用仓库市场，按[扩展发布说明](https://qwenlm.github.io/qwen-code-docs/en/users/extension/extension-releasing/)发布 |
| Muse | 本地目录安装后单独 approve | 先验证清单、权限与更新，再按[市场文档](https://meta-models.github.io/muse-code-sdk/next/guides/plugins/concepts/marketplaces-and-updates/)管理来源 |

## 提交前准备

每个目标各留一张记录。至少包含仓库和固定版本、负责人及发布权限、许可证、简短中英文说明、图标、三条真实用例、需要的权限和理由、数据流、隐私与支持地址、变更记录、安装和卸载证据。平台要求的演示、测试账户或审核资料再单独补。不要提交密钥或用户项目。公开链接只有在获批且普通账号实测能安装后才放上首页。
