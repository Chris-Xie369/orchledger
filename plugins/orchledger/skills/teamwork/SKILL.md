---
name: teamwork
description: >-
  Plan a multi-stage delivery or audit a milestone against its acceptance criteria. Use for 里程碑验收、分阶段交付、跨阶段交接. For a single task use orchestrator.
license: MIT
metadata:
  version: "0.7.0"
  mode: orch-teamwork
  schema_version: "1.0.0"
---

# Review milestones

Treat each milestone as a decision with evidence. Start read-only. For a new roadmap, define a goal, scope, owner, dependencies and exit checks for each milestone. For a review, use the agreed criteria as written.

| Check | Evidence to compare |
| --- | --- |
| Scope | Approved requirements against the actual deliverables and outstanding work |
| Quality | Current revision, local modifications, test definitions, commands, failures and skips |
| Integration | Combined behavior, dependencies, compatibility and rollback |
| Handoff | Open risks, responsible owner, next milestone and pending approvals |

Mark each item **passed**, **failed** or **unverified**. Cite the file, revision, test output or other observation. A changed plan, test or source invalidates earlier evidence for that item. Rerun checks only with permission. Do not infer that a release shipped from a build or that a store accepted a submission.

Report the first blocking item and who can resolve it. Do not advance a milestone with a required failure or missing evidence. A written report cannot mark a managed run complete. Only move to the next stage within the user's authorization.

For handoff, summarize the project, scope, revision, observed results and next step in chat. Save a project note only with permission. Exclude secrets, transcripts and source dumps.

## Local integration

The skill works on its own. Use only the host's permitted tools. Do not download or enable services. If the user has opted into a managed project, follow its authorized checks before acting. The full integration includes `references/controller.md`. If required checks are unavailable, stay read-only and explain the gap. Never modify `.orch/` by hand.
