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

**Claude Code**　Where available, open **Plugins → Add → Add marketplace**, paste the URL below and install `orchledger`. You can also enter `/plugin install orchledger --marketplace Chris-Xie369/orchledger` in Claude Code.

```text
https://github.com/Chris-Xie369/orchledger.git
```

**ChatGPT / Codex**　If **OrchLedger** appears in your plugin sources, select it and install. If your ChatGPT web account offers **Plugins → Add ZIP file**, import the [skills plugin ZIP](https://github.com/Chris-Xie369/orchledger/releases/download/v0.7.0/OrchLedger-0.7.0-plugin.zip). Imported copies do not receive automatic updates.

The five skills need no extra runtime. Public directory listings are pending. [Add a marketplace, use other clients or uninstall](docs/guide.md) · [Read before upgrading](docs/migration-0.7.0.md)

## Use

Start a new project session and try one of these requests.

- **Start**　“Use OrchLedger to plan login. List the files and tests before editing.”
- **Resume**　“Read the handoff. Where did we stop and what still needs testing?”
- **Review**　“Compare the current code with the test records. List passed, failed and unverified checks.”

Before switching assistants, ask for a `HANDOFF.md` in your project. Give the next assistant access to that file. Chat history stays in the original client. For write guards and recorded verification, see the [local integration](docs/guide.md#local-integration).

## Uninstall

Remove `orchledger` from the same client's plugin list. Keep your handoff and `.orch/` to retain project records.

[Changelog](CHANGELOG.md) · [Releases](https://github.com/Chris-Xie369/orchledger/releases) · [Report an issue](https://github.com/Chris-Xie369/orchledger/issues)
