"""Zero-dependency repository specification, AST, adapter, and live hook probe validator."""

from __future__ import annotations

import ast
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Set, Tuple

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core import __version__, config, ledger  # noqa: E402

FORBIDDEN_NAME_PREFIXES = ("antigravity", "gemini", "claude", "cursor")
PORTABLE_SKILL_FIELDS = frozenset(
    {"name", "description", "license", "compatibility", "metadata", "allowed-tools"}
)
ROOT_PLUGIN_ALLOWED_FIELDS = frozenset(
    {
        "name",
        "displayName",
        "version",
        "description",
        "logo",
        "suggestedPrompts",
        "author",
        "homepage",
        "repository",
        "disabled",
        "license",
    }
)
FORBIDDEN_CLAUDE_AGENT_FIELDS = frozenset({"hooks", "permissionMode"})

STDLIB_ALLOWLIST: Set[str] = set(getattr(sys, "stdlib_module_names", ())) | {
    "__future__",
    "abc",
    "argparse",
    "ast",
    "collections",
    "contextlib",
    "copy",
    "ctypes",
    "datetime",
    "difflib",
    "enum",
    "errno",
    "fcntl",
    "fnmatch",
    "functools",
    "hashlib",
    "http",
    "io",
    "itertools",
    "json",
    "math",
    "msvcrt",
    "os",
    "pathlib",
    "re",
    "shlex",
    "shutil",
    "signal",
    "sqlite3",
    "stat",
    "statistics",
    "string",
    "subprocess",
    "sys",
    "tempfile",
    "textwrap",
    "queue",
    "threading",
    "time",
    "traceback",
    "typing",
    "unittest",
    "uuid",
    "warnings",
    "zipfile",
}


def parse_frontmatter(md_path: Path) -> Tuple[Dict[str, Any], List[str]]:
    """Parse top-level YAML frontmatter keys and return (fields, body_lines)."""
    lines = md_path.read_text(encoding="utf-8").splitlines()
    if not lines or lines[0].strip() != "---":
        raise ValueError("Missing opening YAML frontmatter delimiter '---'.")

    end_idx = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            end_idx = idx
            break
    if end_idx is None:
        raise ValueError("Missing closing YAML frontmatter delimiter '---'.")

    fm_lines = lines[1:end_idx]
    body_lines = lines[end_idx + 1 :]
    fields: Dict[str, Any] = {}
    current_key: str = ""
    for raw_line in fm_lines:
        if not raw_line.strip() or raw_line.lstrip().startswith("#"):
            continue
        if raw_line[0].isspace():
            if current_key:
                prev = fields.get(current_key, "")
                fields[current_key] = (str(prev) + "\n" + raw_line.strip()).strip()
            continue
        if ":" not in raw_line:
            raise ValueError("Malformed frontmatter line: {0}".format(raw_line))
        key, val = raw_line.split(":", 1)
        current_key = key.strip()
        fields[current_key] = val.strip().strip('"').strip("'")
    return fields, body_lines


