English · [简体中文](README.zh-CN.md)

# OrchLedger

**Five skills for AI coding assistants.** Plan a change, resume from a project handoff and see what still needs testing.

| What you want to do | Skill |
| --- | --- |
| Decide whether a change needs a plan | [route](skills/route/SKILL.md) |
| Plan, resume or verify a single task | [orchestrator](skills/orchestrator/SKILL.md) |
| Reproduce an intermittent failure | [boost](skills/boost/SKILL.md) |
| Split parallel work without overlapping edits | [swarm](skills/swarm/SKILL.md) |
| Review milestones and identify missing checks | [teamwork](skills/teamwork/SKILL.md) |

## Install

**Claude desktop**　Open **Code → Plugins → Add → Add marketplace**. Paste the URL below and click **Sync**. Find `orchledger` and click **Add**.

```text
https://github.com/Chris-Xie369/orchledger.git
```

**ChatGPT web**　Download the [plugin ZIP](https://github.com/Chris-Xie369/orchledger/releases/download/v0.7.0/OrchLedger-0.7.0-plugin.zip) and leave it zipped. In [Plugins](https://chatgpt.com/plugins), choose **Add** and the ZIP upload option. Select the file, add the plugin, then choose **Connect → Try in chat**. Your account needs upload access.

**Codex**　Choose **OrchLedger** in your plugin sources and install. [Add the project marketplace](docs/guide.md#codex) if needed.

The five skills need no extra runtime. [Public listing status](https://github.com/Chris-Xie369/orchledger/issues/11) · [Other clients and removal](docs/guide.md) · [Read before upgrading](docs/migration-0.7.0.md)

## Use

Start a new project session and try one of these requests. In Claude Code, type `/orchledger:` to choose a skill.

- **Start**　“Use OrchLedger to plan login. List the files and tests before editing.”
- **Resume**　“Read the handoff. Where did we stop and what still needs testing?”
- **Review**　“Compare the current code with the test records. List passed, failed and unverified checks.”

Before switching assistants, ask for a `HANDOFF.md` in your project. Give the next assistant access to that file. Chat history stays in the original client. For write guards and recorded verification, see the [local integration](docs/guide.md#local-integration).

## Uninstall

Remove `orchledger` in your client's plugin list. In ChatGPT web, use **More → Disconnect** before deleting your personal copy. Keep the handoff and `.orch/` to retain project records.

[Changelog](CHANGELOG.md) · [Releases](https://github.com/Chris-Xie369/orchledger/releases) · [Report an issue](https://github.com/Chris-Xie369/orchledger/issues)
