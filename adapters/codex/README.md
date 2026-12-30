# OpenAI Codex CLI Adapter (OrchLedger)

This directory provides Codex CLI profile templates, hook mappings, and workspace instructions backed by `core/guard.py --host codex`.

## Contents

- `config.toml`: Defines `orch-planner` (`read-only`, high reasoning) and `orch-executor` (`workspace-write`, medium reasoning) profiles.
- `hooks.json`: Maps `PreToolUse`, `PostToolUse`, `UserPromptSubmit`, and `Stop` to `core/guard.py --host codex`.
- `AGENTS.md`: Workspace instruction bridge referencing `skills/orchestrator/SKILL.md` and `core/orchctl.py`.

## Install the native plugin

Install once per local Codex host. The portable Agent Plugins manifest at the repository root provides the MCP server, skills and an OpenAI extension pointing at the plugin hooks.

```sh
codex plugin marketplace add Chris-Xie369/orchledger
codex plugin add orchledger@orchledger-marketplace
codex plugin list
```

Open a fresh session. Review the four commands in `/hooks` or **Settings → Hooks** in the desktop app. Confirm the paths refer to the installed cache and review again after updates. Inspect `/mcp` and the five namespaced skills. Do not enable a second set of manual hooks or another copy of the same server. The native plugin uses `python3` on PATH.