def check_manifests(errors: List[str], notes: List[str]) -> None:
    root_manifest_path = REPO_ROOT / "adapters/antigravity/plugin.json"
    for name in ("mcp.json", ".mcp.json", "hooks/hooks.json", ".codex-plugin/plugin.json"):
        if (REPO_ROOT / name).exists():
            errors.append(f"Unexpected automatic entry point: {name}")
    for path in ("plugin.json", "adapters/local/mcp.json", ".agents/plugins/marketplace.json",
                 ".claude-plugin/marketplace.json", "adapters/local/plugin.json", "adapters/local/.claude-plugin/plugin.json"):
        try:
            record = json.loads((REPO_ROOT / path).read_text(encoding="utf-8"))
            if path.endswith("marketplace.json"):
                if record.get("name") != "orchledger-marketplace" or [e["name"] for e in record["plugins"]] != ["orchledger"]:
                    errors.append(f"Unexpected marketplace identity in {path}")
            elif path.endswith("/mcp.json"):
                if set(record["mcpServers"]) != {"orchledger"} or record["mcpServers"]["orchledger"]["type"] != "stdio":
                    errors.append("Expected the local orchledger STDIO server.")
            elif record.get("name") != "orchledger" or record.get("version") != __version__:
                errors.append(f"Unexpected name or version in {path}")
        except (ValueError, OSError, KeyError, AttributeError, TypeError) as exc:
            errors.append(f"Invalid or missing {path}: {exc}")
    if not root_manifest_path.exists():
        errors.append("Missing native Antigravity plugin.json.")
        return

    if (REPO_ROOT / ".antigravity-plugin" / "plugin.json").exists():
        errors.append(
            "Both plugin.json and .antigravity-plugin/plugin.json exist; keep only root plugin.json for --strict compliance."
        )

    try:
        manifest = json.loads(root_manifest_path.read_text(encoding="utf-8"))
    except Exception as exc:
        errors.append("Invalid JSON in plugin.json: {0}".format(exc))
        return

    if (manifest.get("name"), manifest.get("displayName"), manifest.get("version")) != (
            "orchledger", "OrchLedger", __version__):
        errors.append("Unexpected Antigravity identity.")
    unknown_keys = set(manifest.keys()) - ROOT_PLUGIN_ALLOWED_FIELDS
    if unknown_keys:
        errors.append(
            "plugin.json contains unsupported top-level fields: {0}".format(
                sorted(unknown_keys)
            )
        )

    for key in ("name", "displayName"):
        val = str(manifest.get(key) or "")
        if not val:
            errors.append("plugin.json missing required '{0}'.".format(key))
            continue
        lower_val = val.lower()
        for prefix in FORBIDDEN_NAME_PREFIXES:
            if lower_val.startswith(prefix):
                errors.append(
                    "plugin.json '{0}' ('{1}') uses forbidden prefix '{2}'.".format(
                        key, val, prefix
                    )
                )

    logo_rel = manifest.get("logo")
    if not logo_rel or not (REPO_ROOT / str(logo_rel)).is_file():
        errors.append("plugin.json logo path missing or does not exist: {0}".format(logo_rel))

    cc_manifest_path = REPO_ROOT / ".claude-plugin" / "plugin.json"
    if not cc_manifest_path.exists():
        errors.append("Missing .claude-plugin/plugin.json.")
    else:
        try:
            cc_manifest = json.loads(cc_manifest_path.read_text(encoding="utf-8"))
            cc_name = str(cc_manifest.get("name") or "")
            if cc_name != "orchledger" or cc_manifest.get("version") != __version__:
                errors.append("Unexpected Claude Code identity.")
            if any(cc_name.lower().startswith(p) for p in FORBIDDEN_NAME_PREFIXES):
                errors.append(
                    "Claude Code plugin name '{0}' uses forbidden prefix.".format(cc_name)
                )
        except Exception as exc:
            errors.append("Invalid Claude Code plugin.json: {0}".format(exc))

    notes.append("Manifests checked cleanly (name={0}).".format(manifest.get("name")))


def check_schemas(errors: List[str], notes: List[str]) -> None:
    expected = ("ledger.schema.json", "plan.schema.json", "handoff.schema.json", "config.schema.json")
    for fname in expected:
        fpath = REPO_ROOT / "schemas" / fname
        if not fpath.is_file():
            errors.append("Missing schema file: schemas/{0}".format(fname))
            continue
        try:
            data = json.loads(fpath.read_text(encoding="utf-8"))
        except Exception as exc:
            errors.append("Invalid JSON in schemas/{0}: {1}".format(fname, exc))
            continue
        if fname == "config.schema.json":
            efforts = tuple(
                data.get("$defs", {})
                .get("role_spec", {})
                .get("properties", {})
                .get("effort", {})
                .get("enum", [])
            )
            if efforts != config.VALID_EFFORTS:
                errors.append("config.schema.json effort enum out of sync with core/config.py.")
        if fname == "ledger.schema.json":
            props = data.get("properties", {})
            modes = tuple(props.get("active_mode", {}).get("enum", []))
            phases = tuple(props.get("phase", {}).get("enum", []))
            integrity = tuple(props.get("integrity_mode", {}).get("enum", []))
            triggers = tuple(
                props.get("escalation_history", {})
                .get("items", {})
                .get("properties", {})
                .get("trigger", {})
                .get("enum", [])
            )
            if modes != ledger.VALID_MODES:
                errors.append("ledger.schema.json active_mode enum out of sync with core/ledger.py.")
            if phases != ledger.VALID_PHASES:
                errors.append("ledger.schema.json phase enum out of sync with core/ledger.py.")
            if integrity != ledger.VALID_INTEGRITY_MODES:
                errors.append("ledger.schema.json integrity_mode enum out of sync with core/ledger.py.")
            if triggers != ledger.VALID_TRIGGERS:
                errors.append("ledger.schema.json triggers enum out of sync with core/ledger.py.")
    notes.append("Schemas validated and synced with core/ledger.py.")


