"""Real Codex and Claude Code installs, local scripted responses, one project."""
import json
import shlex
import subprocess
from contextlib import contextmanager
from http.server import ThreadingHTTPServer
from threading import Thread

import smoke_claude
from scripts import smoke_codex


@contextmanager
def endpoint(handler):
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        server.calls = []
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            yield server
        finally:
            server.shutdown()


def relay(temp, project, state, codex, verify, review_again):
    run_id = state["run_id"]
    print("Codex planning, run", run_id)
    root = temp / "claude"
    root.mkdir()

    def receive(write, claude):
        before = claude("status", "--brief")
        assert before["run_id"] == run_id and before["phase"] == "PLANNING"
        assert "Blocked in read-only phase" in write() and not server.target.exists()
        assert run_id in str(server.history[0])
        print("Claude received planning prompt and refused write", run_id)
        plan = {
            "schema_version": "1.0.0", "plan_id": "trial", "run_id": run_id,
            "created_at": state["created_at"], "goal": "Write hello",
            "scope": {"allowed_files": ["target.txt"], "forbidden_files": [], "locked_tests": ["check.py"]},
            "steps": [{"id": "1", "title": "Edit", "files": ["target.txt"],
                       "changes": "Write hello", "verification": "Read back"}],
            "verification_commands": [{"command": shlex.join(verify), "required": True, "expected_exit_code": 0}],
            "replan_conditions": [], "negative_constraints": [],
        }
        (project / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
        codex("scope", "--plan-path", "plan.json")
        codex("phase", "--to", "EXECUTING")
        write()
        assert server.target.read_text() == "hello\n"
        assert run_id in str(server.history[0]) and "phase=EXECUTING" in str(server.history[0])
        claude("phase", "--to", "REVIEWING")
        proof = claude("verify", "--", *verify)
        review_again()
        a, b = codex("status", "--brief"), claude("status", "--brief")
        for key in ("run_id", "phase", "execution_id", "planned_sha256", "latest_verification"):
            assert a[key] and a[key] == b[key]
        print("Both controllers see evidence", proof["evidence"]["evidence_id"])
        server.target.write_text("changed\n")
        try:
            codex("close", "--brief")
        except subprocess.CalledProcessError as error:
            assert "stale:" in error.stdout + error.stderr
        else:
            raise AssertionError("Closed using stale verification")
        server.target.write_text("hello\n")
        fresh = claude("verify", "--", *verify)
        assert fresh["evidence"]["evidence_id"] != proof["evidence"]["evidence_id"]
        assert codex("close", "--brief")["phase"] == "COMPLETED"
        print("PASS: Codex refused stale evidence, Claude verified again, Codex closed", run_id)

    with endpoint(smoke_claude.Fixture) as server:
        smoke_claude.probe(root, server, project, receive)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Assertions required")
    with smoke_codex.loopback_scratch(None) as folder, endpoint(smoke_codex.ScriptedModel) as http:
        smoke_codex.probe(folder, http, marketplace=True, on_handoff=relay)
