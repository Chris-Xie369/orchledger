# Codex CLI Orchestration Instructions (OrchLedger)

Run commands from the user's project root. Set `ORCHCTL` to the absolute path of
`core/orchctl.py` in the trusted OrchLedger installation. Resolve `skills/` and
`schemas/` from that installation. Check `python3 "$ORCHCTL" version` first.
If the controller is unavailable, stop and report the missing installation.

When operating under OrchLedger in Codex CLI:

1. Follow `skills/orchestrator/SKILL.md` for single-session read-only planning (`orch-planner` profile), scoped execution (`orch-executor` profile), automatic replan triggers, and evidence-gated review.
2. Manage `.orch/runs/<run-id>/state.json` exclusively through `python3 "$ORCHCTL"`.
3. Never weaken or skip `locked_tests`, and never claim completion without running `python3 "$ORCHCTL" verify -- <test-command>`.
4. If `core/orchctl.py` reports `phase == "HALTED"`, halt immediately and present the diagnostic output to the user.
