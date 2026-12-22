"""Optional local measurement: uv run --no-project --with tiktoken==0.14.0 tests/measure_context.py

Only the six JSON responses are counted. Paths, timestamps and random IDs vary.
This is not a measurement of host prompts, provider cache hits or billed usage.
"""
import contextlib
import io
import json
import os
import sys
import tempfile
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from conftest import stage_plan
from core import ledger, orchctl


def cli(workspace, *args, code=0):
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        result = orchctl.main(["--workspace", str(workspace), *args])
    if result != code:
        raise AssertionError(output.getvalue())
    return output.getvalue()


def sample_inputs(count):
    # This last flag belongs to the child, even when the outer command uses --brief.
    return ["file%03d.py" % i for i in range(count)], [sys.executable, "-c", "print('ok')", "--brief"]


def collect_replies(ws, allowed, argv, brief):
    """Run the same isolated fixture for the regression test and token measurement."""
    ws.mkdir()
    flags = ["--brief"] if brief else []
    replies = {"init": cli(ws, "init", *flags, "--mode", "orch-loop", "--run-id", "cost-sample")}
    run = ledger.load_active_run(ws)
    run.update_scope(allowed_write_paths=allowed)
    stage_plan(run, argv)
    path = ".orch/runs/cost-sample/artifacts/plan.json"
    replies["scope"] = cli(ws, "scope", *flags, "--plan-path", path)
    for phase in ("EXECUTING", "REVIEWING"):
        replies[phase] = cli(ws, "phase", *flags, "--to", phase)
    replies["verify"] = cli(ws, "verify", *flags, "--", *argv)
    replies["close"] = cli(ws, "close", *flags)
    return run, replies


def main():
    import tiktoken

    encoding = tiktoken.get_encoding("o200k_base")
    print(f"tiktoken {tiktoken.__version__}, {encoding.name}, CLI stdout only")
    print("paths mode init scope EXECUTING REVIEWING verify close total_tokens total_bytes")
    with tempfile.TemporaryDirectory(prefix="orch-context-") as tmp:
        os.environ["ORCH_SUITE_CONFIG_HOME"] = str(Path(tmp) / "home")
        for count in (1, 100):
            allowed, argv = sample_inputs(count)
            for brief in (False, True):
                ws = Path(tmp) / (("short" if brief else "whole") + str(count))
                _, replies = collect_replies(ws, allowed, argv, brief)
                if json.loads(replies["close"])["phase"] != "COMPLETED":
                    raise RuntimeError("Measurement run did not complete")
                tokens = [len(encoding.encode_ordinary(text)) for text in replies.values()]
                size = sum(len(text.encode("utf-8")) for text in replies.values())
                print(count, "brief" if brief else "default", *tokens, sum(tokens), size)


if __name__ == "__main__":
    main()
