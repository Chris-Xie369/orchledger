# OrchLedger 0.3.0 复审与验收

2026-12-22 · 基线 `3e20686` · 本机 macOS 27.2.1 arm64

## 升级时先做什么

1. 保留项目的 `.orch/`。已完成的历史记录仍可读。新版本使用指纹 v3，旧版在途任务须按计划重新运行所有必测命令。用 `status --brief` 查看任务和阶段。
2. Swarm 已在评审时，回到 `EXECUTING`，确认集成分支的全部改动都在计划范围内，再进入 `REVIEWING`。Teamwork 如遇失效的最终审核，用 `teamwork --action reopen-review --milestone <编号>` 重开，完成验证、四项审核及交接。
3. 锁定测试的清单或原始快照丢失时，从可信备份恢复原件。若无法恢复，保留旧账本，结束该次未完成任务，在已知可信的代码与测试上重新立项。
4. [Codex](../adapters/codex/README.md) 需要载入并审核安装器生成的 hook。OpenCode V1 使用 `opencode.json`，V2 使用 `opencode-v2.json`。[旧入口在 V2 下可能被跳过](../adapters/opencode-v2/README.md)。

## 复审发现

| 环节 | 原来会发生什么 | 现在如何检查 |
|---|---|---|
| 计划和证据 | 允许路径中的通配符穿过软链接目录后，Git 忽略的配置变化可能漏检 | 在工作树内按计划路径匹配，检查文件内容，拒绝指向外部或内部账本的匹配。见[回归测试](../tests/unit/test_evidence_integrity.py) |
| 测试基准 | 锁定测试已改动并提交，基准清单损坏后退回 Git 比较，可能误报通过 | 核对原始路径、快照名和摘要。资料不完整时拦截验证和交付 |
| 并行集成 | 分工提交各自合规，集成分支又直接改了禁改文件 | 冻结评审、验证和关闭都核对集成基点到交付提交的完整差异。允许计划内修复。见[集成测试](../tests/e2e/test_headless_workflows.py) |
| 宿主适配 | Codex 可能把拒写交给操作系统处理，任务摘要也没有送入模型请求 | 按[事件协议](https://developers.openai.com/codex/hooks/)返回拒绝原因和模型可见上下文，直接检查本地模型端收到的请求 |
| 角色交接 | 同阶段换计划可能看不到新摘要，频繁回传整份账本 | 摘要包含计划和执行轮次标识，同一会话相同摘要去重。常规成功写入不重复发送成功提示，失败仍有诊断 |

职责仍分三层。技能说明角色如何交接，Python 内核判定任务能否交付，适配器负责翻译事件。宿主自身的权限策略仍然有效。未观察到的外部进程写入无法仅靠工具回调逐笔归因。

## 上下文测量

在临时目录运行 `uv run --no-project --with tiktoken==0.14.0 tests/measure_context.py`。分词器为 `o200k_base`，仅测量 init、scope、两次 phase、verify、close 返回的六段 JSON。重复测量会因临时路径、时间和随机编号略有波动。常规运行和测试无需安装分词器。

| 允许路径数 | 默认输出 Token | 加 --brief 后 | 减少 | UTF-8 字节变化 |
|---|---:|---:|---:|---:|
| 1 | 4,597 | 714 | 84.5% | 13,088 → 1,894 |
| 100 | 10,530 | 704 | 93.3% | 32,907 → 1,896 |

可在 `init`、`status`、`scope`、`delegate`、`phase`、`replan`、`verify`、`audit-tests`、`close` 后加 `--brief`。例如 `verify --brief -- python3 -m pytest`。首次执行和换计划后仍需阅读计划全文。失败时保留完整诊断，磁盘上的证据和默认 JSON 不变。

`owner_session` 和 `delegate_sessions` 记录管理范围。会话恢复由宿主提供。测试显式指定两个线程，规划使用 high，执行使用 medium，按规划、执行、规划、执行的顺序恢复，检查线程身份和摘要。测试不涉及自动选择线程、上下文压缩后的恢复或在线计费。只有服务商返回的缓存读写量、实际输入量与价格才能说明命中率和费用。

## 真实客户端和安装产物

- **Codex CLI 0.177.4**。运行[隔离测试](../scripts/smoke_codex.py)，本地脚本化 Responses 服务收到规划拒写原因。两次恢复分别沿用原线程，每次请求只含一份活动任务摘要。三个系统的逐项结果见 [PR #3 检查](https://github.com/Chris-Xie369/orchledger/pull/3/checks)。
- **OpenCode 1.19.6 和 2.6.7**。在 macOS 使用隔离 HOME 和本地脚本化模型，两版均拒绝规划写入、保留宿主拒绝规则、允许执行期修复。计数为 1，原失败测试转绿，锁定审计通过并完成交付。证据编号分别为 `a1b20617ffef4eea9a2884d78b2a7b29` 和 `58ee7e2a0b494ed6b5ebd22a0999e430`。复跑 `python3 tests/smoke_opencode.py <客户端路径>`，V1 另传 `--v1-sdk <同版本依赖目录>`，该目录须含 node_modules 和 package-lock.json。V2 使用[目录插件入口](https://opencode.ai/docs/build/plugins/migrate-v1)，复用同一套 Python 检查。
- **Antigravity CLI 1.5.31**。轻量、完整、切回轻量均通过严格校验和插件识别，备份完整。实际安装包的 hook 离线检查覆盖读、询问、拒写、范围、摘要去重及补验后关闭。隔离环境新建 ACP 会话要求登录。本轮未重测在线模型触发的真实权限提示。此前 1.5.24 的原生交互见[历史记录](delivery-integrity-and-positioning.zh-CN.md)。
- **Claude Code 和 Hermes**。本轮仅覆盖安装及协议回归。

轻量包构建指纹为 `b1a38c3a7642879863e1858c542b84f9440648cd27cdae13b95a713c076af643`。以下编号取自安装后的控制器在独立 Git 项目中生成的验收记录。

| 场景 | 结果 | 证据编号 |
|---|---|---|
| 被忽略的配置改变后补验 | COMPLETED | `c2d4287c06f545c79448f7b2513fc360` |
| Teamwork 最终里程碑重新审核 | COMPLETED | `eef18d4d955e4559b68b475203daddbc` |
| Swarm 后续提交重新集成 | COMPLETED | `93e2e260ea924973b9b8e5ccb3ef29cd` |

使用 `python3 -m pytest -q tests --junitxml=report.xml -o junit_family=legacy` 可生成带新证据编号的本地记录。执行 `python3 scripts/install.py doctor` 核对当前构建和协议探针。
