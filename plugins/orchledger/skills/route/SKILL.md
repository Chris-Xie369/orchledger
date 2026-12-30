---
name: route
description: >-
  Decide whether a coding task needs a plan or can be answered directly. Use for workflow selection, triage, or choosing where a handoff belongs. 判断是否需要计划、选择协作方式。
license: MIT
metadata:
  version: "0.7.0"
  mode: orch-route
  schema_version: "1.0.0"
---

# Choose a workflow

Recommend one path and give a short reason. Stay read-only. A routing request alone does not authorize edits, starting a run or delegating work.

1. Check for an existing task first. “Continue”, “take over”, “接手”, “还差什么” or “验收” usually refer to prior work. Check the project and task identity, known constraints, and the last accessible handoff. If missing, ambiguous, inaccessible or inconsistent, state the gap. Never invent progress or start over silently.
2. Prefer the existing workflow if a run is active. If it is halted or the previous writer may still be active, report that and pause. Do not edit `.orch/` or bypass a required check.
3. Use the first matching row below. Keep a simple question or a spelling correction simple.

| Request | Next step |
| --- | --- |
| Review a milestone or sequence of releases | **teamwork** for the milestone checklist |
| Resume, assess outstanding work or accept one task | **orchestrator** for a read-only comparison |
| Diagnose an intermittent failure or test a risky change | **boost** for a reproducer and counterexample |
| Divide independent changes across files or workers | **swarm** for ownership and dependencies |
| Plan and implement one bounded change | **orchestrator** for scope and tests |
| Explain something or handle a trivial edit | Respond directly within the user's request |

If the recommended skill is unavailable, describe its next step in plain language. Example — “The backend contract is still open. Agree on the fields before splitting the UI and API work.”

## Local integration

The skill works on its own. Use only the host's permitted tools. Do not download or enable services. If the user has opted into a managed project, follow its authorized checks before acting. The full integration includes `references/controller.md`. If required checks are unavailable, stay read-only and explain the gap. Never modify `.orch/` by hand.
