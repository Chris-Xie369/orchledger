"""Bounded, user-approved facts for a role. Store references and digests, never raw notes."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

from core import ledger

_GROUPS = ("requirements", "decisions", "pending")
_CODE = re.compile(r"[a-zA-Z0-9_.-]{1,64}")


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
    if not isinstance(facts, dict) or set(facts).difference((*_GROUPS, "anchors")):
        raise ledger.LedgerError("Role memory accepts only requirements, decisions, pending and anchors.")
    for group in _GROUPS:
        values = facts.get(group, [])
        if not isinstance(values, list) or any(not isinstance(v, str) or not v.strip() for v in values):
            raise ledger.LedgerError("Each role memory list must contain nonempty text.")
    anchors = facts.get("anchors", {})
    if (not isinstance(anchors, dict) or len(anchors) > 8 or any(
            not isinstance(v, str) or not _CODE.fullmatch(v)
            for v in list(anchors.keys()) + list(anchors.values()))):
        raise ledger.LedgerError("Use up to eight short, single-word anchor names and codes.")
    if not any(facts.values()):
        raise ledger.LedgerError("Role memory cannot be empty.")
    return reference, facts


def _anchor(anchors: Dict[str, str], key: str, value: str) -> None:
    if not _CODE.fullmatch(key) or not _CODE.fullmatch(value):
        raise ledger.LedgerError("Expected a short nonsecret anchor in the form Anchor name=TICKET-123.")
    if key in anchors and anchors[key] != value:
        raise ledger.LedgerError("Conflicting role memory anchors. Review the registered plan and pinned file.")
    anchors[key] = value
    if len(anchors) > 8:
        raise ledger.LedgerError("Use up to eight distinct anchors across the plan and pinned file.")


def _encoded(facts: dict) -> bytes:
    raw = json.dumps(facts, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    if len(raw) > 8192:
        raise ledger.LedgerError("Combined role memory exceeds 8 KiB. No facts were truncated.")
    return raw


def merge(pinned: dict, extracted: dict) -> dict:
    """Combine independent sources. A plan can never clear a pinned fact."""
    facts: Dict[str, Any] = {}
    for group in _GROUPS:
        values = list(dict.fromkeys(pinned.get(group, []) + extracted.get(group, [])))
        if values:
            facts[group] = values
    for source in (pinned, extracted):
        for key, value in source.get("anchors", {}).items():
            _anchor(facts.setdefault("anchors", {}), key, value)
    _encoded(facts)
    return facts


def _notes(document: dict) -> Iterator[Tuple[str, bool]]:
    """Use the plan's descriptive fields, never command arguments or verification logs."""
    for step in document["steps"]:
        changes = step["changes"].strip() or step["title"]
        for source, verify in ((changes, False), (step["verification"], True)):
            for raw in source.splitlines():
                line = re.sub(r"^[-*+]\s+", "", raw.strip())
                if line:
                    yield line, verify


def _steps(document: dict) -> dict:
    """Classify plan notes. Exact matches close pending items, newer entries can reopen them."""
    requirements = [document["goal"], *document["negative_constraints"]]
    requirements.extend(f"Replan ({item['trigger']}): {item['condition']}" for item in document["replan_conditions"])
    decisions: Dict[Tuple[str, str], str] = {}
    pending: Dict[str, None] = {}
    anchors: Dict[str, str] = {}
    for line, verify in _notes(document):
        anchor = re.match(r"(?:anchor|锚点)[\s:：]+", line, re.I)
        decision = re.fullmatch(r"(?:decision|update|决定|决策|更新)\s*[:：]\s*(.+)", line, re.I)
        action = re.fullmatch(r"(?:(?:todo|pending|action|待办|待处理|待确认)\s*[:：]|\[ \])\s*(.+)", line, re.I)
        done = re.fullmatch(r"(?:(?:resolved|done|已解决|已完成)\s*[:：]|\[x\])\s*(.+)", line, re.I)
        if anchor and "=" in line:
            key, _, value = line[anchor.end():].partition("=")
            _anchor(anchors, key.strip(), value.strip())
        elif decision:
            text = decision[1]
            # Only explicit assignments replace a prior decision with the same key.
            named = re.match(r"([\w.-]+)\s*=\s*[^=\s]", text)
            decisions[("named", named[1]) if named else ("text", text)] = text
        elif done:
            pending.pop(done[1], None)
            decisions["resolved", done[1]] = line
        elif re.match(r"we (?:decided to|chose|will use)\s|(?:我们)?(?:决定|确定采用|已选择)", line, re.I):
            decisions["text", line] = line
        elif action or verify or re.match(r"(?:still need to|follow up on)\s|(?:还需|尚需|待核对)", line, re.I):
            item = action[1] if action else line
            decisions.pop(("resolved", item), None)
            pending[item] = None
        else:
            requirements.append(line)
    return {"requirements": list(dict.fromkeys(s for s in requirements if s.strip())),
            "decisions": list(decisions.values()), "pending": list(pending), "anchors": anchors}


