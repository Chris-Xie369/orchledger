# OpenAI Codex CLI Adapter (OrchLedger)

This directory provides Codex CLI profile templates, hook mappings, and workspace instructions backed by `core/guard.py --host codex`.

## Contents

- `config.toml`: Defines `orch-planner` (`read-only`, high reasoning) and `orch-executor` (`workspace-write`, medium reasoning) profiles.
- `hooks.json`: Maps `PreToolUse`, `PostToolUse`, `UserPromptSubmit`, and `Stop` to `core/guard.py --host codex`.
- `AGENTS.md`: Workspace instruction bridge referencing `skills/orchestrator/SKILL.md` and `core/orchctl.py`.

## Activate the generated hooks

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

CI runs `python scripts/smoke_codex.py` on clean runners with Codex CLI 0.177.4.
It uses a temporary home and a scripted loopback endpoint, and trusts enabled
hooks for **that invocation only**. Run it only on a clean machine where all
system hooks have already been reviewed. The test sets effort explicitly and
checks two resumed threads. It does not measure a provider's cache or charges.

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

Use the following example only in `EXECUTING` with an approved target. The controller will apply a successful edit directly to that file.

```bash
python3 "$ORCHCTL" role --write-file src/target.py --compact-after 8 --handoff-file decisions.txt --prompt "Apply the agreed change."
python3 "$ORCHCTL" usage --details
```

- The executor gets a disposable directory with one copy of an existing in-scope UTF-8 file up to 1 MiB. It needs the current snippet or an approved reference in the prompt to compose a patch. Codex receives a workspace-write sandbox with no extra writable roots or sandbox network access. CLI tool availability and read access still depend on your host. The controller checks completed patch events and rejects other command results. This check occurs after tool use. Use trusted projects, prompts and host settings.
- The controller checks the frozen plan, locked tests, original file, permissions and staging tree before replacing the file. Check the actual diff and rerun verification. A completed response rejected at publication can still appear in usage with `rejected`. An unconfirmed operation can leave a staging directory after a crash. Inspect it before retrying. Changing the target or read/write mode requires `--fresh`.
- Compaction is opt-in on each call. `--compact-after N` checks the completed turns on that role's current thread. At the threshold the next call validates the old thread and starts a distinct one. No summarization model is called. The checkpoint includes ledger scope, constraints, recent phases and edited paths, verification metadata and optional UTF-8 notes up to 8 KiB. Approve this content for your provider first. The checkpoint replaces the normal initial reference files. Unrecorded details may disappear.
- `usage` separates `by_access.write`, `switched_write_resume` and `by_mode.compact`. Include compact turns in overall comparisons. A smaller thread may read less from cache. See the [paired experiment](../../docs/role-long-0.4.0.zh-CN.md).
