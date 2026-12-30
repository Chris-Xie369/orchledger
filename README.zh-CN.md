[English](README.md) · 简体中文

# OrchLedger

**给 AI 编程助手用的五个技能。** 帮你规划开发、接着上次的进度做、检查交付还差什么。

| 想做什么 | 技能 |
| --- | --- |
| 判断改动是否需要先做计划 | [route](skills/route/SKILL.md) |
| 规划、接手或验收一个任务 | [orchestrator](skills/orchestrator/SKILL.md) |
| 找到偶发错误的复现条件 | [boost](skills/boost/SKILL.md) |
| 拆分可并行的工作，避免改到同一文件 | [swarm](skills/swarm/SKILL.md) |
| 按里程碑核对交付，列出漏测项 | [teamwork](skills/teamwork/SKILL.md) |

## 安装

**Claude 桌面版**　切到 **Code → Plugins → Add → Add marketplace**，粘贴下面的地址，点 **Sync**。找到 `orchledger`，点 **Add**。

```text
https://github.com/Chris-Xie369/orchledger.git
```

**ChatGPT / Codex**　已加载项目市场时，在插件目录选择 **OrchLedger** 来源，点安装。若网页版提供 **Plugins → Add ZIP file**，可导入[技能插件 ZIP](https://github.com/Chris-Xie369/orchledger/releases/download/v0.7.0/OrchLedger-0.7.0-plugin.zip)。导入的副本不会自动更新。

五个技能无需额外运行环境。[公共目录进度](https://github.com/Chris-Xie369/orchledger/issues/11) · [首次添加市场、其他客户端和卸载](docs/guide.zh-CN.md) · [旧版用户升级前请读](docs/migration-0.7.0.md)

## 使用

新开项目会话，试试下面三句话。在 Claude Code 里也可输入 `/orchledger:` 选择技能。

- **开始**　“用 OrchLedger 规划登录功能，列出要改的文件和测试，先别改代码。”
- **接手**　“读取交接单，告诉我做到哪了，还有哪些没测。”
- **验收**　“对照当前代码和测试记录，分别列出通过、失败和未验证的项目。”

换助手前，可以让它把进度写入项目的 `HANDOFF.md`。新助手需要能读到这份文件。聊天记录不会自动同步。需要强制限制写入或核验测试记录时，见[本地增强版](docs/guide.zh-CN.md#本地增强版)。

## 卸载

在原客户端的插件列表中移除 `orchledger`。保留交接单和 `.orch/` 就能保留项目记录。

[更新日志](CHANGELOG.zh-CN.md) · [发布版本](https://github.com/Chris-Xie369/orchledger/releases) · [反馈问题](https://github.com/Chris-Xie369/orchledger/issues)
