# 自动复用 Codex 角色会话

将 `ORCHCTL` 设为已安装的 `core/orchctl.py` 绝对路径。调用模型前用 `python3 "$ORCHCTL" version` 确认安装位置。

在已有的 `orch-loop` 任务中，从项目根目录运行下面的命令。每次调用 `role` 会使用模型额度。单纯切换阶段不会调用模型。

```bash
python3 "$ORCHCTL" role --context-file src/target.py --prompt "请根据当前阶段给出下一步建议。"
python3 "$ORCHCTL" usage --details
```

规划、重规划和评审共用一条规划会话，执行使用另一条会话。切回时自动续接，无需手填编号。默认只读。在执行阶段，每个 `--write-file` 指定一个允许修改的已有文件，一次最多 8 个，必须符合冻结计划。变更权限或目标集合需要显式换新。完成后检查差异并重新验证。

每次调用可加 `--smart-compact`，比较续接与换新后几轮的总 Token 和未命中输入，并用同一角色最近的实际重建用量校准估计。为节约用量而换新时，两项都要预计能省至少 5%。临近真实窗口上限时，控制器会优先留出空间，有时会趁当前要重发的内容较少提前换新。可选 `--context-budget N` 指定软预算，也可单独用 `--compact-after N` 固定轮次。参见[两个项目连续 72 轮开发的三组对照](role-marathon-0.4.0.zh-CN.md)。

对会变更的决定和待办，可用 `notes --file handoff.txt` 在本地预览。确认后为每个角色加 `--notes-file handoff.txt --approve-notes <预览中的 SHA-256>`。之后只需在追加新记录时重新确认。已标记但漏记或过时的内容会在发送前被拦住。未标记的闲聊仍可能丢失。见[交接笔记示例](../adapters/codex/README.md#reviewing-changes-before-handoff)。

用 `--on-demand` 根据本轮任务选取 Python 定义和依赖。`--sync-file` 指定必读文件，无法定位时使用全文。`--candidate-file` 指定允许按需选取的文件。除了任务点名的路径或定义，控制器也会沿着代码使用的导入关系加载获准依赖。可重复指定文件。参见[连续 36 轮三种压缩策略实测](role-strategies-0.4.0.zh-CN.md)和[早期 20 轮对照](role-endurance-0.4.0.zh-CN.md)。

用 `--auto-memory` 从已登记计划中提取要求、决定、待办和校验值。每个角色启用后需在后续调用中继续指定。只在聊天里说过的细节可能在换会话后丢失。可为每个角色用 `--memory-file facts.json` 固定额外事实。交接时先核对回执，再应用改动。用 `--sync-file 路径` 指定本轮需要的参考文件，同一会话上轮已读且未变化的文件仅发送简短引用。仅选择允许发送给模型的计划和文件。

反复小改同一批文件时，每轮加 `--delta-sync` 和对应的 `--sync-file`。控制器在同一角色会话内发送改动并校验回执。增量不划算或基准失效时重发全文。智能压缩会按本轮实际要发的内容预测空间。详见[跨项目开发、错误修复和长任务终审对照](role-delta-0.4.0.zh-CN.md)。

在 `usage --details` 中查看策略判断、文件复用、回执和每轮用量。另见[自然增长对照](role-growth-0.4.0.zh-CN.md)、[多文件自主开发](role-smart-0.4.0.zh-CN.md)、[固定轮次压缩](role-long-0.4.0.zh-CN.md)和[只读实测](role-reuse-0.4.0.zh-CN.md)。

[返回安装和使用指南](../README.zh-CN.md)
