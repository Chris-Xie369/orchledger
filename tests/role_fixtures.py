"""Shared isolated Codex role fixtures for the end-to-end suites."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import stage_plan
from core import ledger, orchctl


# Each CLI call opens a new server. Keep the request log and last turn IDs outside the project.
SERVER = """
import hashlib
import json
import sys
import uuid
from pathlib import Path

log = Path(sys.argv[1])
fault = sys.argv[2]
project = Path(sys.argv[3])
previous = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

def send(**message):
    print(json.dumps(message), flush=True)

def tokens(n):
    # The first turn is cold and each subsequent one reads a longer cached prefix.
    return dict(inputTokens=200*n-100, cachedInputTokens=170*n-160, outputTokens=10*n,
                reasoningOutputTokens=2*n, totalTokens=210*n-100)

def usage(ids, n):
    total = tokens(n)
    prior = tokens(n - 1) if n > 1 else {}
    last = {k: v - prior.get(k, 0) for k, v in total.items()}
    send(method="thread/tokenUsage/updated",
         params=dict(**ids, tokenUsage=dict(last=last, total=total, modelContextWindow=4096)))

def answer(message):
    # Read facts from the actual wire prompt, without consulting the ledger or memory file.
    text = "Fixture answer"
    body, _, request = message.partition("\\nCurrent request:\\n")
    if "ORCH_ACK " not in request or fault == "no-receipt":
        return text
    digest = hashlib.sha256(body.encode("utf-8")).hexdigest()[:16]
    assert "ORCH_ACK " + digest in request
    pinned = body.partition("\\nPinned facts:\\n")[2]
    # Incremental turns challenge the role on facts loaded earlier on this thread.
    if not pinned:
        for prior in reversed(previous):
            if prior["method"] == "turn/start" and prior["params"]["threadId"] == thread:
                wire = prior["params"]["input"][0]["text"]
                pinned = wire.partition("\\nCurrent request:\\n")[0].partition("\\nPinned facts:\\n")[2]
                if pinned:
                    break
    facts = json.loads(pinned.partition("\\n")[0] or "{}")
    anchors = facts.get("anchors", {})
    codes = [anchors[name] for name in sorted(anchors)]
    if fault == "bad-receipt":
        digest = "incorrect"
    if fault == "bad-anchor":
        codes = ["WRONG"]
    return text + "\\n" + " ".join(["ORCH_ACK", digest] + codes)

