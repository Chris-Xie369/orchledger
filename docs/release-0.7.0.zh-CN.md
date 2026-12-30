# v0.7.0 验收记录

2026-12-30 · [改造方案](plan-0.7.0.zh-CN.md) · [升级说明](migration-0.7.0.md) · [上架规范](platforms-0.7.0.zh-CN.md) · [发布和校验值](https://github.com/Chris-Xie369/orchledger/releases/tag/v0.7.0)

[收尾审查](closeout-0.7.0.zh-CN.md) · [发行文件与校验值](evidence/release-070/artifacts.json) · [各平台提审进度和发行验证](https://github.com/Chris-Xie369/orchledger/issues/11)

## 正式版复核

[发布 PR](https://github.com/Chris-Xie369/orchledger/pull/10) 与[合并后的主分支](https://github.com/Chris-Xie369/orchledger/actions/runs/52777922819)各 6 项通过。[标签 v0.7.0](https://github.com/Chris-Xie369/orchledger/tree/v0.7.0) 指向 `66e6043dc5e939ba4cab16074c6acd7278a9cef1`。7 个 ZIP 和校验清单都经公开链接回下载，逐字节比对一致。五技能插件 11,013 字节，与桌面实测候选版相同。附[校验清单](https://github.com/Chris-Xie369/orchledger/releases/download/v0.7.0/SHA256SUMS)。

**ChatGPT 网页版**　实测个人账号从[插件页](https://chatgpt.com/plugins)上传未解压的发行 ZIP，详情显示 0.7.0 和全部五项。点击连接，刷新后仍能试用。在临时聊天中指定 OrchLedger 并提供虚构的 Meadow M-17 交接摘要。回答指出打印按钮未实现、键盘导航未测、缺代码和测试日志，不能通过验收。随后断开并删除测试副本，搜索结果恢复为空。未读取本机项目。此测试只验证网页版的插件引用和回答，未核对模型内部选中了哪条技能。

**正式仓库安装**　Claude Code 与 Codex 从完整 URL 和手册简写各安装一次。Gemini CLI、Pi、Grok 和 OpenCode V2 从标签安装。Copilot 和 Factory Droid 使用作者市场。Hermes 从正式提交的子目录安装。Qwen Code 可添加、移除市场，能列出五项，完整仓库来源会跳过无路径条件的开发规则。所有上述客户端均完成卸载。OpenCode V2 核对五个技能正文一致，卸载后只保留三个宿主内置技能。

**直接安装复核**　Kimi Code 2.12.0 在对话框用版本链接安装，读回正式提交和一个技能目录，内含五份一致的技能文件。禁用、启用、移除通过。客户端保留已下载的文件。单独试装 ChatGPT 插件 ZIP 时因缺少 Kimi 清单被拒，改用版本链接后恢复。Muse Code 1.5.5 从 Git 添加项目市场，五个技能均有效，正文相同，开关、刷新、更新、卸载和移除市场通过。Qwen Code 0.35.0 从插件 ZIP 链接直接安装，识别为 AgentPlugins，五项正文相同，禁用、启用、移除通过。以上未调用在线模型。

**官方收录**　[Copilot #7649](https://github.com/github/awesome-copilot/issues/7649)、[Grok #3083](https://github.com/xai-org/plugin-marketplace/pull/3083)、[Hermes #179978](https://github.com/NousResearch/hermes-agent/pull/179978) 均已送审。Hermes 的全目录结构和固定提交检查通过。另跑上游 92 份测试文件，2,529 通过、207 跳过、1 项 macOS 模拟应用路径断言失败。同样问题在未加入条目的原始提交 `69f5f623` 可复现，已在申请里披露。仓库已添加 Gemini CLI 要求的索引主题。后续状态只在[进度页](https://github.com/Chris-Xie369/orchledger/issues/11)维护。

## 交付边界

Claude 和 Codex 的项目市场指向 `plugins/orchledger` 的 15 个静态文件。通过仓库根目录安装的客户端可能下载完整源码。基础版包含五个技能，不自动启动脚本、钩子、代理或服务。独立安装器及其构建和上传步骤已移除。历史标签和附件保留供旧用户迁移。[本地增强版](../adapters/local/README.md)单独提供控制器、钩子与 MCP。

以下为 macOS arm64 上的候选验证。临时用户中的真实客户端、桌面内置引擎、受控模型响应和在线模型分别记录。没有用命令行结果推断图形界面通过，也没有把项目市场计为公共目录收录。

| 客户端 | 验证内容 |
| --- | --- |
| Claude Code 2.1.358、Codex 0.180.0 | GitHub 候选分支安装和更新，本地市场从 0.5、0.6 升级。逐文件核对安装内容，移走 PATH 上的 Git、Node、Python 后检查五个技能，禁用、启用、重开进程、卸载 |
| Claude 桌面内置 2.1.325、ChatGPT 内置 Codex 0.180.0-alpha.5.1 | 两个内置引擎在临时目录加载项目市场，分别实调五个技能，核对 10 次请求包含对应完整正文，未写测试项目。使用本机模拟端点 |
| Hermes Agent `bfbc6ad4` | 可移植目录校验，从 Git 子目录安装，读取五个技能，禁用、启用、卸载。无 Python 插件入口 |
| OpenCode 1.19.6、2.7.0 | V1 本地入口，V2 Git 插件管理器。按实际客户端技能列表确认五项。V2 异步注册需等列表就绪 |
| Antigravity 1.6.4 | 独立技能、增强控制器、完整包分别执行 `agy plugin validate --strict` 并在临时用户安装、列出和卸载 |
| Copilot CLI 1.0.129、Gemini CLI 0.74.1、Qwen Code 0.35.0 | Copilot 本地市场报告安装五个技能。Gemini 走 Git 扩展，Qwen 走本地扩展。检查安装文件、禁用、启用和卸载。Qwen 登录后的模型未测 |
| Pi 1.12.0、Grok Build 1.0.122、Kimi Code 2.12.0 | Pi 从 Git 与本地安装，RPC 均返回五个技能，卸载后列表为空。Grok 校验本地目录，Git 根路径识别一个技能目录，官方索引得到五项，禁用、启用、移除通过。子路径安装报告零个技能目录，未推荐。Kimi 在 `/plugins` 界面安装本地清单，读回版本与五份技能文件。禁用、启用、移除后列表为空，客户端保留缓存。未调用这些平台的在线模型 |

### 桌面点击实测

Claude 20.10192.1 的 Code 模式通过 **Plugins → Add → Add marketplace** 添加候选提交 `42669a0` 的临时 Git 分支，Sync 后点 Add。可见五个技能、15 个文件、版本 0.7.0。退出重开后，`/orchledger:` 仍显示五项。用界面选中 orchestrator，指定只读一份虚构的 `HANDOFF.md`。回答正确识别 Meadow / M-17、打印按钮未实现、macOS 键盘导航未验证。复查目录只有原交接单，内容不变。禁用开关为 off，重新启用后可再次禁用。移除插件，移除临时市场，既有市场及默认目录保留。界面会截短带斜杠的分支名，使用仓库默认分支或单段标签。

ChatGPT 26.1218.102019 只验证了内置编程引擎，未完成界面点击验收。Antigravity 桌面市场尚未搜到项目。Cursor 官方 JSON Schema 校验通过，未验证实际安装。Devin 3000.18.13 本地安装要求先登录。

### 其他客户端

Muse Code 1.5.5 检查本地技能包时有效能力恰为五个技能、运行时能力为空。更新、禁用、启用和移除后读回符合预期。Factory Droid 0.216.0 通过本地市场安装，五份正文逐字节相同，更新、卸载和移除市场通过。两者均未使用在线模型。

### 技能行为

通过 Claude Code 分别调用五条技能命令，使用合成案例，无项目文件、无工具权限。在线模型给出的结果为一次抽样，模型和提示变化可能影响回答。

| 技能 | 两个正例 | 应避免的误判 |
| --- | --- | --- |
| route | 接手并看状态 → orchestrator，里程碑验收并看状态 → teamwork | 拼写修正、解释循环直接回答 |
| orchestrator | 项目或任务编号不符且旧写入者还在时暂停，源码及测试更改后标为未验证 | 空项目不编造进度，无读取权限不判定通过 |
| boost | 并发偶发故障与串行对照，两处同时变化时分开复现 | 解释死锁概念无需启动排障 |
| swarm | 无隔离时按顺序做，两个改动共享文件时先确定单一负责人 | 解释线程无需分工 |
| teamwork | 缺集成测试、旧计划失效均列出阻塞项 | 单项任务交给 orchestrator，不能把提审当成已上线 |

`route` 的 12 个分流场景含直接回答 4 个，其他四条路径各 2 个。命令触发、正文传输和回答人工核对各自独立，未评估任意自然语言下的自动命中率。

### 本地增强与迁移

- 删除前，旧版 21 项桌面测试和 7 条安装、检查、重装、卸载路径均通过。使用 0.6 的既有载荷，保留用户配置。旧版发布保留在原标签。已先发布[迁移通知](https://github.com/Chris-Xie369/orchledger/issues/9)。
- 0.4、0.5、0.6 升级分别保留进行中任务、设置及本地修改。内容变化时拒绝旧凭据，恢复原内容后凭原记录关闭任务。保留改动后重新验证的场景见下方跨端交接测试。
- 用本机受控响应驱动两个真实客户端。Codex 创建 `trial-ae608d60fa0f43888d3ee75a1faefe00`。Claude Code 在规划时拒写，授权后执行并验证。原 Codex 会话重新收到同一编号与 `REVIEWING`，拒绝过期凭据。Claude 重验，Codex 结项。
- 官方 Python MCP SDK 2.3.0 通过两版协议实调八项工具。OpenCode 两代和 Hermes 的可选钩子单独测试。
- [Click 8.2.1](evidence/release-070/click.json) 745 通过、22 跳过、1 预期失败。[Packaging 25.0](evidence/release-070/packaging.json) 26,954 通过、1 跳过。打包时比对两份记录及源码、两个增强包内的 26 个核心模块。

## 审查和复测

审查基准为 `v0.6.0...666844c`。本地 686 项测试通过，26 个模块类型检查通过，14 个宿主钩子探针通过。GitHub 的 ARM 运行器因资源不足未领取首轮任务。改用 macOS 26 Intel 做云端检查，保留全部步骤。本机 Apple 芯片另跑 Python 3.12、Codex 0.177.4 和 0.180.0 的同组测试。

### Standards

硬性违规 0 项。已处理 3 条维护建议。OpenCode 从生成清单读取完整描述，市场和压缩包共用技能文件清单，插件安装测试提取来源和开关检查并合并重复更新步骤。Antigravity 三包严格检查在带有实际客户端的机器运行。

### Spec

已处理 4 项问题。接手意图按分句识别并测试否定句。五个技能分别有正文实调和模型样例。交接回程恢复原 Codex 线程。本地增强包逐文件比较清单、钩子和附带资源，增加混入脚本、链接、篡改与多余文件回归。

### 复测命令

复现发布时的结果请在 `v0.7.0` 标签运行。主分支的控制器复测记录保存在 `docs/evidence/current`。需要对应的开发和测试工具。运行步骤及固定客户端版本见 [CI](../.github/workflows/ci.yml)。打包使用干净的 Git 提交及全新输出目录。

```sh
python3 scripts/gen_manifests.py --check
python3 scripts/validate_all.py
python3 scripts/install.py doctor
python3 -m pytest tests/unit tests/hooks tests/triggers tests/e2e tests/adversarial -q
python3 tests/smoke_market.py --ref v0.7.0 --bare
python3 tests/smoke_skills.py
python3 tests/smoke_cross_host.py
node tests/smoke_opencode_skills.mjs
python3 scripts/build_release.py dist/recheck-070 --check-handoff-core docs/evidence/release-070
python3 tests/smoke_packages.py dist/recheck-070 --agy
python3 tests/smoke_mcp_sdk.py dist/recheck-070/*-local.zip
```

发布以 PR 及合并后 main 同一版本各六项检查、标签指向、公开附件回下载和哈希为准。各商店是否可搜索，以实际目录和审核单为准。
