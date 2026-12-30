[English](README.md) · 简体中文

# OrchLedger

**给 AI 编程助手用的开发流程插件。** 帮你把任务拆成计划、记录进度、核对测试。换助手时，打开同一个项目就能查到之前登记的任务，聊天记录仍保留在原客户端。

```mermaid
flowchart LR
    A[定计划] --> B[改代码] --> C[跑测试] --> D[核对后交付]
    C -->|代码又改了| B
```

## 五个技能

| 想做什么 | 用哪个技能 |
| --- | --- |
| 判断任务需不需要先做计划 | [route](skills/route/SKILL.md) |
| 从计划、执行一直跟到验收 | [orchestrator](skills/orchestrator/SKILL.md) |
| 追查难复现的问题 | [boost](skills/boost/SKILL.md) |
| 拆分可以并行做的工作 | [swarm](skills/swarm/SKILL.md) |
| 分阶段交付，每个阶段单独验收 | [teamwork](skills/teamwork/SKILL.md) |

## 安装

**Claude Code**　打开 **Plugins → Add → Add marketplace**，粘贴下面的地址，选 `orchledger` 安装。

```text
https://github.com/Chris-Xie369/orchledger.git
```

**ChatGPT 本地 Codex**　如果已经添加仓库市场，打开 **Plugins → orchledger-marketplace**，选择 `orchledger`。目前还未上架公共目录。

仓库版需要 Git 和 Python 3.9+（`python3`）。第一次添加 Codex 市场、想免终端安装，或使用 Hermes、OpenCode、Antigravity、Claude 普通聊天，见[安装手册](docs/guide.zh-CN.md)。

## 使用

新开一个本地项目会话，审核插件权限。试试这三句话。

- **开始**　“用 OrchLedger 规划登录功能，先列出要改的文件和测试，等我确认。”
- **接手**　“读取这个项目的 OrchLedger 任务，告诉我做到哪了，还有哪些没测。先别改代码。”
- **验收**　“检查当前代码和上次测试的版本是否一致。改过的部分重新测试。”

## 卸载

在原客户端的 **Plugins** 中移除 `orchledger`。用安装器装的，打开它选择原客户端，点 **卸载**。保留项目里的 `.orch/` 就能保留任务记录。

[安装与技术手册](docs/guide.zh-CN.md) · [更新日志](CHANGELOG.zh-CN.md) · [发布版本](https://github.com/Chris-Xie369/orchledger/releases)