for line in sys.stdin:
    request = json.loads(line)
    with log.open("a", encoding="utf-8") as file:
        print(json.dumps(request), file=file)
    method = request.get("method")
    if "id" not in request:
        continue
    key = request["id"]
    params = request["params"]
    if method == "initialize":
        send(id=key, result={"userAgent": "fixture"})
    elif method in ("thread/start", "thread/resume"):
        thread = params.get("threadId") or str(uuid.uuid4())
        if method == "thread/resume" and fault in ("archived", "other-archived"):
            name = thread if fault == "archived" else str(uuid.uuid4())
            reason = f"session {name} is archived. Run `codex unarchive {name}` to unarchive it first."
            send(id=key, error={"code": -32600, "message": reason})
            continue
        if method == "thread/resume" and fault in ("missing", "auth"):
            reason = "no rollout found for thread id " + thread if fault == "missing" else "login required"
            send(id=key, error={"code": -32600, "message": reason})
            continue
        if fault == "wrong-id":
            thread = str(uuid.uuid4())
        cwd = str(Path.cwd().parent if fault == "wrong-root" else Path.cwd())
        writing = params["sandbox"] == "workspace-write"
        sandbox = dict(type="readOnly", networkAccess=False)
        if (writing and fault != "read-only") or fault == "writable":
            sandbox.update(type="workspaceWrite", excludeSlashTmp=True, excludeTmpdirEnvVar=True,
                           writableRoots=[str(project)] if fault == "extra-root" else [])
        send(id=key, result=dict(
            thread=dict(id=thread, cwd=cwd, modelProvider="openai", ephemeral=False),
            cwd=cwd, sandbox=sandbox, approvalPolicy="never",
            model="different" if fault == "model" else "fixture-model", modelProvider="openai",
            reasoningEffort="low" if fault == "effort" else params["config"]["model_reasoning_effort"]))
    elif method == "thread/turns/list":
        assert params["itemsView"] == "notLoaded" and params["limit"] == 1
        tail = "external" if fault == "extra-turn" else (log.parent / thread).read_text()
        send(id=key, result={"data": [{"id": tail, "status": "completed"}]})
    elif method == "turn/start":
        if fault == "disconnect":
            break
        turn = str(uuid.uuid4())
        (log.parent / thread).write_text(turn)
        send(id=key, result={"turn": {"id": turn}})
        ids = dict(threadId=thread, turnId=turn)
        if fault == "host-compact":
            send(method="item/completed", params=dict(**ids, item=dict(type="contextCompaction", id="compact")))
        elif fault == "thread-compacted":
            send(method="thread/compacted", params=ids)
        elif fault == "unrelated-compaction":
            send(method="thread/compacted", params=dict(threadId=thread, turnId="earlier"))
            send(method="item/completed", params=dict(
                threadId="other", turnId=turn, item=dict(type="contextCompaction", id="compact")))
        n = 1 + sum(m["method"] == "turn/start" and m["params"]["threadId"] == thread for m in previous)
        if writing:
            # One model request for the patch and another for the answer.
            n *= 2
            usage(ids, n - 1)
            target = Path.cwd() / "src.py"
            assert not target.samefile(project / "src.py")
            old = target.read_text().strip()
            new = "value = " + str(1 + int(old.split()[-1]))
            target.write_text(new + "\\n")
            change = dict(path=str(target), kind=dict(type="update"), diff="-" + old + "\\n+" + new)
            if fault == "wrong-patch":
                change["path"] = str(project / "src.py")
            if fault != "missing-patch":
                send(method="item/completed", params=dict(**ids, item=dict(
                    type="fileChange", status="completed", id="patch", changes=[change])))
            if fault == "lost-write":
                break
        send(method="item/completed", params=dict(**ids, item=dict(
            type="agentMessage", phase="final_answer", id="answer", text=answer(params["input"][0]["text"]))))
        usage(ids, n)
        # Interleaved events must not overwrite this turn's usage or answer.
        send(method="thread/tokenUsage/updated", params=dict(
            threadId=thread, turnId="stale", tokenUsage=dict(last=tokens(9), total=tokens(9))))
        send(method="item/completed", params=dict(
            threadId="other", turnId=turn, item=dict(type="agentMessage", text="unrelated")))
        send(method="turn/completed", params=dict(threadId=thread, turn=dict(id=turn, status="completed")))
    else:
        send(id=key, error=dict(code=-32601, message="Unknown method"))
"""


@pytest.fixture
def client(tmp_path, monkeypatch, capsys):
    project = tmp_path / "sample project"
    project.mkdir()
    monkeypatch.setenv("ORCHLEDGER_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex-home"))
    log = tmp_path / "requests.jsonl"
    which, popen = shutil.which, subprocess.Popen

    def find(name, *args, **kwargs):
        if Path(name).stem == "codex":
            return str(tmp_path / "codex")
        return which(name, *args, **kwargs)

    def launch(cmd, *args, **kwargs):
        if Path(cmd[0]).stem == "codex":
            assert "app-server" in cmd
            cmd = [sys.executable, "-u", "-c", SERVER, str(log), cli.fault, str(project)]
        return popen(cmd, *args, **kwargs)

    def cli(*args, code=0):
        rc = orchctl.main(["--workspace", str(project), *args])
        out = capsys.readouterr()
        assert rc == code, out
        return json.loads(out.out)

    def calls(method):
        if not log.exists():
            return []
        return [r["params"] for r in map(json.loads, log.read_text().splitlines()) if r["method"] == method]

    cli.fault = ""
    monkeypatch.setattr(shutil, "which", find)
    monkeypatch.setattr(subprocess, "Popen", launch)
    cli("init", "--mode", "orch-loop")
    return cli, calls, ledger.load_active_run(project)


@pytest.fixture
def scoped(client):
    cli, calls, run = client
    target = run.workspace_root / "src.py"
    target.write_text("value = 0\n")
    run.update_scope(allowed_write_paths=[target.name])
    stage_plan(run)
    return cli, calls, run, target
