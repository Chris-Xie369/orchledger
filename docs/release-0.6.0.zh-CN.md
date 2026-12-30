# OrchLedger 0.6.0 桌面验收记录

2026-12-30 UTC。依据[图形安装调研](platforms-0.6.0.zh-CN.md)和[开发计划](plan-0.6.0.zh-CN.md)。按预发布渠道交付。普通用户路径见[中文 README](../README.zh-CN.md)。

## 真实桌面和宿主

在 Apple 芯片 Mac 上解压本地构建的 ZIP，通过原生窗口选择「隔离试装」。逐一选择六个编程入口，点击安装、检查、再次安装、卸载、再次检查。新增 Claude Chat 后又从新 ZIP 打开窗口，为第七个入口完成相同步骤。七个都显示 0.6.0，移除后显示未发现安装。取消确认后没有安装。首轮试装发现空白用户没有 Codex 目录，修复后用全新临时资料重测。窗口测试使用候选包，独立测试还验证了带中文和空格的安装目录。

| 入口 | 已复核 | 尚未覆盖 |
| --- | --- | --- |
| ChatGPT 本地 Codex | 桌面附带的 0.180.0-alpha.5.1 实际注册、加载五个技能、四个钩子和八个工具。独立测试在临时用户中审核测试钩子，确认规划拒写、角色恢复、卸载后钩子移除 | 登录后的 Plugins 页面和真人对话，非默认目录 |
| Claude Code | 桌面配套 2.1.325 读取真实安装列表、五个技能、两个代理，MCP 连接、空闲放行、规划拒写、卸载 | 登录后的 Code 页和真人对话 |
| Claude Desktop 聊天 | MCPB 2.1.2 清单通过。官方 Python SDK 2.3.0 用两种握手逐个调用八个工具，服务使用包内程序 | 19.56994.1 已关联文件却未出现安装确认。官方解包工具保留执行权限，客户端内加载与授权后对话未验证 |
| Antigravity | agy 1.6.4 严格校验通过，五个技能、规则和原生钩子。该包不注册 MCP | 客户端实际触发和图形权限提示 |
| OpenCode | 1.19.6 和 2.7.0 真实进程配合本地模拟模型，规划拒写、权限拒绝、允许执行和结项 | 桌面 UI、其他版本、非默认配置 |
| Hermes Agent | 1.1.2 配置解析和真实 Shell 钩子运行器，空闲、读取、三种违规改动 | 桌面 UI、在线模型，Windows 不提供该入口 |

Claude 的 Plugins 页面还显示了日常资料中早期安装的旧市场。只查看，未上传插件、移除市场或更改日常配置。新增 Claude Chat 入口按当前用户的标准路径合并 `claude_desktop_config.json`。Mac 在 `~/Library/Application Support/Claude` 下，Windows 在 `%APPDATA%/Claude` 下。仅管理一个服务，保留后来更新的其他偏好。系统设置重定向等特殊情况可能不支持。

真实程序测试采用临时用户、模拟请求或本地回环模型，不花费用户模型额度。图形安装器不会自动批准钩子。应用自行检查来源目录、客户端注册或配置文件、控制器版本和 MCP 版本调用。客户端最终能否使用还取决于权限和当前会话。真实宿主测试中对规划阶段拒写的检查与普通聊天扩展无关。

## 保护和限制

- 仅默认的当前用户目录。安装记录和备份保存在 `~/.orchledger/desktop/`，备份可能包含原配置中的敏感内容，请妥善保护。Antigravity 放在 `~/.gemini/config/plugins/orchledger`。OpenCode 使用 `~/.config/opencode/opencode.json`，Hermes 使用 `~/.hermes/config.yaml`。已修改的配置或文件、符号链接、同名市场、重叠钩子或旧部署可能让安装或卸载停止。第三方软件也可能在运行时改写设置，安装前请暂停相关任务。
- 桌面安装器不接管旧版手工安装。升级回归用原有脚本分别从 0.4.0、0.5.0 保留进行中的任务、配置、备份与验证凭据。卸载不移除项目账本。发生异常中断时保留现场和恢复目录，避免强行覆盖。
- 桌面程序和扩展没有可信发布者签名。Mac 使用本地签名，无公证。系统、组织策略或客户端版本可能限制加载。没有在公共商店上架。Windows 与 Linux 的自动化检查不等于用户实机安装。Linux 依赖兼容的系统图形库、解压工具保留执行权限，且没有原生 ChatGPT 或 Claude Desktop 的验收结论。自带运行环境用于 OrchLedger，项目自身的测试命令、Git 工作树等仍依赖开发环境。

## 复核和交付

- 构建者在 Python 3.12 独立环境安装 `desktop/requirements.txt` 后执行 `python desktop/build.py <新目录>`。用 `python tests/smoke_desktop.py <该目录>` 在空搜索路径下检查安装、检查、更新、卸载、配置恢复、项目记录和拒写。Mac 可附加 `--clients --agy <本机绝对路径>`。在使用桌面配套程序的测试中，临时资料不会写入日常客户端。
- 设 `ORCHLEDGER_TEST_PAYLOAD` 指向构建下的 `payload` 后运行 `scripts/smoke_codex.py --marketplace` 和 `tests/smoke_claude.py`。设 `ORCHLEDGER_DESKTOP_ARCHIVE` 指向 `payload.zip` 复测 OpenCode 和 Hermes。`tests/smoke_mcp_sdk.py` 从独立 MCPB 读取入口。具体平台命令见 [CI](../.github/workflows/ci.yml)。
- [Click 8.2.1](evidence/release-060/click.json) 和 [Packaging 25.0](evidence/release-060/packaging.json) 在本次核心上重新完成交接。发布前执行 `python scripts/build_release.py dist/v0.6.0 --check-handoff-core docs/evidence/release-060`，对照核心摘要。将通过的同一 main 提交的三个系统安装器和两个独立扩展合并到发布目录，重新生成全量 SHA256SUMS。
- [PR 与 main 检查](https://github.com/Chris-Xie369/orchledger/actions/workflows/ci.yml) 分别按提交核对，公开后复核[发布附件](https://github.com/Chris-Xie369/orchledger/releases/tag/v0.6.0)和校验值。