def check_skills(errors: List[str], notes: List[str]) -> None:
    skills_dir = REPO_ROOT / "skills"
    skill_files = sorted(skills_dir.glob("*/SKILL.md"))
    if not skill_files:
        errors.append("No skills/*/SKILL.md files found.")
        return

    link_re = re.compile(r"\[[^\]]+\]\((\./[^)]+)\)")
    for skill_md in skill_files:
        try:
            fields, body_lines = parse_frontmatter(skill_md)
        except Exception as exc:
            errors.append("{0}: {1}".format(skill_md.relative_to(REPO_ROOT), exc))
            continue

        disallowed = set(fields.keys()) - PORTABLE_SKILL_FIELDS
        if disallowed:
            errors.append(
                "{0}: disallowed non-portable frontmatter keys: {1}".format(
                    skill_md.relative_to(REPO_ROOT), sorted(disallowed)
                )
            )
        if fields.get("name") != skill_md.parent.name:
            errors.append(
                "{0}: frontmatter name '{1}' != directory '{2}'.".format(
                    skill_md.relative_to(REPO_ROOT), fields.get("name"), skill_md.parent.name
                )
            )
        if not fields.get("description"):
            errors.append("{0}: missing required description.".format(skill_md.relative_to(REPO_ROOT)))

        if len(body_lines) > 500:
            errors.append(
                "{0}: body exceeds 500 lines ({1} lines).".format(
                    skill_md.relative_to(REPO_ROOT), len(body_lines)
                )
            )

        body_text = "\n".join(body_lines)
        for rel_target in link_re.findall(body_text):
            target_path = (skill_md.parent / rel_target).resolve()
            if not target_path.exists():
                errors.append(
                    "{0}: broken relative link '{1}'.".format(
                        skill_md.relative_to(REPO_ROOT), rel_target
                    )
                )
    notes.append("Validated {0} skill(s) against agentskills.io portability rules.".format(len(skill_files)))


def check_python_stdlib_and_compat(errors: List[str], notes: List[str]) -> None:
    py_files = sorted((REPO_ROOT / "core").glob("*.py")) + sorted((REPO_ROOT / "scripts").glob("*.py"))
    # The offline Codex probe shares cleanup with live trials. Audit that
    # local dependency under the same rules, without allowing other test imports.
    helper = REPO_ROOT / "tests" / "live_workspace.py"
    py_files.append(helper)
    checked = 0
    for py_file in py_files:
        checked += 1
        source = py_file.read_text(encoding="utf-8")
        try:
            tree = ast.parse(source, filename=str(py_file), feature_version=(3, 9))
        except SyntaxError as exc:
            errors.append("{0}: syntax error: {1}".format(py_file.relative_to(REPO_ROOT), exc))
            continue

        match_cls = getattr(ast, "Match", None)
        for node in ast.walk(tree):
            if match_cls is not None and isinstance(node, match_cls):
                errors.append(
                    "{0}: uses Python 3.10+ match/case syntax.".format(py_file.relative_to(REPO_ROOT))
                )
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    if top not in STDLIB_ALLOWLIST and top != "core":
                        errors.append(
                            "{0}: forbidden non-stdlib import '{1}'.".format(
                                py_file.relative_to(REPO_ROOT), alias.name
                            )
                        )
            elif isinstance(node, ast.ImportFrom):
                if node.level == 0 and node.module:
                    if py_file == REPO_ROOT / "scripts" / "smoke_codex.py" and node.module == helper.stem:
                        continue
                    # Local script modules are already in this same audited set.
                    if (py_file.parent == REPO_ROOT / "scripts" and node.module.startswith("scripts.")
                            and REPO_ROOT.joinpath(*node.module.split(".")).with_suffix(".py") in py_files):
                        continue
                    top = node.module.split(".")[0]
                    if top not in STDLIB_ALLOWLIST and top != "core":
                        errors.append(
                            "{0}: forbidden non-stdlib import from '{1}'.".format(
                                py_file.relative_to(REPO_ROOT), node.module
                            )
                        )
    notes.append("AST stdlib & Python 3.9+ compatibility check passed on {0} files.".format(checked))


def check_claude_agents(errors: List[str], notes: List[str]) -> None:
    agents_dir = REPO_ROOT / "adapters" / "claude-code" / "agents"
    agent_files = sorted(agents_dir.glob("*.md"))
    if not agent_files:
        errors.append("No Claude Code subagent definitions found.")
        return

    for agent_md in agent_files:
        try:
            fields, _ = parse_frontmatter(agent_md)
        except Exception as exc:
            errors.append("{0}: {1}".format(agent_md.relative_to(REPO_ROOT), exc))
            continue
        forbidden = set(fields.keys()) & FORBIDDEN_CLAUDE_AGENT_FIELDS
        if forbidden:
            errors.append(
                "{0}: contains forbidden Claude plugin subagent keys: {1}".format(
                    agent_md.relative_to(REPO_ROOT), sorted(forbidden)
                )
            )
    notes.append("Validated {0} Claude Code subagent(s) (no hooks/permissionMode).".format(len(agent_files)))


