"""Cross-platform installer (single-skill or full bundle) and doctor health probe."""

from __future__ import annotations

import argparse
import json
import os
import shlex
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core import build_info
from core.ledger import _orch_lock
from core.manifests import dump_json, hooks_for

SUPPORTED_INSTALL_HOSTS = (
    "antigravity",
    "claude-code",
    "codex",
    "opencode",
    "hermes",
    "all",
)

HOOK_PROBE_HOSTS = ("antigravity", "claude-code", "codex", "hermes")


def available_skills() -> List[str]:
    skills_dir = REPO_ROOT / "skills"
    return sorted(p.parent.name for p in skills_dir.glob("*/SKILL.md"))


def _resolve_selected_skills(skills_arg: str) -> List[str]:
    all_sk = available_skills()
    if not skills_arg or skills_arg.strip().lower() == "all":
        return all_sk
    requested = [item.strip() for item in skills_arg.split(",") if item.strip()]
    unknown = [item for item in requested if item not in all_sk]
    if unknown:
        raise ValueError(
            "Unknown skill(s): {0}. Available: {1}".format(
                ", ".join(unknown), ", ".join(all_sk)
            )
        )
    return requested


def _ignore_pycache(_dir: str, names: List[str]) -> List[str]:
    return [n for n in names if n in ("__pycache__", ".DS_Store") or n.endswith(".pyc")]


def _copy_tree(src: Path, dst: Path, dry_run: bool, copied: List[str]) -> None:
    if not src.exists():
        return
    if src.is_file():
        copied.append(str(dst))
        if not dry_run:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(str(src), str(dst))
        return

    for item in sorted(src.rglob("*")):
        if item.is_dir():
            continue
        if "__pycache__" in item.parts or item.name == ".DS_Store" or item.suffix == ".pyc":
            continue
        rel = item.relative_to(src)
        target = dst / rel
        copied.append(str(target))
        if not dry_run:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(str(item), str(target))


def _default_dest(host: str) -> Path:
    home = Path.home()
    mapping = {
        "antigravity": home / ".gemini" / "config" / "plugins" / "orchledger",
        "claude-code": home / ".claude" / "plugins" / "orchledger",
        "codex": home / ".codex" / "orchledger",
        "opencode": home / ".config" / "opencode" / "orchledger",
        "hermes": home / ".hermes" / "plugins" / "orchledger",
        "all": home / ".orchledger" / "bundle",
    }
    return mapping[host]


