---
name: boost
description: >-
  Investigate flaky tests, intermittent failures or high-risk changes that need a counterexample. Use for 偶发失败、定位根因、验证边界条件. Skip routine implementation and simple explanations.
license: MIT
metadata:
  version: "0.7.0"
  mode: orch-boost
  schema_version: "1.0.0"
---

# Investigate a failure

Separate observations from hypotheses. Start with a small read-only investigation and state which result would disprove your leading explanation.

1. Capture the observed and expected result, affected revision, environment and smallest safe reproducer. Remove sensitive data. If you lack logs or access, request just the missing observation.
2. For intermittent failures, vary one factor at a time. Keep an unaffected control and report attempts and failures, including inconclusive runs. For risky refactors, write down one invariant and test a boundary where it might fail.
3. Show what the control rules out. If evidence conflicts, revise the hypothesis. Never describe a correlation or a single successful retry as a confirmed fix.
4. Only make an authorized, in-scope change. Repeat the original case, control and a nearby regression check on the new revision. Preserve the original assertions. After three unresolved rounds, stop and summarize the remaining uncertainty.

Return **symptom → evidence → likely cause → verification**. Include actual results and any unverified checks. Example — “The failure occurred in 3 of 20 parallel runs and 0 of 20 serial runs. Shared state remains a hypothesis.”

## Local integration

The skill works on its own. Use only the host's permitted tools. Do not download or enable services. If the user has opted into a managed project, follow its authorized checks before acting. The full integration includes `references/controller.md`. If required checks are unavailable, stay read-only and explain the gap. Never modify `.orch/` by hand.