def extract(run: ledger.RunLedger, state: dict) -> Tuple[dict, dict]:
    """Recompute from the registered plan alone. Never mine prompts, responses, commands or logs."""
    if not state.get("plan_path") or not state.get("planned_sha256"):
        raise ledger.LedgerError("Register the plan before enabling automatic role memory.")
    path = (run.workspace_root / state["plan_path"]).resolve()
    if not path.is_relative_to(run.workspace_root) or not path.is_file():
        raise ledger.LedgerError("Automatic role memory requires the registered workspace plan.")
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != state["planned_sha256"]:
        raise ledger.LedgerError("Register the changed plan before extracting role memory.")
    # Only the exact bytes already schema-validated at scope registration are eligible.
    document = json.loads(raw, object_pairs_hook=_unique)
    if document["run_id"] != run.run_id:
        raise ledger.LedgerError("Automatic role memory belongs to a different run.")
    facts = _steps(document)
    reference = {"plan_sha256": digest, "sha256": hashlib.sha256(_encoded(facts)).hexdigest(),
                 "counts": {key: len(values) for key, values in facts.items()}}
    return reference, facts


def checkpoint(run: ledger.RunLedger, state: dict, rows: List[dict], *, detailed: bool,
               facts: Optional[dict] = None) -> str:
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
            # Reference exact strings already present on this wire. Keep order
            # and duplicates. Never assume a new thread has any older text.
            requirements = (facts or {}).get("requirements", [])
            positions = {value: i for i, value in enumerate(requirements)}
            for field in ("goal", "constraints", "planned_steps"):
                values = [summary[field]] if field == "goal" else summary[field]
                if not values or not all(v in positions for v in values):
                    continue
                key = field + "_zero_based_into_pinned_requirements"
                indices = [positions[v] for v in values]
                original = json.dumps({field: summary[field]}, ensure_ascii=False).encode()
                if len(json.dumps({key: indices}).encode()) < len(original):
                    del summary[field]
                    summary[key] = indices
            # The modified-file list is already part of a detailed handoff.
            # Reuse it as a dictionary only when it preserves order and saves bytes.
            positions = {name: i for i, name in enumerate(summary["modified_files"])}
            indexes = [positions[name] for name in summary["recent_edits"]]
            key = "recent_edits_zero_based_into_modified_files"
            if len(json.dumps(indexes)) + len(key) < len(json.dumps(summary["recent_edits"], ensure_ascii=False)):
                del summary["recent_edits"]
                summary[key] = indexes
    body = json.dumps(summary, ensure_ascii=False, separators=(",", ":"))
    if len(body.encode("utf-8")) > 8192:
        raise ledger.LedgerError("Ledger summary exceeds 8 KiB. Continue without compaction.")
    return "\nCompacted ledger summary (prior history omitted):\n" + body


def opening(prefix: str, prior: dict) -> Tuple[dict, dict]:
    """Measure a lower bound on identical opening bytes, never a cache hit.

    Keep only cumulative block digests from the last accepted opening of this
    role. A new thread always receives the full selected view, even on a match.
    """
    raw = prefix.encode("utf-8")
    digest = hashlib.sha256()
    blocks = []
    for start in range(0, len(raw), 256):
        digest.update(raw[start:start + 256])
        blocks.append(digest.hexdigest())
    shared = None
    if isinstance(prior, dict) and isinstance(prior.get("blocks"), list):
        shared = 0
        for i, (before, after) in enumerate(zip(prior["blocks"], blocks)):
            if before != after:
                break
            shared = min(len(raw), (i + 1) * 256)
    stats = dict(prefix_bytes=len(raw), prefix_sha256=digest.hexdigest(), shared_prefix_bytes=shared)
    return stats, {"blocks": blocks}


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
