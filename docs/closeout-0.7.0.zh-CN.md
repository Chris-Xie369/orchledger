# OrchLedger v0.7.0 收尾审查

[发行版](https://github.com/Chris-Xie369/orchledger/releases/tag/v0.7.0) · [原验收记录](release-0.7.0.zh-CN.md) · [安装与卸载](guide.zh-CN.md)

| 核查对象 | 结果 |
| --- | --- |
| 已发布版本 | 标签 `v0.7.0` 指向 `66e6043`。[合并前](https://github.com/Chris-Xie369/orchledger/actions/runs/52776013696)和[合并后](https://github.com/Chris-Xie369/orchledger/actions/runs/52777922819)各六项通过。七个 ZIP 和校验清单与[归档清单](evidence/release-070/artifacts.json)匹配 |
| 安装说明 | [#12](https://github.com/Chris-Xie369/orchledger/pull/12) 和 [#13](https://github.com/Chris-Xie369/orchledger/pull/13) 只改文档。[审查起点 83767f5](https://github.com/Chris-Xie369/orchledger/actions/runs/52789011133) 六项通过 |
| 保留范围 | 历史发行、原测试凭据和迁移指引保留。清理了已合并分支和与线上校验值相同的旧构建副本 |
| 仍有限制 | ChatGPT 桌面版尚未完成界面安装验收。Cursor、Devin 仍缺登录后的实测。平台收录另行跟踪 |

本次审查从 `v0.6.0` 比对到 `83767f5`，另查主分支核心、打包、适配器、升级测试和双语文档。下列修正进入主分支，未替换已发布附件。五个基础技能的正文保持不变。

## Standards

- 逐条检查[项目规范](../.agents/rules/spec-compliance.md)，未发现硬性违规。验证了清单生成、14 个宿主探针和 Antigravity 三种发行包的严格检查及安装卸载。
- 一项分流缺陷涉及否定句，见下节。两项手册问题已修正。配置使用现有的 `config ui`，双工作者示例补齐两人的创建、注册、合并与清理。
- 清理未使用的变量和导入。文件指纹计算按匹配模式独立保存访问记录。共享角色测试环境由 pytest 统一加载，历史评测的输入保持原样。

## Spec

- “继续上个任务”和“继续分析上次的死锁”应先核对已有工作。新增接手表达并检查误触发。
- “不要验收里程碑，只接手这个任务”应按单任务处理。分流时先剔除被否定的动作和对象，再判断剩余请求。补充中英文测试。
- 原升级测试在内容恢复后使用原凭据。现已补测保留新改动的情况。三个旧版本均拒绝旧凭据，重验生成新凭据后才在原任务结项。另在真实 Codex 和 Claude Code 中用本机模拟响应复核跨端交接。

两项分流问题仅涉及可选控制器。安装基础版时由客户端和模型决定是否使用技能。不能用控制器的分类测试推算基础技能自动触发率。

## 收尾结果

- 本地 700 项测试通过，26 个核心模块类型检查通过。检查了安装、提取技能、交接、升级、权限和测试凭据。清单与客户端适配层也执行了独立检查。
- 检查仓库内文档相对路径和标题。109 个不同的外部地址中，108 个可匿名访问，Claude 开发者门户返回 403，保留其登录入口。链接能访问不代表具备提交权限。
- 11 个已合并开发分支的提交均可从主分支找回。删除的 27 个本地旧附件与对应 GitHub 发行文件的大小、SHA256 均一致。历史发行未变。

## 怎样复查

1. 复查发布版时使用 `v0.7.0` 和 [release-070](evidence/release-070/)，执行[发行验收命令](release-0.7.0.zh-CN.md#复测命令)。
2. 复查主分支时使用[当前 CI 步骤](../.github/workflows/ci.yml)。修改核心后，使用 Python 3.14 和 pytest 运行 `python3 tests/smoke_projects.py <新目录>`。审查两份结果后更新 [current](evidence/current/)，保留旧版本的记录。
3. 两个固定源码项目均从失败测试开始，按既定补丁复测。[Click](evidence/current/click.json) 745 通过、22 跳过、1 预期失败。[Packaging](evidence/current/packaging.json) 26,954 通过、1 跳过。两组都没有调用模型。
