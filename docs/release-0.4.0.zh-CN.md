# OrchLedger 0.4.0 发布前验收

2026-12-23 UTC · macOS arm64 · 候选版本 · 基线 v0.3.0

这次验收关注三件事。不同角色能否持续修改真实项目，换宿主后能否认出同一份工作，证据失效时能否拦住交付。智能压缩继续作为可选功能。没有增加缓存专项压力测试。

## 升级与回退

1. 保留项目里的 `.orch/`。先在旧版本运行 `status --brief`，记录任务编号和阶段。停止旧写入者，备份原安装及宿主设置。
2. 按 [安装说明](../README.zh-CN.md) 安装到独立目录，核对 `version` 的版本号、路径及构建指纹。切换到新的宿主配置，避免同时加载两份 hook。Codex 需要审核生成的钩子。Antigravity 默认安装轻量账本，完整包另含五项技能。
3. 在同一项目目录运行 `status --brief` 和 `audit-tests`，核对任务编号、计划摘要和执行编号。若任务有会话所有者，须从原会话用 `delegate --host <宿主> --session <会话编号>` 登记接手会话。仍要遵循宿主的读写权限，确保同一时间只有一个写入者。
4. Codex 的 `role` 默认只读。只有执行阶段显式指定 `--write-file` 才能请求修改已有文件。每次调用使用模型额度。自动续接限同一 Codex 环境及匹配的角色配置。切换宿主时共用计划和磁盘证据，模型对话历史不会随账本迁移。
5. 计划、源码或验证输入变更后重新验证。查看指定历史任务可用 `status --run-id <编号>`。旧开发版的角色绑定若不匹配，先查看 `usage --details` 并检查暂存结果，确认后再选 `--fresh`。保留旧账本，避免覆盖未确认的工作。回退时停用新钩子并恢复旧安装和原宿主设置。旧版无法续接新角色功能。

**升级实测**。从 Git 标签 v0.3.0 安装 Codex 包，在临时项目创建一个已完成任务和一个评审中的任务。0.4.0 的 Antigravity 轻量控制器读回两份原始证据。修改源文件后旧证据无法关闭任务，重新验证后成功交付。本次测试限同一台机器上的共享工作区。

