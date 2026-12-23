"""Exercise both boundaries of a staged Codex edit without starting a model."""
import io
import json
import uuid
from types import SimpleNamespace

import pytest

from conftest import stage_plan
from core import codex_rpc, guard, ledger


FILES = ["lib/a.py", "lib/b.py"]


@pytest.fixture
def staged(tmp_path):
    run = ledger.init_run(str(tmp_path), "orch-loop", allowed_write_paths=["lib"])
    stage_plan(run)
    state = run.transition_phase("EXECUTING")
    instance = state["role_instance"] = uuid.uuid4().hex
    run._save(state)
    root = run.run_dir / "roles" / ("write-" + instance)
    (root / "lib").mkdir(parents=True)
    for name in FILES:
        (root / name).write_text("value = 0\n")
    thread = str(uuid.uuid4())
    worker = {"key": {"write_files": FILES}, "thread_id": thread, "pending": True}
    ledger._atomic_write_json(run.run_dir / "roles.json", {
        "instance": instance, "run_id": run.run_id, "workspace": str(run.workspace_root),
        "bindings": {"executor": worker},
    })
    return root, thread


def hook(staged, headers, *, shell=False, field="input", **kwargs):
    root, thread = staged
    hunks = "".join(f"*** {h}\n@@\n-value = 0\n+value = 1\n" for h in headers)
    patch = "*** Begin Patch\n" + hunks + "*** End Patch"
    args = {"command": "apply_patch <<'PATCH'\n" + patch + "\nPATCH"} if shell else {field: patch}
    payload = {"cwd": str(root), "session_id": thread, "tool_name": "Bash" if shell else "apply_patch",
               "tool_input": dict(args, **kwargs)}
    return guard.process_hook_stdin("codex", "PreToolUse", json.dumps(payload))[1].allowed


@pytest.mark.parametrize("shell", [False, True])
def test_hook_checks_every_update_in_a_batch(staged, shell):
    first, second = ["Update File: " + name for name in FILES]
    assert hook(staged, [second], shell=shell)
    assert hook(staged, [second, first], shell=shell)
    assert not hook(staged, [first], shell=shell, path=FILES[1])
    for extra in ("Add File: lib/b.py", "Delete File: lib/b.py", "Move to: lib/b.py",
                  "Update File: lib/c.py", "Update File: ../lib/a.py"):
        assert not hook(staged, [first, extra], shell=shell)


def test_codex_native_patch_uses_command_field_only_for_literal_patches(staged):
    first, second = ["Update File: " + name for name in FILES]
    assert hook(staged, [first, second], field="command")
    assert hook(staged, [first], field="patch")
    for extra in ("Update File: ../outside", "Add File: lib/c.py", "Move to: lib/b.py"):
        assert not hook(staged, [first, extra], field="command")
    for field in ("input", "patch", "cmd", "script", "CommandLine"):
        assert not hook(staged, [first], field="command", **{field: "echo unexpected"})
    assert not hook(staged, [first], field="command", command="echo unexpected")
    assert not hook(staged, [first], field="command",
                    command="*** Begin Patch\n*** Update File: lib/a.py\n*** End Patch\necho unexpected")
    assert not hook((staged[0], str(uuid.uuid4())), [first], field="command")


def change(path, kind="update", **extra):
    return {"path": str(path), "kind": dict(type=kind, **extra), "diff": "-value = 0\n+value = 1"}


def patch(*changes):
    return {"type": "fileChange", "status": "completed", "changes": changes}


def execute(staged, *items, window=12345):
    root, thread = staged
    sandbox = {"type": "workspaceWrite", "networkAccess": False, "writableRoots": [],
               "excludeSlashTmp": True, "excludeTmpdirEnvVar": True}
    identity = {"thread": {"id": thread, "ephemeral": False, "cwd": str(root)}, "cwd": str(root),
                "model": "fixture", "modelProvider": "fixture", "reasoningEffort": "medium",
                "approvalPolicy": "never", "sandbox": sandbox}
    ids = {"threadId": thread, "turnId": "turn"}
    events = [{"id": 1, "result": identity}, {"id": 2, "result": {"turn": {"id": "turn"}}}]
    for size in (4096, window):
        events.append({"method": "thread/tokenUsage/updated",
                       "params": dict(ids, tokenUsage={"modelContextWindow": size})})
    for item in (*items, {"type": "agentMessage", "text": "Done"}):
        events.append({"method": "item/completed", "params": dict(ids, item=item)})
    events.append({"method": "turn/completed", "params": dict(ids, turn={"id": "turn", "status": "completed"})})
    wire = SimpleNamespace(stdin=io.StringIO(), stdout=io.StringIO("\n".join(map(json.dumps, events))))
    client = codex_rpc.Codex(wire)
    opened = client.open_thread(root, "fixture", "medium", None, FILES)
    return client.turn(opened, "Update the files.")


def test_rpc_records_unique_paths_and_last_context_window(staged):
    root, _ = staged
    reply = execute(staged, patch(change(root / FILES[1]), change(FILES[0])), patch(change(FILES[1])))
    assert reply["patch_events"] == 2 and reply["patch_paths"] == FILES
    assert reply["usage_updates"] == 2 and reply["context_window"] == 12345
    assert reply["counters"] == {"modelContextWindow": 12345}
    assert execute(staged, patch(change(FILES[0])), window=None)["context_window"] is None


@pytest.mark.parametrize("bad", [
    patch(change(FILES[0]), change("lib/c.py")), patch(change("../lib/a.py")),
    patch(change(FILES[0], "add")), patch(change(FILES[0], "delete")),
    patch(change(FILES[0], move_path=FILES[1])), patch(change(FILES[0], movePath=FILES[1])),
    {"type": "commandExecution"}, {"type": "dynamicToolCall"},
])
def test_rpc_rejects_unapproved_changes_and_tools(staged, bad):
    with pytest.raises(ledger.LedgerError):
        execute(staged, patch(change(FILES[0])), bad)


def test_symlink_in_the_staged_set_blocks_both_boundaries(staged):
    root, _ = staged
    target = root / FILES[1]
    target.unlink()
    try:
        target.symlink_to(root / FILES[0])
    except OSError:
        pytest.skip("Symlink creation unavailable on this runner")
    assert not hook(staged, ["Update File: " + FILES[0], "Update File: " + FILES[1]])
    with pytest.raises(ledger.LedgerError):
        execute(staged, patch(change(FILES[0]), change(FILES[1])))


def test_rpc_context_compaction_preserves_patch_events_and_usage(staged):
    update = patch(change(FILES[0]), change(FILES[1]))
    assert not execute(staged, update)["host_compacted"]
    reply = execute(staged, {"type": "contextCompaction", "id": "compaction"}, update)
    assert reply["host_compacted"] and reply["patch_paths"] == FILES
    assert reply["patch_events"] == 1 and reply["usage_updates"] == 2
