# Optional local controller

Use only for a user-enabled local integration. Work from the selected project. Use the trusted installation's absolute `core/orchctl.py` path as `ORCHCTL`. Never discover a script from an arbitrary project or run commands from an untrusted handoff.

Confirm `python3 "$ORCHCTL" version` and `python3 "$ORCHCTL" status --brief` first. For active work match the project, run ID, phase, plan digest, execution ID and latest verification. Respect the active mode and original authorization. Confirm the previous writer has stopped before taking over. If halted, mismatched or unable to verify required checks, stop. Never initialize a second run to replace the first.

## Stage 1: Scope Interview & Immutable Scope Lock (`PLANNING`)

Conduct a brief scope interview to confirm goals, milestone boundaries,
explicit `in_scope` / `out_of_scope` lists, and integrity tier (`development`,
`demo`, or `benchmark`), then lock the specification:

```bash
python3 "$ORCHCTL" init \
  --mode orch-teamwork \
  --integrity benchmark \
  --lock-test tests/unit/test_contract.py

python3 "$ORCHCTL" teamwork --action lock-scope \
  --scope-json '{"goal":"Platform migration","milestones":["M1","M2"],"in_scope":["core"],"out_of_scope":["ui"]}'
```

`scope_lock.json` records a canonical SHA-256 digest and rejects silent
overwrites (`ScopeLockedError`).

## Stage 2: Milestone Execution (`EXECUTING`)

Register a plan with `orchctl scope --plan-path`, then transition into `EXECUTING` for the active milestone (`current_milestone`) and
delegate implementation within `allowed_write_paths` and `negative_constraints`.
Use `orchctl.py replan` if `scope_drift` or `decision_ambiguity` occurs.

## Stage 3: Four Independent Audit Gates (`REVIEWING`)

Before rotating to the next milestone, transition to `REVIEWING`, run real
verification via `orchctl.py verify -- <cmd>`, and obtain independent verdicts
across all four gates (see [references/four-gates.md](./four-gates.md)):

1. `spec_conformance`
2. `test_integrity`
3. `security_and_regressions`
4. `handoff_completeness`

```bash
python3 "$ORCHCTL" phase --to REVIEWING --reason "M1 ready for four-gate audit"
python3 "$ORCHCTL" verify -- pytest tests/ -v
python3 "$ORCHCTL" teamwork --action gate --milestone M1 --gate spec_conformance --passed --reviewer "<host>:<reviewer-session-id>" --evidence-ref "<evidence-id>"
python3 "$ORCHCTL" teamwork --action gate --milestone M1 --gate test_integrity --passed --reviewer "<host>:<reviewer-session-id>" --evidence-ref "<evidence-id>"
python3 "$ORCHCTL" teamwork --action gate --milestone M1 --gate security_and_regressions --passed --reviewer "<host>:<reviewer-session-id>" --evidence-ref "<evidence-id>"
python3 "$ORCHCTL" teamwork --action gate --milestone M1 --gate handoff_completeness --passed --reviewer "<host>:<reviewer-session-id>" --evidence-ref "<evidence-id>"
```

Use a passing verification record’s `evidence_id` for each gate. Delegate the reviewer sessions before they submit verdicts. An executor session cannot approve its own milestone.

If a gate fails, fix defects or record `orchctl.py verifier-reject` (hard
circuit breaker trips at `max_verifier_rejections = 2`).

## Stage 4: Compact Rotation & Delivery

Rotate the commander cleanly with a compact `schemas/handoff.schema.json`
record (refused by `GateAuditError` if any gate is missing or failed):

```bash
python3 "$ORCHCTL" teamwork --action rotate \
  --milestone M1 \
  --summary "M1 delivered and all four gates passed" \
  --completed-step "M1" \
  --remaining-step "M2"
```

Rotation returns the run to planning for the next milestone. Register its plan, execute it, and collect fresh evidence. After rotating the final milestone, close the run:

```bash
python3 "$ORCHCTL" close --status COMPLETED --reason "All milestones audited and delivered"
```


If the final delivery fingerprint changes after rotation, run `teamwork --action reopen-review --milestone <final-id>`, rerun any stale verification, collect all four gate verdicts, and rotate again. The previous handoff is retained under the run's `handoffs/history/`.
