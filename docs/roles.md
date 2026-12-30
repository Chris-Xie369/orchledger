# Reuse Codex role sessions

Set `ORCHCTL` to the absolute path of the installed `core/orchctl.py`. Verify the installation with `python3 "$ORCHCTL" version` before using model quota.

In an active `orch-loop`, run these commands from the project root. Each `role` call uses model quota. Changing phase alone makes no model request.

```bash
python3 "$ORCHCTL" role --context-file src/target.py --prompt "Suggest the next step for the current phase."
python3 "$ORCHCTL" usage --details
```

The controller selects the planner for planning, replanning and review, and the executor for execution. Each role resumes its own run-local thread. The default is read-only. During execution, repeat `--write-file` to authorize edits to up to eight existing files in the frozen scope. Inspect the diff and verify before closing. Changing permissions or the set of targets requires an explicit new thread.

Opt in per call with `--smart-compact` to compare total tokens and uncached input for the next few calls with and without rotation. Recent reloads of the same role inform the estimate. A rotation for savings needs at least 5% projected savings on both measures. Near the host window limit, preserving space takes priority and the controller can rotate early when the replacement is smaller. Use `--context-budget N` for a soft limit or `--compact-after N` alone for a fixed schedule. See the [72-cycle comparison across two projects](role-marathon-0.4.0.zh-CN.md).

For changing decisions and pending checks, preview `notes --file handoff.txt` locally. After review, pass `--notes-file handoff.txt --approve-notes <reviewed-sha256>` for each role on first use and after appending records. The controller flags missing or stale marked lines before dispatch. Unmarked conversation can still be lost. See [handoff notes](../adapters/codex/README.md#reviewing-changes-before-handoff).

With `--on-demand`, name Python definitions in the prompt to load them and their dependencies. Use `--sync-file` for required files with full-text fallback. Approve optional files with `--candidate-file`. They can be included by path, symbol or a chain of static imports from selected code. See the [36-cycle comparison of three compaction strategies](role-strategies-0.4.0.zh-CN.md) and the [earlier 20-cycle trial](role-endurance-0.4.0.zh-CN.md).

For small edits across repeated calls, add `--delta-sync` with one or more `--sync-file path` options. A role can receive verified updates against its own last confirmed reference. Full text is sent when the base is unavailable or the update would save too little. Smart compaction estimates space from the pending message after file reuse. See the [cross-project coding, bug fix and long review trials](role-delta-0.4.0.zh-CN.md).

Repeat `--auto-memory` per role to derive requirements, decisions, pending checks and anchor codes from an approved registered plan. Details mentioned only in conversation can disappear when the thread changes. Pin extra facts with `--memory-file facts.json` for each role. Repeat `--sync-file path` for current references. An unchanged file from the previous confirmed turn of this thread needs only a short reference. Use only material approved for the provider. Check `usage --details` for decisions, file reuse, receipts and token counters. See [Codex setup and recovery](../adapters/codex/README.md#role-consultations) and [paired long-task trials](role-growth-0.4.0.zh-CN.md).

[Back to installation and usage](../README.md)