def install_bundle(
    host: str,
    skills: List[str],
    dest: Path,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Install selected skills, shared core, schemas, and host adapter files into dest."""
    copied: List[str] = []
    dest = dest.resolve()

    # Always install shared deterministic core & schemas
    _copy_tree(REPO_ROOT / "core", dest / "core", dry_run, copied)
    _copy_tree(REPO_ROOT / "schemas", dest / "schemas", dry_run, copied)

    # Install only selected skills
    for skill_name in skills:
        _copy_tree(REPO_ROOT / "skills" / skill_name, dest / "skills" / skill_name, dry_run, copied)

    python = "python" if os.name == "nt" else "python3"
    def quote(path: Path) -> str:
        return subprocess.list2cmdline([str(path)]) if os.name == "nt" else shlex.quote(str(path))

    def write_config(relative: str, config: Dict[str, Any]) -> None:
        path = dest / relative
        if str(path) not in copied:
            copied.append(str(path))
        if not dry_run:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(dump_json(config), encoding="utf-8")

    def read_config(relative: str) -> Dict[str, Any]:
        return json.loads((REPO_ROOT / relative).read_text(encoding="utf-8"))

    if host in ("antigravity", "all"):
        manifest = read_config("plugin.json")
        if host == "antigravity" and not skills:
            manifest["description"] = "Cross-host agent delivery ledger, verification and lifecycle hooks."
            manifest.pop("suggestedPrompts", None)
        write_config("plugin.json", manifest)
        write_config("hooks.json", hooks_for("antigravity", python=python))
        if skills:
            _copy_tree(REPO_ROOT / "rules", dest / "rules", dry_run, copied)
        _copy_tree(REPO_ROOT / "assets", dest / "assets", dry_run, copied)

    if host == "claude-code":
        cc_root = REPO_ROOT / "adapters" / "claude-code"
        _copy_tree(cc_root / "agents", dest / "agents", dry_run, copied)
        _copy_tree(cc_root / "README.md", dest / "README.md", dry_run, copied)
        manifest = read_config("adapters/claude-code/.claude-plugin/plugin.json")
        manifest["skills"] = "./skills"
        write_config(".claude-plugin/plugin.json", manifest)
        write_config("hooks/hooks.json", hooks_for("claude-code", '"${CLAUDE_PLUGIN_ROOT}/core/guard.py"', python))
    elif host in ("codex", "opencode", "hermes"):
        _copy_tree(REPO_ROOT / "adapters" / host, dest, dry_run, copied)
        _copy_tree(REPO_ROOT / "rules", dest / "rules", dry_run, copied)
        if host in ("codex", "hermes"):
            write_config("hooks.json", hooks_for(host, quote(dest / "core/guard.py"), python))
        if host == "opencode":
            config = read_config("adapters/opencode/opencode.json")
            config["instructions"] = [str(dest / "AGENTS.md"), str(dest / "rules/AGENTS.md")] + [
                str(dest / "skills" / skill / "SKILL.md") for skill in skills
            ]
            config["plugin"] = [(dest / "plugins/orch-guard.js").as_uri()]
            config["mcp"]["orchledger"]["command"] = [python, str(dest / "core/mcp_bridge.py")]
            write_config("opencode.json", config)
            # V2 loads a directory with setup(ctx), while V1 needs a file URL.
            plugin_dir = dest / "plugins" / "orch-guard-v2"
            _copy_tree(REPO_ROOT / "adapters/opencode-v2", plugin_dir, dry_run, copied)
            config.pop("plugin")
            config["plugins"] = [str(plugin_dir)]
            write_config("opencode-v2.json", config)
        elif host == "hermes":
            config = read_config("adapters/hermes/config.json")
            config["skills_dir"] = str(dest / "skills")
            config["rules_file"] = str(dest / "rules/AGENTS.md")
            config["guard_command"] = "{} {} --host hermes".format(python, quote(dest / "core/guard.py"))
            config["ctl_command"] = "{} {}".format(python, quote(dest / "core/orchctl.py"))
            config["mcp_bridge"]["command"] = [python, str(dest / "core/mcp_bridge.py")]
            write_config("config.json", config)
    elif host == "all":
        _copy_tree(REPO_ROOT / "adapters", dest / "adapters", dry_run, copied)

    return {
        "host": host,
        "skills": skills,
        "dest": str(dest),
        "dry_run": dry_run,
        "files_count": len(copied),
        "files": copied,
    }


def _existing_antigravity_install(dest: Path) -> bool:
    if not dest.exists():
        return False
    if not dest.is_dir():
        raise ValueError("Antigravity installation destination is not a directory.")
    if any(dest.iterdir()):
        manifest = dest / "plugin.json"
        installed = json.loads(manifest.read_text(encoding="utf-8")) if manifest.is_file() else None
        if not isinstance(installed, dict) or installed.get("name") != "orchledger":
            raise ValueError("Choose an empty directory or an existing OrchLedger installation (plugin ID orchledger).")
    return True


def install_antigravity(skills: List[str], dest: Path, dry_run: bool) -> Dict[str, Any]:
    """Stage the new bundle and retain the previous installation outside plugin discovery."""
    if dest.is_symlink():
        raise ValueError("Use the actual Antigravity installation directory instead of a symlink.")
    dest = dest.resolve()
    summary = install_bundle("antigravity", skills, dest, dry_run=True)
    summary.update(bundle="full" if skills else "ledger", dry_run=dry_run)
    if dry_run:
        summary["replaces_existing"] = _existing_antigravity_install(dest)
        return summary

    dest.parent.mkdir(parents=True, exist_ok=True)
    parent = dest.parent.parent if dest.parent.name == "plugins" else dest.parent
    backups = parent / ".orchledger-backups"
    with _orch_lock(backups):
        summary["replaces_existing"] = _existing_antigravity_install(dest)
        backup = None
        with tempfile.TemporaryDirectory(prefix=".orchledger-install-", dir=backups) as temp:
            staged = Path(temp) / "bundle"
            install_bundle("antigravity", skills, staged)
            if summary["replaces_existing"]:
                backup = Path(tempfile.mkdtemp(prefix="previous-", dir=backups)) / dest.name
                dest.rename(backup)
            try:
                staged.rename(dest)
            except OSError:
                if backup is not None:
                    backup.rename(dest)
                raise
        summary["build"] = build_info(dest)
        summary["backup"] = str(backup) if backup is not None else None
    return summary


def _probe_hook(host: str, event: str, cwd: Path) -> Dict[str, Any]:
    raw_event = "PreInvocation" if (host == "antigravity" and event == "UserPromptSubmit") else event
    if host == "antigravity":
        payload: Dict[str, Any] = {"cwd": str(cwd), "hookEventName": raw_event}
        if raw_event in ("PreToolUse", "PostToolUse"):
            payload["toolCall"] = {"id": "doc-1", "name": "read_file", "args": {"Path": "plugin.json"}}
        elif raw_event == "PreInvocation":
            payload["lastUserInput"] = "doctor probe"
        elif raw_event == "Stop":
            payload["terminationReason"] = "NO_TOOL_CALL"
    else:
        payload = {"cwd": str(cwd), "hook_event_name": raw_event}
        if raw_event in ("PreToolUse", "PostToolUse"):
            payload["tool_name"] = "read_file"
            payload["tool_input"] = {"Path": "plugin.json"}
        elif raw_event == "UserPromptSubmit":
            payload["prompt"] = "doctor probe"

    proc = subprocess.run(
        [sys.executable, str(REPO_ROOT / "core" / "guard.py"), "--host", host, "--event", raw_event],
        cwd=str(REPO_ROOT),
        input=json.dumps(payload),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=10,
    )
    if proc.returncode != 0:
        return {"ok": False, "detail": "exit={0}: {1}".format(proc.returncode, proc.stderr.strip())}
    try:
        parsed = json.loads(proc.stdout)
    except Exception as exc:
        return {"ok": False, "detail": "invalid JSON: {0}".format(exc)}

    if not isinstance(parsed, dict):
        return {"ok": False, "detail": "non-object JSON output"}

    if host == "antigravity":
        expected = {
            "PreToolUse": {"decision": "allow"},
            "PostToolUse": {},
            "PreInvocation": {},
            "Stop": {"decision": "allow"},
        }
        if parsed != expected[raw_event]:
            return {"ok": False, "detail": "unexpected antigravity {0} output: {1}".format(raw_event, parsed)}
    elif host in ("claude-code", "codex"):
        if parsed != {}:
            return {"ok": False, "detail": "expected neutral {{}} defer output for {0}, got: {1}".format(host, parsed)}
    elif host == "hermes":
        if parsed.get("action") != "defer" or parsed.get("fail_closed") is not True:
            return {"ok": False, "detail": "unexpected hermes output: {0}".format(parsed)}

    return {"ok": True, "output": parsed}


def run_doctor() -> Dict[str, Any]:
    """Run environment, validator, SQLite WAL, and 4-host hook protocol health checks."""
    checks: List[Dict[str, Any]] = []

    py_ok = sys.version_info >= (3, 9)
    checks.append(
        {
            "name": "python_version",
            "ok": py_ok,
            "detail": sys.version.split()[0],
        }
    )

    git_proc = subprocess.run(
        ["git", "--version"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=5
    )
    checks.append(
        {
            "name": "git_cli",
            "ok": git_proc.returncode == 0,
            "detail": git_proc.stdout.strip() or git_proc.stderr.strip(),
        }
    )

    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        db_path = tmp_path / "wal_probe.sqlite"
        conn = sqlite3.connect(str(db_path))
        mode_row = conn.execute("PRAGMA journal_mode=WAL;").fetchone()
        conn.close()
        wal_ok = bool(mode_row and str(mode_row[0]).lower() == "wal")
        checks.append(
            {
                "name": "sqlite_wal",
                "ok": wal_ok,
                "detail": str(mode_row[0]) if mode_row else "unknown",
            }
        )

        val_proc = subprocess.run(
            [sys.executable, str(REPO_ROOT / "scripts" / "validate_all.py")],
            cwd=str(REPO_ROOT),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=20,
        )
        checks.append(
            {
                "name": "validate_all",
                "ok": val_proc.returncode == 0,
                "detail": "exit={0}".format(val_proc.returncode),
            }
        )

        probe_failures: List[str] = []
        probe_count = 0
        for host in HOOK_PROBE_HOSTS:
            for event in ("PreToolUse", "PostToolUse", "Stop", "UserPromptSubmit"):
                probe_count += 1
                res = _probe_hook(host, event, tmp_path)
                if not res["ok"]:
                    probe_failures.append("{0}/{1}: {2}".format(host, event, res["detail"]))
        checks.append(
            {
                "name": "four_host_hook_protocol_probes",
                "ok": len(probe_failures) == 0,
                "detail": "{0} probes passed".format(probe_count)
                if not probe_failures
                else "; ".join(probe_failures),
            }
        )

    all_ok = all(item["ok"] for item in checks)
    return {"ok": all_ok, "checks": checks, "build": build_info()}


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="OrchLedger cross-platform installer and doctor")
    sub = parser.add_subparsers(dest="command", required=True)

    p_inst = sub.add_parser("install", help="Install an OrchLedger bundle or selected skills")
    p_inst.add_argument("--host", default="antigravity", choices=list(SUPPORTED_INSTALL_HOSTS))
    p_inst.add_argument("--skills", help="Comma-separated skill names or 'all'")
    p_inst.add_argument("--bundle", choices=["ledger", "full"], help="Antigravity defaults to ledger")
    p_inst.add_argument("--all", action="store_true", help="Install all skills")
    p_inst.add_argument("--dest", default=None, help="Target installation directory")
    p_inst.add_argument("--dry-run", action="store_true", help="Preview installation without writing")

    p_doc = sub.add_parser("doctor", help="Verify environment, schemas, SQLite WAL, and 4-host hooks")
    p_doc.add_argument("--json", action="store_true", help="Output JSON report")

    args = parser.parse_args(argv)

    if args.command == "install":
        if args.bundle == "ledger" and (args.host != "antigravity" or args.all or args.skills):
            parser.error("--bundle ledger is Antigravity-only and takes no skill selection")
        ledger_only = args.host == "antigravity" and not (args.bundle == "full" or args.skills or args.all)
        selected = [] if ledger_only else _resolve_selected_skills("all" if args.all else args.skills or "all")
        dest_path = Path(args.dest) if args.dest else _default_dest(args.host)
        try:
            if args.host == "antigravity":
                summary = install_antigravity(selected, dest_path, args.dry_run)
            else:
                summary = install_bundle(args.host, selected, dest_path, dry_run=args.dry_run)
        except (OSError, ValueError) as exc:
            parser.error(str(exc))
        sys.stdout.write(json.dumps(summary, indent=2, ensure_ascii=False) + "\n")
        return 0

    if args.command == "doctor":
        report = run_doctor()
        if args.json:
            sys.stdout.write(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
        else:
            build = report["build"]
            print("{name} {version} {build_id} ({install_path})".format(**build))
            for item in report["checks"]:
                tag = "[PASS]" if item["ok"] else "[FAIL]"
                print("{0} {1}: {2}".format(tag, item["name"], item["detail"]))
        return 0 if report["ok"] else 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
