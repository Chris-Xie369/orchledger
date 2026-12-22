"""Bounded, user-approved facts for a role. Store references and digests, never raw notes."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from core import ledger


def _unique(entries: List[Tuple[str, Any]]) -> dict:
    value = dict(entries)
    if len(value) != len(entries):
        raise ledger.LedgerError("Duplicate key in role memory.")
    return value


def load(root: Path, filename: Optional[str], pinned: Optional[dict]) -> Tuple[dict, dict]:
    if filename is None and pinned is None:
        return {}, {}
    name = filename if filename is not None else (pinned or {})["path"]
    path = root / name
    if (not name or path.resolve() != path or not path.is_relative_to(root)
            or not path.is_file() or path.stat().st_nlink != 1
            or any(s.lower() in (".git", ".orch") for s in path.relative_to(root).parts)):
        raise ledger.LedgerError("Use an existing, unlinked workspace memory file outside .git and .orch.")
    with path.open("rb") as stream:
        raw = stream.read(8193)
    if len(raw) > 8192:
        raise ledger.LedgerError("Role memory exceeds 8 KiB. No facts were truncated.")
    reference = {"path": path.relative_to(root).as_posix(), "sha256": hashlib.sha256(raw).hexdigest()}
    if pinned is not None and pinned != reference:
        raise ledger.LedgerError("Pinned role memory changed. Inspect the file before --fresh --memory-file.")
    try:
        facts = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
    except ValueError as exc:
        raise ledger.LedgerError("Expected a UTF-8 JSON object for role memory.") from exc
    groups = ("requirements", "decisions", "pending")
    if not isinstance(facts, dict) or set(facts).difference((*groups, "anchors")):
        raise ledger.LedgerError("Role memory accepts only requirements, decisions, pending and anchors.")
    for group in groups:
        values = facts.get(group, [])
        if not isinstance(values, list) or any(not isinstance(v, str) or not v.strip() for v in values):
            raise ledger.LedgerError("Each role memory list must contain nonempty text.")
    anchors = facts.get("anchors", {})
    if (not isinstance(anchors, dict) or len(anchors) > 8 or any(
            not isinstance(v, str) or not re.fullmatch(r"[a-zA-Z0-9_.-]{1,64}", v)
            for v in list(anchors.keys()) + list(anchors.values()))):
        raise ledger.LedgerError("Use up to eight short, single-word anchor names and codes.")
    if not any(facts.values()):
        raise ledger.LedgerError("Role memory cannot be empty.")
    return reference, facts


def checkpoint(run: ledger.RunLedger, state: dict, rows: List[dict], *, detailed: bool) -> str:
    """Rebuild the current contract from the registered plan and accepted writes."""
    changed = [path for row in rows if row.get("changed")
               for path in (row.get("changed_files") or [row["write_file"]])]
    last = state.get("latest_verification") or {}
    summary: Dict[str, Any] = {
        "prior_turns": len(rows), "recent_edits": changed[-8:],
        "locked_tests": len(state["locked_tests"]), "constraints": state["negative_constraints"],
        "historical_evidence_id": last.get("evidence_id"), "historical_passed": last.get("passed"),
        "evidence_current": bool(last and state["phase"] in ("EXECUTING", "REVIEWING")
                                 and last.get("execution_id") == state["execution"]["id"]
                                 and last.get("fingerprint") == run._workspace_fingerprint(state)),
        "recent_phases": [r["phase"] for r in rows[-4:]],
    }
    if state.get("plan_path") and state.get("planned_sha256"):
        plan = run._read_plan(state)
        if plan["sha256"] != state["planned_sha256"]:
            raise ledger.LedgerError("Register the changed plan before compacting.")
        summary.update(plan_id=plan["plan_id"], allowed_files=plan["scope"]["allowed_files"],
                       forbidden_files=plan["scope"]["forbidden_files"])
        if detailed:
            raw = (run.workspace_root / state["plan_path"]).read_bytes()
            if hashlib.sha256(raw).hexdigest() != plan["sha256"]:
                raise ledger.LedgerError("Plan changed while building the checkpoint.")
            document = json.loads(raw)
            summary.update(goal=document["goal"], planned_steps=[s["title"] for s in document["steps"]],
                           modified_files=sorted(set(changed)), protected_files=state["locked_tests"])
    body = json.dumps(summary, ensure_ascii=False, separators=(",", ":"))
    if len(body.encode("utf-8")) > 8192:
        raise ledger.LedgerError("Ledger summary exceeds 8 KiB. Continue without compaction.")
    return "\nCompacted ledger summary (prior history omitted):\n" + body


def receipt(payload: str, facts: dict) -> Tuple[str, str]:
    """Ask for the digest and the actual anchor values independently of the answer."""
    code = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]
    anchors = facts.get("anchors", {})
    keys = sorted(anchors)
    expected = " ".join(["ORCH_ACK", code] + [anchors[name] for name in keys])
    instruction = "\nEnd your final answer with a separate plain-text line: ORCH_ACK " + code
    if keys:
        instruction += (" followed on that same line by the anchor VALUES only, in this key order: "
                        + ", ".join(keys) + ". Separate fields by single spaces.")
    return instruction + " Do not edit this receipt into any file.", expected