def check_all_adapters(errors: List[str], notes: List[str]) -> None:
    json_targets = (
        REPO_ROOT / "adapters" / "claude-code" / "hooks" / "hooks.json",
        REPO_ROOT / "adapters" / "codex" / "hooks.json",
        REPO_ROOT / "adapters" / "opencode" / "opencode.json",
        REPO_ROOT / "adapters" / "hermes" / "config.json",
    )
    for target in json_targets:
        if not target.is_file():
            errors.append("Missing adapter config: {0}".format(target.relative_to(REPO_ROOT)))
            continue
        try:
            json.loads(target.read_text(encoding="utf-8"))
        except Exception as exc:
            errors.append("Invalid JSON in {0}: {1}".format(target.relative_to(REPO_ROOT), exc))

    codex_toml = REPO_ROOT / "adapters" / "codex" / "config.toml"
    if not codex_toml.is_file() or codex_toml.stat().st_size == 0:
        errors.append("Missing or empty adapters/codex/config.toml.")
    notes.append("Validated all four platform adapters (claude-code, codex, opencode, hermes).")


def check_antigravity_hooks_live(errors: List[str], notes: List[str]) -> None:
    hooks_path = REPO_ROOT / "adapters/antigravity/hooks.json"
    if not hooks_path.is_file():
        errors.append("Missing native Antigravity hooks.json.")
        return
    try:
        hooks_cfg = json.loads(hooks_path.read_text(encoding="utf-8"))
    except Exception as exc:
        errors.append("Invalid JSON in hooks.json: {0}".format(exc))
        return

    if not isinstance(hooks_cfg, dict) or not hooks_cfg:
        errors.append("hooks.json must be a non-empty JSON object.")
        return

    with tempfile.TemporaryDirectory() as idle_dir:
        sample_payloads = {
            "PreToolUse": json.dumps(
                {"toolCall": {"id": "probe-1", "name": "read_file", "args": {"Path": "plugin.json"}}, "cwd": idle_dir}
            ),
            "PostToolUse": json.dumps(
                {"toolCall": {"id": "probe-1", "name": "read_file", "args": {"Path": "plugin.json"}}, "cwd": idle_dir}
            ),
            "PreInvocation": json.dumps(
                {"invocationNum": 1, "lastUserInput": "probe", "cwd": idle_dir}
            ),
            "Stop": json.dumps(
                {"executionNum": 1, "terminationReason": "NO_TOOL_CALL", "cwd": idle_dir}
            ),
        }

        for event, payload in sample_payloads.items():
            proc = subprocess.run(
                [sys.executable, "core/guard.py", "--host", "antigravity", "--event", event],
                cwd=str(REPO_ROOT),
                input=payload,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=10,
            )
            if proc.returncode != 0:
                errors.append(
                    "Antigravity live hook probe failed for {0} (exit {1}): {2}".format(
                        event, proc.returncode, proc.stderr
                    )
                )
                continue
            try:
                parsed = json.loads(proc.stdout)
            except Exception as exc:
                errors.append("Antigravity hook {0} produced invalid JSON: {1}".format(event, exc))
                continue
            expected = {
                "PreToolUse": {"decision": "allow"},
                "PostToolUse": {},
                "PreInvocation": {},
                "Stop": {"decision": "allow"},
            }
            if parsed != expected[event]:
                errors.append("Unexpected Antigravity {0} response on idle workspace: {1}".format(event, parsed))

    notes.append("Antigravity subprocess hook protocol probes ran for all 4 events.")


def main() -> int:
    errors: List[str] = []
    notes: List[str] = []

    check_manifests(errors, notes)
    check_schemas(errors, notes)
    check_skills(errors, notes)
    check_python_stdlib_and_compat(errors, notes)
    check_claude_agents(errors, notes)
    check_all_adapters(errors, notes)
    check_antigravity_hooks_live(errors, notes)

    for note in notes:
        print("[PASS] {0}".format(note))
    for err in errors:
        print("[FAIL] {0}".format(err))

    if errors:
        print("\nValidation failed with {0} error(s).".format(len(errors)))
        return 1

    print("\nAll validation checks passed (0 errors).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
