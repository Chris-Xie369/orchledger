"""Interactive model configuration in a terminal."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from core.config import (
    ConfigError, VALID_ROLES,
    get_effort_options_for_model, reset_config, resolve_config, update_config, validate_model_name,
)


def _print_resolved_table(resolved: Dict[str, Any], output_fn: Any) -> None:
    output_fn("")
    output_fn("Current effective orchestrator config (mode={0}):".format(resolved["mode"]))
    for role in VALID_ROLES:
        entry = resolved[role]
        output_fn(
            "  - {0:<8} model={1} ({2})  effort={3} ({4})".format(
                role + ":",
                entry["model"],
                entry["model_source"],
                entry["effort"],
                entry["effort_source"],
            )
        )
    output_fn("")


def _prompt_menu_choice(
    title: str,
    options: List[Tuple[str, str]],
    default_key: str,
    input_fn: Any,
    output_fn: Any,
    allow_custom: bool = False,
    validator: Any = None,
) -> Optional[str]:
    output_fn(title)
    for idx, (label, _val) in enumerate(options, 1):
        suffix = " [default]" if str(idx) == default_key else ""
        output_fn("  {0}) {1}{2}".format(idx, label, suffix))
    hint = "Select [1-{0}] or enter custom value".format(len(options)) if allow_custom else "Select [1-{0}]".format(len(options))
    while True:
        try:
            raw = str(input_fn("{0} (default {1}): ".format(hint, default_key))).strip()
        except (EOFError, KeyboardInterrupt):
            return None
        choice = raw or default_key
        if choice.isdigit():
            idx_num = int(choice)
            if 1 <= idx_num <= len(options):
                return options[idx_num - 1][1]
        if allow_custom and raw:
            try:
                return validator(raw) if validator is not None else raw
            except ConfigError as exc:
                output_fn("Invalid input: {0}".format(exc))
                continue
        output_fn("Please enter a number between 1 and {0}.".format(len(options)))


def run_config_wizard(
    workspace: str,
    mode: Optional[str] = None,
    home: Optional[Path] = None,
    host: str = "auto",
    env: Optional[Dict[str, str]] = None,
    input_fn: Any = input,
    output_fn: Any = print,
) -> Dict[str, Any]:
    """Zero-LLM interactive terminal wizard for role model and effort settings."""
    effective_mode = mode or "orch-loop"
    current = resolve_config(workspace, mode=effective_mode, home=home, host=host, env=env)
    active_host = current["host"]
    _print_resolved_table(current, output_fn)

    action = _prompt_menu_choice(
        "Choose action / target scope:",
        [
            ("Global (~/.orchledger/config.json)", "global"),
            ("Project ({})".format(current["sources"]["project_path"]), "project"),
            ("Reset config to defaults", "reset"),
            ("Exit (no changes)", "exit"),
        ],
        default_key="1",
        input_fn=input_fn,
        output_fn=output_fn,
    )
    if action is None or action == "exit":
        return {"action": "noop", "resolved": current}

    if action == "reset":
        reset_scope = _prompt_menu_choice(
            "Reset which config scope?",
            [
                ("Global (~/.orchledger/config.json)", "global"),
                ("Project ({})".format(current["sources"]["project_path"]), "project"),
                ("All (global + project)", "all"),
            ],
            default_key="3",
            input_fn=input_fn,
            output_fn=output_fn,
        )
        if reset_scope is None:
            return {"action": "noop", "resolved": current}
        res = reset_config(reset_scope, workspace, mode=mode, home=home)
        _print_resolved_table(res["resolved"], output_fn)
        return {"action": "reset", "result": res}

    cur_p = current["planner"]
    cur_e = current["executor"]
    discovered = list(current.get("discovered_models") or [])

    def _build_model_menu_options(cur_model: str) -> List[Tuple[str, str]]:
        opts: List[Tuple[str, str]] = [("keep current ({0})".format(cur_model), "")]
        if cur_model != "inherit":
            opts.append(("inherit (follow active session)", "inherit"))
        for item in discovered:
            lbl = item.get("label") or item["id"]
            text = "{0} [{1}]".format(lbl, item["id"]) if lbl != item["id"] else item["id"]
            opts.append((text, item["id"]))
        return opts

    def _build_effort_menu_options(cur_effort: str, supported: List[str]) -> List[Tuple[str, str]]:
        opts: List[Tuple[str, str]] = [("keep current ({0})".format(cur_effort), "")]
        for eff in supported:
            opts.append((eff, eff))
        return opts

    p_model = _prompt_menu_choice(
        "Planner model (host={0}):".format(active_host),
        _build_model_menu_options(cur_p["model"]),
        default_key="1",
        input_fn=input_fn,
        output_fn=output_fn,
        allow_custom=True,
        validator=validate_model_name,
    )
    if p_model is None:
        return {"action": "noop", "resolved": current}

    p_efforts = get_effort_options_for_model(p_model or cur_p["model"], discovered, host=active_host)
    p_effort: Optional[str]
    if p_efforts == ["inherit"]:
        output_fn("Planner effort: host/model manages effort automatically (inherit).")
        p_effort = "inherit" if cur_p["effort"] != "inherit" else ""
    else:
        p_effort = _prompt_menu_choice(
            "Planner effort:",
            _build_effort_menu_options(cur_p["effort"], p_efforts),
            default_key="1",
            input_fn=input_fn,
            output_fn=output_fn,
        )
        if p_effort is None:
            return {"action": "noop", "resolved": current}

    e_model = _prompt_menu_choice(
        "Executor model (host={0}):".format(active_host),
        _build_model_menu_options(cur_e["model"]),
        default_key="1",
        input_fn=input_fn,
        output_fn=output_fn,
        allow_custom=True,
        validator=validate_model_name,
    )
    if e_model is None:
        return {"action": "noop", "resolved": current}

    e_efforts = get_effort_options_for_model(e_model or cur_e["model"], discovered, host=active_host)
    e_effort: Optional[str]
    if e_efforts == ["inherit"]:
        output_fn("Executor effort: host/model manages effort automatically (inherit).")
        e_effort = "inherit" if cur_e["effort"] != "inherit" else ""
    else:
        e_effort = _prompt_menu_choice(
            "Executor effort:",
            _build_effort_menu_options(cur_e["effort"], e_efforts),
            default_key="1",
            input_fn=input_fn,
            output_fn=output_fn,
        )
        if e_effort is None:
            return {"action": "noop", "resolved": current}

    updates: Dict[str, Dict[str, Optional[str]]] = {}
    if p_model or p_effort:
        updates["planner"] = {
            "model": p_model or None,
            "effort": p_effort or None,
        }
    if e_model or e_effort:
        updates["executor"] = {
            "model": e_model or None,
            "effort": e_effort or None,
        }

    if not updates:
        output_fn("No changes selected.")
        return {"action": "noop", "resolved": current}

    res = update_config(action, workspace, updates, mode=mode, home=home)
    _print_resolved_table(res["resolved"], output_fn)
    return {"action": "updated", "result": res}
