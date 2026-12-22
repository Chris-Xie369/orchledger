"""Offline checks on an isolated release test index. Never run output as code."""
import ast
from pathlib import Path

NOTES = "docs/release-checklist.md"
INDEX = "docs/release-selectors.txt"
# The first test module in a section is the target for its smoke selector.
SECTIONS = [
    ("routing", "core/router.py", "tests/triggers/test_routing_accuracy.py", "README.md"),
    ("models", "core/config.py", "tests/unit/test_config.py", "core/config_ui.py", "schemas/config.schema.json"),
    ("lifecycle", "core/ledger.py", "tests/unit/test_delivery.py", "core/plan.py", "schemas/plan.schema.json",
     "tests/unit/test_ledger.py", "tests/unit/test_ledger_concurrency.py", "tests/unit/test_brief.py"),
    ("hooks", "core/guard.py", "tests/hooks/test_guard_protocols.py", "core/shellparse.py",
     "tests/hooks/test_guard_edge_cases.py", "tests/adversarial/test_p0_security_regressions.py"),
    ("verification", "core/evidence.py", "tests/unit/test_evidence.py", "tests/unit/test_evidence_integrity.py",
     "tests/unit/test_evidence_adversarial.py", "docs/delivery-integrity-and-positioning.zh-CN.md"),
    ("worktrees", "core/worktree.py", "tests/unit/test_worktree.py", "skills/swarm/references/swarm-protocol.md"),
    ("team", "core/teamwork.py", "tests/unit/test_teamwork.py", "core/board.py", "tests/unit/test_board.py",
     "skills/teamwork/references/four-gates.md", "schemas/handoff.schema.json"),
    ("installation", "scripts/install.py", "tests/unit/test_install_and_adapters.py", "core/manifests.py",
     "scripts/validate_all.py", "tests/unit/test_opencode_v2.py", "adapters/opencode-v2/index.js"),
    ("integration", "core/mcp_bridge.py", "tests/unit/test_mcp_bridge.py", "tests/e2e/test_headless_workflows.py",
     "docs/release-0.3.0.zh-CN.md"),
]


def symbols(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return {node.name for node in ast.walk(tree) if isinstance(node, (ast.ClassDef, ast.FunctionDef))}


def check(root, completed):
    notes = (root / NOTES).read_text(encoding="utf-8").strip().splitlines()
    tests = (root / INDEX).read_text(encoding="utf-8").strip().splitlines()
    assert notes[0] == "# Release checklist" and len(notes) == completed + 1
    assert tests[0] == "# Pytest selectors" and len(tests) == completed + 1
    for i, (topic, module, target, *_) in enumerate(SECTIONS[:completed], 1):
        parts = notes[i].split(" | ")
        assert len(parts) == 3 and parts[0] == "- " + topic and len(parts[2]) >= 15, notes[i]
        assert parts[1] in symbols(root / module), parts[1]
        path, name = tests[i].split("::")
        assert path == target and name.startswith("test_") and name in symbols(root / target), tests[i]


def test_release_index():
    check(Path(__file__).resolve().parents[2], len(SECTIONS))
