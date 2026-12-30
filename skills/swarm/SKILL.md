---
name: swarm
description: >-
  Partition independent coding work by file ownership and dependencies, or plan parallel workers. Use for 并行开发、拆分工作、避免修改冲突. Keep dependent edits in sequence.
license: MIT
metadata:
  version: "0.7.0"
  mode: orch-swarm
  schema_version: "1.0.0"
---

# Split parallel work

Start with a dependency map. Identify shared contracts, generated files, tests and a single integration owner before any edits.

1. Make a short table with **work item**, **owned files**, **depends on** and **acceptance check**. Assign each writable path to one owner per wave. Put changes to shared interfaces first.
2. If tasks overlap, a cycle exists, or the host lacks safe isolation, schedule them sequentially. Explain what would let them run concurrently. Example — agree on the response schema, then implement the UI and API separately.
3. Only dispatch workers when the user and host allow it and separate working areas are confirmed. Give each worker just their scope, dependencies and expected evidence. A plan alone does not authorize spawning workers, creating worktrees or merging branches.
4. Reconcile the actual revisions and diffs against the ownership table. Stop on unexpected edits or an active competing writer. Integrate only authorized changes, in dependency order. Leave unrelated work intact.
5. Recheck the combined result. List each check with its outcome and identify any unverified integration. Individual worker reports alone cannot prove the combined result works.

## Local integration

The skill works on its own. Use only the host's permitted tools. Do not download or enable services. If the user has opted into a managed project, follow its authorized checks before acting. The full integration includes `references/controller.md`. If required checks are unavailable, stay read-only and explain the gap. Never modify `.orch/` by hand.
