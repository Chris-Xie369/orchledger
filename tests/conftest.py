"""Shared sample plans for tests of the run lifecycle."""
import json
import shlex
import sys

pytest_plugins = ("role_fixtures",)


def stage_plan(run, argv=None):
    state = run.load()
    command = argv or [sys.executable, "-c", "print('verified')"]
    plan = {
        "schema_version": "1.0.0",
        "plan_id": "fixture-plan",
        "run_id": run.run_id,
        "goal": "Exercise a planned run",
        "created_at": "2026-12-05T00:00:00Z",
        "scope": {
            "allowed_files": state["allowed_write_paths"],
            "forbidden_files": [],
            "locked_tests": state["locked_tests"],
        },
        "steps": [{"id": "1", "title": "Implement", "files": [], "changes": "Fixture", "verification": "Run check"}],
        "verification_commands": [{"command": shlex.join(command), "expected_exit_code": 0, "required": True}],
        "replan_conditions": [],
        "negative_constraints": state["negative_constraints"],
    }
    path = run.run_dir / "artifacts" / "plan.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(plan), encoding="utf-8")
    run.update_scope(plan_path=str(path))