Update the source with `codex plugin marketplace upgrade orchledger-marketplace`, then check the installed version and re-install the plugin if needed. Remove with `codex plugin remove orchledger@orchledger-marketplace`, then `codex plugin marketplace remove orchledger-marketplace`. See [OpenAI packaging](https://developers.openai.com/plugins/build/plugins) and [hook review](https://learn.chatgpt.com/docs/hooks).

## Manual alternative

Run `python3 scripts/install.py install --host codex --all --dest "/path/to/OrchLedger bundle"`.
This stages a bundle. Codex will not automatically discover an arbitrary
bundle directory. Merge the generated hook entries into `$CODEX_HOME/hooks.json`
without replacing existing hooks. Keep their absolute guard paths intact.
Restart Codex, review the commands in `/hooks` and trust the entries you
recognize. See the [Codex hook reference](https://developers.openai.com/codex/hooks/).
Keep your own project instructions and permissions when adopting the templates.

To verify activation, initialize an isolated planning run in a disposable
project. The guard should reject a proposed write with a planning-phase reason.
An operating-system denial alone does not confirm hook activation.

CI exercises the manual installation with Codex CLI 0.177.4 and the native marketplace with 0.180.0 via `python scripts/smoke_codex.py --marketplace`.
It uses a temporary home and a scripted loopback endpoint. It compares the
four generated commands with their expected paths and arguments, records
their hashes in the temporary home and verifies their active status. Run it
on a clean machine where all system hooks have already been reviewed.
It tests planning denials, native two-file patches, required tests, closure,
resumption and archival. All model responses and token counts are synthetic.

On native Windows, configure a [supported Codex sandbox](https://developers.openai.com/codex/windows)
before requesting scoped writes. With no Windows sandbox configured, CLI
0.177.4 can return read-only access. OrchLedger rejects the write before
submitting a turn. The Windows CI probe selects `unelevated` only in its
temporary home. The installer leaves your own sandbox settings unchanged.

## Role consultations

Use a signed-in CLI on your PATH with [Codex app-server](https://developers.openai.com/codex/app-server/) support. The tested version is 0.177.4. From an active `orch-loop` project root, use the installed controller at `$ORCHCTL`.

```bash
python3 "$ORCHCTL" role --prompt "Review the proposed change." --context-file src/target.py
python3 "$ORCHCTL" usage --details
python3 "$ORCHCTL" usage --run-id "<completed-run-id>"
```

- `role` accepts a prompt on stdin when `--prompt` is absent. The optional repeatable `--context-file` accepts UTF-8 workspace files outside `.git` and `.orch`, up to 256 KiB combined. Pass only material approved for your configured provider. Codex retains native history. The run's `roles.json` stores settings, IDs and usage metadata. It excludes prompt and answer text.
- The default for both roles is read-only text advice. Codex configuration and hooks still apply. Interactive approvals are rejected.
- Each explicit call uses model quota. The client resumes the last confirmed thread for the current role. Reference files are sent at creation, when Codex explicitly reports missing history, or when you request `--fresh`. Provide new diffs and handoffs with your prompt. Keep other conversations out of these threads.
- A different model, provider, effort, workspace, Codex home or unexpected last turn blocks reuse. If a request times out or disconnects, inspect the native thread and `usage` before deliberately replacing the current role with `--fresh`. Unconfirmed calls can consume quota even if no usage was recorded.
- `usage` reads local records. It reports completed calls only. `by_mode.resume` includes consecutive calls to one role. `switched_resume` requires a different preceding role. Missing readings remain null and do not enter the cache denominator. See the [measurement record](../../docs/role-reuse-0.4.0.zh-CN.md).

### Scoped writes and shorter threads

Use the following example only in `EXECUTING` with an approved target. The controller applies successful edits to the approved files.

```bash
python3 "$ORCHCTL" role --write-file src/target.py --write-file src/cli.py \
  --smart-compact --memory-file facts.json --prompt "Implement the approved CLI change using the supplied context."
python3 "$ORCHCTL" usage --details
```

- Repeat `--write-file` for up to eight existing in-scope UTF-8 files, each up to 1 MiB. The executor gets a disposable directory with copies of exactly those files. It needs the current snippet or an approved reference in the prompt to compose a patch. Codex receives a workspace-write sandbox with no extra writable roots or sandbox network access. CLI tool availability and read access still depend on your host. The controller checks completed patch events and rejects other command results. This check occurs after tool use. Use trusted projects, prompts and host settings.
- The controller checks the frozen plan, locked tests, original files, permissions and staging tree. Each changed path needs a confirmed patch event. Individual replacements are atomic. A later failure triggers best-effort rollback. A crash or concurrent external edit may require manual recovery. Check the actual diff and rerun verification. A completed response rejected at publication can still appear in usage with `rejected`. An unconfirmed operation can leave a staging directory after a crash. Inspect it before retrying. Changing the target set or read/write mode requires `--fresh`.
- Compaction is opt-in on each call. Use `--smart-compact` with an optional `--context-budget N` in tokens, or `--compact-after N` for a fixed turn count. Smart mode uses the last request size, recent growth and cache coverage per thread. Before a discretionary rotation it sizes both the resume and full replacement messages. Once two or three usable resumes are available, it estimates the next two or three turns using observed growth, cold load, repeated input from tools and recent cache misses. A discretionary rotation for cost savings (`dual_savings`) requires at least 5% predicted savings in both total tokens and uncached input, growing history and at least 5% of the budget in removable history. Rotations for window protection use separate rules below. Missing samples defer discretionary rotation. See `policy.benefit` for both forecasts and the estimate horizon. Predicted pressure at 98% of the host window overrides the cost estimate. The optional soft budget cannot raise the host limit. See `policy` in `usage --details` for the reason and estimated payback.
- The controller validates the original thread before replacing it. No separate model call is made for summarization. Replacement uses a ledger checkpoint in place of the initial reference files. Smart mode adds the plan goal, step titles, scope, modification history and evidence status. Supply these only to an approved provider. Optional `--handoff-file` carries extra notes for the replacement.
- Smart mode calibrates the reload estimate from up to four actual replacements in the same role and configuration. A single cheap reload earns no discount. Repeated savings are capped at 20% of estimated cold context. Look at `policy.benefit.reload` for the estimate before and after calibration. For a substantially larger handoff, `expansion_tokens_per_byte` records a lower growth rate only if comparable full loads support it. This adjustment affects estimated misses. It does not lower the window guard. For window protection, `window_opportunity` can rotate up to two calls ahead when the projected context is near 98% of the real window and the replacement is at least 20% and 4 KiB smaller than a typical recent one. This protective choice can increase uncached input. The controller also replaces repeated plan text with shorter indices only when the same strings are present in the current pinned requirements.
- Pin approved facts on each role's first call. Example `facts.json` follows.

```json
{
  "requirements": ["Preserve the full CLI response."],
  "decisions": ["Use a shared pure function for the short form."],
  "pending": ["Check compatibility and the full test suite."],
  "anchors": {"design": "CEDAR-872", "compatibility": "MAPLE-316"}
}
```

The file must stay inside the project, outside the ledger and Git metadata, with no links. Use at most 8 KiB of UTF-8 JSON and eight short, nonsecret anchor codes. Each binding pins the path and digest. Review intentional changes, then explicitly start a replacement with `--fresh --memory-file facts.json` for each affected role. Raw facts and replies stay out of the role ledger. The provider and Codex history receive the supplied context.

During a smart or pinned rotation the controller checks the checkpoint receipt and exact anchor codes in the final response before publishing. A mismatch rejects the result and records available usage. A receipt confirms transmission and code recall. Details outside the checkpoint, especially implicit decisions from conversation, may be lost. Keep checking the actual changes and tests.

### Selecting references per task

Use `--on-demand` to load parts of approved UTF-8 files based on the current prompt. The controller never scans the rest of the project. Required and optional sources together must fit 256 KiB before selection.

```sh
python3 "$ORCHCTL" role --smart-compact --auto-memory --delta-sync --on-demand \
  --sync-file README.md --candidate-file core/role_context.py --candidate-file core/role_policy.py \
  --prompt "Inspect how decide estimates a replacement. Check README.md for consistency."
```

- A required `--sync-file` uses the whole file when no Python symbol matches. A `--candidate-file` can be selected by its relative path, a Python definition or a static import used by selected code. When nothing matches and there are no required sources, the command stops before using the model.
- Selection follows aliases, relative imports and absolute imports rooted at the workspace or `src/` within the approved file set. It combines dependencies reached from different callers, including cycles. A full view stays full. Dynamic imports and runtime path changes can escape static analysis. Ambiguous module paths are counted and skipped. Inspect `sync.import_edges`, `sync.dependency_paths` and `sync.ambiguous_imports`. Narrow the list if more than 256 expansions would be needed.
- A match can include a whole class, its decorators, imports and local definitions it refers to. Use qualified names such as `Choice.convert` to distinguish common methods. Selection is heuristic. For broad reviews and dynamic dependencies, explicitly list required files and omit `--on-demand`. Previously supplied content can remain in a reused session.
- Look at `sync.source_sha256` for all original digests and `sync.view_sha256` for the selected versions. `omitted_bytes` includes skipped files. `excluded_bytes` covers just those files. Delta bases use the selected version. Changing the selection mode resets the base. Before accepting a reply, the controller checks even excluded files against the original digests.

A replacement opens with role identity, pinned facts and complete selected references before changing state and recent evidence. The controller checks receipts before applying edits and never carries a delta base into a new thread. `opening.shared_prefix_bytes` counts a lower bound on the common prefix with the last opening of this role in 256-byte blocks. It is null on first use. Only the host's reported `usage.cached_input_tokens` measures cache hits. An archived thread stays archived until explicitly restored. Inspect the binding before requesting a new thread.

See the [72-cycle comparison with native host compaction](../../docs/role-marathon-0.4.0.zh-CN.md), the [36-cycle strategy comparison](../../docs/role-strategies-0.4.0.zh-CN.md) and the [20-cycle comparison](../../docs/role-endurance-0.4.0.zh-CN.md).

### Reusing current files and plan facts

After registering an approved plan, try this from the project root.

```bash
python3 "$ORCHCTL" role --smart-compact --auto-memory \
  --delta-sync --sync-file core/router.py --sync-file core/orchctl.py --prompt "Check how the CLI calls the router."
python3 "$ORCHCTL" usage --details
```

Use `--sync-file` on each call for current workspace references. The combined limit is 256 KiB, including unchanged files. Choose explicit existing UTF-8 files without links. The previous confirmed turn of the same thread provides a path and digest for each file. By default new or changed files receive full text. Omitted files lose their entry. A replacement thread starts empty. After a reported host compaction, the next call resends selected files and rechecks pinned facts. A file changing during the call blocks publication. This option grants no write access.

Repeat `--delta-sync` to index lines by digest and send edits against the last reference supplied to that role. An executor's staged writes are separate from this base. Only select approved material. Digests can disclose predictable lines. An absent or invalid index, a large change, too little saving or six successive patches cause the next change to send full text. Updates require a receipt including any pinned anchors. A failed receipt or reported host compaction while relying on prior references in delta or on-demand mode blocks the answer and any edits. Inspect the rejected turn in `usage --details` before retrying.

When the host reports compaction during a reference-dependent turn and the controller records `resync_allowed`, inspect the rejection. Repeat that same role command with `--resync` to send the complete selected views and current facts again. The request, source files, selected contents, update modes, pinned facts, original write targets, ledger instructions, thread and role settings must match. Rejections from versions without a retry identity require inspection before a fresh start. The first edit stays unapplied. Both calls consume quota. This recovery is unavailable for missing receipts, unconfirmed disconnects or a missing thread.

Smart mode estimates space using the UTF-8 length of the proposed resume message after file reuse. Compare `policy.request_bytes` with the actual `request_bytes` when rotating. Under `sync`, `sent_bytes` covers whole files, `reused_bytes` unchanged files and `delta_source_bytes` the original size of changed files sent as patches. Compare `delta_bytes` and `saved_bytes` for reference text alone. The latter includes file labels and excludes receipts. Use the provider counters for token usage. See [paired development, repair and forecast results](../../docs/role-delta-0.4.0.zh-CN.md).

With `--auto-memory`, the controller derives facts locally from the registered plan goal, constraints, replan conditions, step changes and verification descriptions. Use only plans approved for the provider. Put notes on separate lines, e.g. `Decision: api=shared`, `Update: api=public`, `TODO: check CLI`, `Done: check CLI`, `Anchor design=CEDAR-872`. The latest named decision wins and an exact match closes a pending item. The extractor leaves chat, logs and verification command arguments alone. Manual facts remain pinned independently. Update the manual file explicitly to remove its items. Conflicting anchor values and combined facts above 8 KiB fail closed.

Repeat `--auto-memory` for the role once enabled. Register any plan revision before use. The next resume sends the replacement facts once and checks a receipt. Use `--fresh` after inspection to start a role without automatic extraction. The role ledger stores digests and counts for automatic facts. File references and raw facts can appear in Codex history.

### Reviewing changes before handoff

Use `notes` for nonsecret decisions that change during a run. Maintain a UTF-8 file of explicit records inside the project, outside Git metadata and the ledger. For example, save the following lines in `handoff.txt`.

```text
Anchor: queue=FRONT-9
Requirement: preserve the original CLI output
Decision: channel=preview
TODO: check existing clients
```

Preview the active facts locally. The optional prompt reports marked lines missing from the file. Use `--prompt -` for stdin. The preview prints the facts, so review it in a trusted terminal.

```sh
python3 "$ORCHCTL" notes --file handoff.txt --prompt "Decision: channel=preview"
python3 "$ORCHCTL" role --auto-memory --smart-compact --notes-file handoff.txt \
  --approve-notes "$reviewed_sha256" --prompt "Plan the compatibility check."
```

Use the exact `sha256` from the reviewed file. Bind each role separately. Only the first use and changed revisions require approval. Each role keeps checking its pinned file even when the flag is omitted. Keep passing `--auto-memory` if extracting plan facts.

Append lines such as `Update: channel=stable` and `Done: check existing clients`, preview again and pass the new digest on the next call of each role. The controller sends the current snapshot once on revision and again on replacement. It checks the receipt before accepting the result. The update retains the same thread. Earlier text can still exist in the host history. To deliberately replace the approved file, inspect it and use `--fresh --notes-file ... --approve-notes ...`.

Only marked lines in the current user prompt are checked. Recognized labels are `Anchor`, `Requirement`, `Decision`, `Update`, `TODO`, `Done` or their Chinese equivalents. Use a colon and one record per line. Anchor codes are immutable within an append-only history. Named updates replace a previous decision, and an exact task description closes a TODO. Conflicting anchors, unsafe paths, rewrites and missing approvals stop dispatch. Source notes are limited to 256 KiB. The effective facts, including pinned JSON and extracted plan facts, must fit 8 KiB with at most eight anchors. No chat archive is scanned. Unmarked conversation can still be lost.

Compare `by_access.write`, `switched_write_resume`, `by_mode.compact` and `overall` in `usage`. Count cold starts and repair attempts. See the [natural-growth trial](../../docs/role-growth-0.4.0.zh-CN.md) and [autonomous development trial](../../docs/role-smart-0.4.0.zh-CN.md).
