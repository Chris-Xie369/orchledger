English · [简体中文](README.zh-CN.md)

# OrchLedger

**A workflow plugin for AI coding assistants.** Plan changes, track progress and check test results. If you switch assistants, open the same project to read its recorded tasks. Chat history stays in each client.

```mermaid
flowchart LR
    A[Plan] --> B[Edit] --> C[Test] --> D[Review and deliver]
    C -->|Code changed| B
```

## Five skills

| What you want to do | Skill |
| --- | --- |
| Decide whether a task needs a plan | [route](skills/route/SKILL.md) |
| Take a change from planning through review | [orchestrator](skills/orchestrator/SKILL.md) |
| Find the cause of a hard-to-reproduce bug | [boost](skills/boost/SKILL.md) |
| Split independent work into parallel tasks | [swarm](skills/swarm/SKILL.md) |
| Deliver and review one milestone at a time | [teamwork](skills/teamwork/SKILL.md) |

## Install

**Claude Code** — Open **Plugins → Add → Add marketplace**, paste the URL below and install `orchledger`.

```text
https://github.com/Chris-Xie369/orchledger.git
```

**Local Codex in ChatGPT** — If the repository marketplace is loaded, open **Plugins → orchledger-marketplace** and select `orchledger`. The plugin is not yet in the public directory.

The repository plugin needs Git and Python 3.9+ (`python3`). See the [setup guide](docs/guide.md) to add the Codex marketplace, install without a terminal or use Hermes, OpenCode, Antigravity or Claude chat.

## Use

Open a fresh local project session and review plugin permissions. Try asking your assistant directly.

- **Start** — “Use OrchLedger to plan the login feature. List files and tests, then wait for approval.”
- **Resume** — “Read this project's OrchLedger task. What’s done and what still needs testing? Leave the code alone for now.”
- **Review** — “Check whether the test results cover the current code. Retest what changed.”

## Remove

Remove `orchledger` from **Plugins** in the original client. If you used the installer, reopen it, select the same client and click **Remove**. Keep the project's `.orch/` folder to preserve task records.

[Setup and technical guide](docs/guide.md) · [Changelog](CHANGELOG.md) · [Releases](https://github.com/Chris-Xie369/orchledger/releases)