**Windows 写入条件**。原生 Windows 上请先按 [Codex 文档](https://developers.openai.com/codex/windows) 配置适合本机的沙箱。0.177.4 在未配置时可能只给只读权限，控制器会在提交写入请求前停止。CI 仅在隔离的临时主目录内指定 `unelevated`，关闭插件发现并限制 Git 使用本地协议，避免下载插件。退出时如有 Windows 文件占用，执行暂存目录和测试目录最多重试清理六次，等待合计 6.3 秒。每次重新核对目录归属，不重发模型请求或补丁。持续占用会报错。遇到清理错误先检查实际改动和 `usage --details`，避免重复执行已生效的修改。

## 两个真实项目的验收结果

| 独立副本 | 新增功能 | 复现并修复 | 追加需求 | 完整套件含新增用例 | 最终证据 |
|---|---|---|---|---|---|
| [Packaging 25.0](evidence/release-040/packaging.json) | 提取版本号前几段 | 包名尾部换行被误接受 | 允许在右侧补零 | 26,954 通过，1 跳过 | `2ace566ccb574caab8b1d17fb7c6ec4d` |
| [Click 8.2.1](evidence/release-040/click.json) | 列出规范化选项 | 相等但拼写不同、不可哈希的选项 | 规范化后按首次出现去重 | 745 通过，22 跳过，1 项预期失败 | `c5e035760dd941459e303dcc1be67883` |

源码来自按 SHA-256 核对的 PyPI 源码包。表中为提交 `6c62324ad760` 的在线验收，记录附有 26 个安装核心模块的摘要。每个项目使用三个独立安装目录，任务状态只通过项目里的同一份账本共享。上游仓库没有修改。

- **规划与执行**。Codex CLI 0.177.4 使用 `gpt-6.3-astra`。每组 3 次规划、3 次可写执行和 1 次规划终审。两组各自只用两条角色线程，10 次续接全部符合角色绑定。任务目标和测试预先给定，模型自主提出方案和生成代码。每轮先观察失败，再检查实际差异并输入对应摘要，才执行修改后的代码。此流程含审查环节。
- **跨宿主接手**。每轮由独立进程运行已安装的 Antigravity 控制器和 PreInvocation 钩子，核对任务、计划、阶段和执行编号，再执行验证。前两轮只运行累积专项检查，最后一轮执行登记的完整套件。Claude Code 适配器再次核对这四项和最新证据。钩子由测试程序按宿主协议调用，未在 Antigravity 桌面或在线模型内执行。
- **独立复核**。程序把 Claude Code 适配器产生的交接摘要、证据编号前缀、公开任务和已审查补丁交给真实 Claude Code 2.1.357。其本机配置的模型为 `glm-5.3-flash[1m]`。使用安全模式，关闭工具与会话持久化。两次均同意交付并准确返回计划、执行和证据编号的前 12 位。Codex 规划角色独立复审通过。最后通过 Claude Code 安装的控制器关闭，再从 Codex 控制器读回相同证据。两位审核者通过是本次脚本的条件，普通 orch-loop 的关闭条件仍由账本决定。
- **拦截**。六次缺少必测结果的提前关闭均被拒绝。两个项目分别追加测试注释、注释掉断言、更改计划目标、改变源文件，各四次均被拒绝。测试和源码恢复原文后再交付。开发模式允许无害的注释通过测试完整性审计，但旧验证指纹随之过期。去掉断言会直接触发完整性错误。若要求测试逐字节不变，可选择 `init --integrity benchmark`。
- **预演与重验**。第一次 Packaging 试跑已被正确拦下，脚本却将“测试加注释”误判为应触发“削弱断言”，因此未完成。Click 预演在等候差异审查时用 Ctrl-C 中断。两个预演各归档两条线程。修正脚本后，两个项目均完成交付。随后 Windows CI 发现沙箱配置与文件占用问题，修复涉及执行暂存目录。于是重新取干净源码做了上表两次完整交付，结果和首轮一致。两次预演和四次完整交付共 12 条角色会话，都已核实归档。

## 测试会话与临时目录

日常使用 `orchctl close` 不会归档对话。只有仓库的在线测试入口通过 [测试辅助程序](../tests/live_workspace.py) 初始化带随机 `trial-` 编号的任务。测试完成时按账本逐一核对 Codex 目录、角色、初始请求里的任务编号和最后完成的轮次，覆盖已换下的旧线程。归档后查回确认。保留手动恢复能力，不调用永久删除命令。没有按标题批量处理日常会话。

- 单次运行的 `live_handoff.py`、`live_role_long.py`、`live_role_reuse.py` 由脚本创建独立临时目录，正常结束和可处理的异常都会先尝试归档，再清理自己创建的目录。结果另存到指定文件。脚本管理的成对项目也可以在 Python 的 `with live_workspace.scratch() as work` 内运行，先将脱敏结果写到目录之外。
- 分步试验在任务成功关闭时归档，独立的只读重建试验在保存报告后归档。调用者传入的工作目录仍由调用者管理，便于中途恢复和复查。不要把个人工作区当作试验目录。
- 若会话被手动继续、轮次未确认、主目录改变或归档失败，保留现场、检查提示。进程被强制终止或机器断电时可能来不及清理。确认身份后可用 `python3 tests/live_workspace.py <项目副本> <trial-编号>` 重试归档。只有决定放弃未完成试验时才加 `--abandon`。该命令仍拒绝未确认轮次，不删除目录。恢复已归档会话可以运行 `codex unarchive <会话编号>`，工作目录及原始文件不会随之还原。

## 复查与构建

离线检查不占模型额度。Codex 客户端测试使用临时 HOME 和本地模拟响应，验证同目录内四条角色会话归档，两条无关线程保留，重复归档没有副作用。OpenCode 1.19.6 和 2.6.7 已通过 [本地模拟模型回归](../tests/smoke_opencode.py)，覆盖规划拒写、宿主拒绝规则和执行修复。Hermes 本轮限协议与安装检查。

```sh
python3 scripts/gen_manifests.py --check
python3 scripts/validate_all.py
python3 scripts/install.py doctor
python3 -m pytest -q tests
python3 scripts/smoke_codex.py
```

[在线验收](../tests/live_handoff.py) 需要 Python 3.14、pytest、已登录的 Codex 和已配置的 Claude Code。会下载公开包并使用两套模型额度。先确认本机模型路由。每次要求确认差异时先检查代码。结果路径必须不存在。

```sh
mkdir -p dist/acceptance
python3 tests/live_handoff.py --project packaging --output dist/acceptance/packaging.json --live
python3 tests/live_handoff.py --project click --output dist/acceptance/click.json --live
```

在干净的 macOS 或 Linux Git 工作区运行 [构建脚本](../scripts/build_release.py)。源码包只取 HEAD 已提交文件。两个插件包在临时目录中从该源码包生成。目标目录必须是新目录，命令不会创建标签或对外发布。

```sh
python3 scripts/build_release.py dist/v0.4.0
cd dist/v0.4.0
shasum -a 256 -c SHA256SUMS
agy plugin validate --strict OrchLedger-0.4.0-antigravity-ledger.zip
agy plugin validate --strict OrchLedger-0.4.0-antigravity-full.zip
```
