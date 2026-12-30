"""Deterministic cross-host role model and thinking effort configuration."""

from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

CONFIG_SCHEMA_VERSION = "1.0.0"

VALID_ROLES: Tuple[str, ...] = ("planner", "executor")

VALID_EFFORTS: Tuple[str, ...] = (
    "low",
    "medium",
    "high",
    "xhigh",
    "max",
    "inherit",
)

DEFAULT_ROLE_CONFIG: Dict[str, Dict[str, str]] = {
    "planner": {"model": "inherit", "effort": "high"},
    "executor": {"model": "inherit", "effort": "medium"},
}

SUPPORTED_DISCOVERY_HOSTS: Tuple[str, ...] = (
    "auto",
    "claude-code",
    "codex",
    "opencode",
    "hermes",
    "antigravity",
    "generic",
)

_EFFORT_RANK_ORDER: Tuple[str, ...] = ("low", "medium", "high", "xhigh", "max")

_MODEL_NAME_RE = re.compile(r"^[A-Za-z0-9._:/@+\[\]-]{1,128}$")


class ConfigError(ValueError):
    """Raised when configuration input or config JSON is invalid."""


def _config_home() -> str:
    return (os.environ.get("ORCHLEDGER_CONFIG_HOME", "").strip()
            or os.environ.get("ORCH_SUITE_CONFIG_HOME", "").strip())


def _config_paths(scope: str, workspace: str, home: Optional[Path]) -> List[Path]:
    """The first location is writable. Remaining paths are read-only fallbacks."""
    if scope == "global":
        override = _config_home() if home is None else ""
        if override:
            return [Path(override).expanduser().resolve() / "config.json"]
        root = (home or Path.home()).expanduser().resolve()
        return [root / name / "config.json" for name in (".orchledger", ".orch-suite")]
    root = Path(workspace).resolve()
    return [root / ".orchledger.json", root / ".orch-suite.json", root / ".orch" / "config.json"]


def _current(paths: List[Path]) -> Path:
    return next((p for p in paths if p.is_file()), paths[0])


def global_config_path(home: Optional[Path] = None) -> Path:
    return _current(_config_paths("global", "", home))


def project_config_path(workspace: str) -> Path:
    return _current(_config_paths("project", workspace, None))


def validate_model_name(model: str) -> str:
    """Validate and normalize an open model identifier."""
    cleaned = str(model).strip()
    if not cleaned or not _MODEL_NAME_RE.match(cleaned):
        raise ConfigError(
            "Invalid model name '{0}'. Must be 1-128 chars matching [A-Za-z0-9._:/@+[]-] without whitespace.".format(
                model
            )
        )
    return cleaned


def validate_effort(effort: str) -> str:
    """Validate and normalize a thinking effort level."""
    cleaned = str(effort).strip().lower()
    if cleaned not in VALID_EFFORTS:
        raise ConfigError(
            "Invalid effort '{0}'. Expected one of: {1}".format(
                effort, ", ".join(VALID_EFFORTS)
            )
        )
    return cleaned


def parse_role_spec(spec: str) -> Tuple[Optional[str], Optional[str]]:
    """Parse '<model>', '<model>:<effort>', or ':<effort>' safely."""
    cleaned = str(spec).strip()
    if not cleaned:
        raise ConfigError("Role specification cannot be empty.")

    if cleaned.startswith(":"):
        effort_part = cleaned[1:].strip()
        if not effort_part:
            raise ConfigError("Missing effort after ':' in '{0}'.".format(spec))
        return None, validate_effort(effort_part)

    if ":" in cleaned:
        prefix, suffix = cleaned.rsplit(":", 1)
        if suffix.strip().lower() in VALID_EFFORTS:
            if not prefix.strip():
                raise ConfigError("Missing model name before ':{0}'.".format(suffix))
            return validate_model_name(prefix), validate_effort(suffix)

    return validate_model_name(cleaned), None


def _atomic_write_json(path: Path, data: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=".tmp_cfg_", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, str(path))
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def _read_config_file(path: Path) -> Dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ConfigError("Malformed JSON in config file '{0}': {1}".format(path, exc))
    if not isinstance(raw, dict):
        raise ConfigError("Config file '{0}' must contain a JSON object.".format(path))
    return raw


def _apply_role_layer(
    resolved: Dict[str, Dict[str, str]],
    layer: Any,
    source_label: str,
) -> None:
    if layer is None:
        return
    if not isinstance(layer, dict):
        raise ConfigError("Role mapping in {0} config must be an object.".format(source_label))
    for role in VALID_ROLES:
        entry = layer.get(role)
        if entry is None:
            continue
        if not isinstance(entry, dict):
            raise ConfigError(
                "Entry for role '{0}' in {1} config must be an object.".format(role, source_label)
            )
        if entry.get("model") is not None:
            resolved[role]["model"] = validate_model_name(str(entry["model"]))
            resolved[role]["model_source"] = source_label
        if entry.get("effort") is not None:
            resolved[role]["effort"] = validate_effort(str(entry["effort"]))
            resolved[role]["effort_source"] = source_label


def resolve_config(
    workspace: str,
    mode: str = "orch-loop",
    overrides: Optional[Dict[str, Dict[str, Optional[str]]]] = None,
    home: Optional[Path] = None,
    host: str = "auto",
    env: Optional[Mapping[str, str]] = None,
) -> Dict[str, Any]:
    """Resolve effective planner/executor model & effort with strict 3-tier precedence."""
    g_path = global_config_path(home=home)
    p_path = project_config_path(workspace)

    resolved: Dict[str, Dict[str, str]] = {
        role: {
            "model": DEFAULT_ROLE_CONFIG[role]["model"],
            "effort": DEFAULT_ROLE_CONFIG[role]["effort"],
            "model_source": "default",
            "effort_source": "default",
        }
        for role in VALID_ROLES
    }

    g_data = _read_config_file(g_path)
    _apply_role_layer(resolved, g_data.get("roles"), "global")
    g_modes = g_data.get("modes")
    if isinstance(g_modes, dict) and mode in g_modes:
        _apply_role_layer(resolved, g_modes.get(mode), "global")

    p_data = _read_config_file(p_path)
    _apply_role_layer(resolved, p_data.get("roles"), "project")
    p_modes = p_data.get("modes")
    if isinstance(p_modes, dict) and mode in p_modes:
        _apply_role_layer(resolved, p_modes.get(mode), "project")

    if overrides:
        _apply_role_layer(resolved, overrides, "override")

    active_host = detect_active_host(env) if host == "auto" else host
    if active_host not in SUPPORTED_DISCOVERY_HOSTS or active_host == "auto":
        raise ConfigError(
            "Invalid host '{0}'. Expected one of: {1}".format(
                host, ", ".join(SUPPORTED_DISCOVERY_HOSTS)
            )
        )

    return {
        "schema_version": CONFIG_SCHEMA_VERSION,
        "mode": mode,
        "host": active_host,
        "planner": resolved["planner"],
        "executor": resolved["executor"],
        "discovered_models": discover_host_models(home=home, host=active_host, env=env),
        "sources": {
            "global_path": str(g_path),
            "global_exists": g_path.is_file(),
            "project_path": str(p_path),
            "project_exists": p_path.is_file(),
        },
    }


def detect_active_host(env: Optional[Mapping[str, str]] = None) -> str:
    """Detect the currently running agent host from environment markers."""
    environ = env if env is not None else os.environ
    keys = set(environ.keys())
    if "CLAUDE_PLUGIN_ROOT" in keys or "CLAUDECODE" in keys or any(
        k.startswith("CLAUDE_CODE_") for k in keys
    ):
        return "claude-code"
    if (
        "CODEX_HOME" in keys
        or "CODEX_SANDBOX" in keys
        or "CODEX_THREAD_ID" in keys
        or any(k.startswith("CODEX_") for k in keys)
    ):
        return "codex"
    if (
        "ANTIGRAVITY_LS_ADDRESS" in keys
        or "ANTIGRAVITY_CSRF_TOKEN" in keys
        or any(k.startswith("ANTIGRAVITY_") for k in keys)
    ):
        return "antigravity"
    if any(k.startswith("OPENCODE_") for k in keys):
        return "opencode"
    if any(k.startswith("HERMES_") for k in keys):
        return "hermes"
    return "generic"


def get_effort_options_for_model(
    model_id: str,
    discovered_models: List[Dict[str, Any]],
    host: str = "generic",
) -> List[str]:
    """Return supported effort levels for a given model and host."""
    target = str(model_id or "").strip()
    for item in discovered_models:
        if target and (target == item.get("id") or target == item.get("label")):
            efforts = item.get("supported_efforts")
            if isinstance(efforts, list) and efforts:
                return [str(e) for e in efforts]
    if host == "antigravity":
        return ["inherit"]
    if host == "codex":
        return ["low", "medium", "high", "xhigh", "inherit"]
    return list(VALID_EFFORTS)


def discover_host_models(
    home: Optional[Path] = None,
    host: str = "auto",
    env: Optional[Mapping[str, str]] = None,
) -> List[Dict[str, Any]]:
    """Discover real configured models strictly from live process env (never cross-read static CLI files)."""
    environ = env if env is not None else os.environ
    active_host = detect_active_host(environ) if host == "auto" else host
    if active_host not in SUPPORTED_DISCOVERY_HOSTS or active_host == "auto":
        raise ConfigError(
            "Invalid host '{0}'. Expected one of: {1}".format(
                host, ", ".join(SUPPORTED_DISCOVERY_HOSTS)
            )
        )

    if env is None and _config_home():
        return []

    by_id: Dict[str, Dict[str, Any]] = {}
    ordered_ids: List[str] = []

    def _add_model(
        model_id: str,
        label: str,
        model_host: str,
        supports_effort: bool = True,
        supported_efforts: Optional[List[str]] = None,
    ) -> None:
        mid = model_id.strip()
        if not mid:
            return
        efforts = list(supported_efforts or VALID_EFFORTS)
        if mid not in by_id:
            by_id[mid] = {
                "id": mid,
                "label": label.strip() or mid,
                "host": model_host,
                "supports_effort": bool(supports_effort),
                "supported_efforts": efforts,
            }
            ordered_ids.append(mid)
        else:
            if by_id[mid]["label"] == mid and label.strip() and label.strip() != mid:
                by_id[mid]["label"] = label.strip()

    explicit_list = (environ.get("ORCHLEDGER_MODELS", "").strip()
                     or environ.get("ORCH_SUITE_MODELS", "").strip())
    if explicit_list:
        host_efforts = (
            ["inherit"]
            if active_host == "antigravity"
            else (["low", "medium", "high", "xhigh", "inherit"] if active_host == "codex" else list(VALID_EFFORTS))
        )
        for raw_mid in explicit_list.split(","):
            mid = raw_mid.strip()
            if mid:
                _add_model(
                    mid,
                    mid,
                    active_host,
                    supports_effort=(active_host != "antigravity"),
                    supported_efforts=host_efforts,
                )

    if active_host in ("claude-code", "generic"):
        max_effort = environ.get("CLAUDE_CODE_MAX_EFFORT_LEVEL", "").strip().lower()
        claude_efforts: List[str] = list(_EFFORT_RANK_ORDER)
        if max_effort in _EFFORT_RANK_ORDER:
            claude_efforts = claude_efforts[: _EFFORT_RANK_ORDER.index(max_effort) + 1]
        claude_efforts.append("inherit")

        model_env_keys = (
            ("ANTHROPIC_DEFAULT_OPUS_MODEL", "ANTHROPIC_DEFAULT_OPUS_MODEL_NAME"),
            ("ANTHROPIC_DEFAULT_FABLE_MODEL", "ANTHROPIC_DEFAULT_FABLE_MODEL_NAME"),
            ("ANTHROPIC_DEFAULT_SONNET_MODEL", "ANTHROPIC_DEFAULT_SONNET_MODEL_NAME"),
            ("ANTHROPIC_DEFAULT_HAIKU_MODEL", "ANTHROPIC_DEFAULT_HAIKU_MODEL_NAME"),
            ("ANTHROPIC_MODEL", ""),
            ("CLAUDE_CODE_SUBAGENT_MODEL", ""),
        )
        for model_key, name_key in model_env_keys:
            mid = environ.get(model_key, "").strip()
            if not mid:
                continue
            lbl = environ.get(name_key, "").strip() if name_key else ""
            _add_model(
                mid,
                lbl or mid,
                "claude-code",
                supports_effort=True,
                supported_efforts=claude_efforts,
            )

    if active_host in ("codex", "generic"):
        codex_efforts = ["low", "medium", "high", "xhigh", "inherit"]
        for env_key in ("CODEX_MODEL", "OPENAI_MODEL"):
            mid = environ.get(env_key, "").strip()
            if mid:
                _add_model(
                    mid,
                    mid,
                    "codex",
                    supports_effort=True,
                    supported_efforts=codex_efforts,
                )

    if active_host in ("opencode", "generic"):
        for env_key in ("OPENCODE_MODEL", "OPENCODE_SMALL_MODEL"):
            mid = environ.get(env_key, "").strip()
            if mid:
                _add_model(
                    mid,
                    mid,
                    "opencode",
                    supports_effort=True,
                    supported_efforts=list(VALID_EFFORTS),
                )

    if active_host in ("hermes", "generic"):
        mid = environ.get("HERMES_MODEL", "").strip()
        if mid:
            _add_model(
                mid,
                mid,
                "hermes",
                supports_effort=True,
                supported_efforts=list(VALID_EFFORTS),
            )

    if active_host == "antigravity":
        for tier in ("pro", "flash", "flash_lite"):
            _add_model(
                tier,
                tier,
                "antigravity",
                supports_effort=False,
                supported_efforts=["inherit"],
            )

    return [by_id[mid] for mid in ordered_ids]


def update_config(
    scope: str,
    workspace: str,
    updates: Dict[str, Dict[str, Optional[str]]],
    mode: Optional[str] = None,
    home: Optional[Path] = None,
) -> Dict[str, Any]:
    """Persist validated role/mode updates atomically to global or project config."""
    if scope not in ("global", "project"):
        raise ConfigError("Update scope must be 'global' or 'project', got '{0}'.".format(scope))

    paths = _config_paths(scope, workspace, home)
    path = paths[0]
    data = _read_config_file(_current(paths))
    if not data:
        data = {"schema_version": CONFIG_SCHEMA_VERSION}
    else:
        data["schema_version"] = CONFIG_SCHEMA_VERSION

    if mode:
        modes = data.setdefault("modes", {})
        if not isinstance(modes, dict):
            raise ConfigError("Invalid 'modes' field in {0}.".format(path))
        target = modes.setdefault(mode, {})
    else:
        target = data.setdefault("roles", {})

    if not isinstance(target, dict):
        raise ConfigError("Invalid role section in {0}.".format(path))

    changed = False
    for role in VALID_ROLES:
        patch = updates.get(role)
        if not patch:
            continue
        role_obj = target.setdefault(role, {})
        if not isinstance(role_obj, dict):
            raise ConfigError("Invalid role object for '{0}' in {1}.".format(role, path))
        if patch.get("model") is not None:
            role_obj["model"] = validate_model_name(str(patch["model"]))
            changed = True
        if patch.get("effort") is not None:
            role_obj["effort"] = validate_effort(str(patch["effort"]))
            changed = True

    if not changed:
        raise ConfigError("No planner or executor updates specified.")

    _atomic_write_json(path, data)
    effective_mode = mode or "orch-loop"
    return {
        "scope": scope,
        "path": str(path),
        "saved": data,
        "resolved": resolve_config(workspace, mode=effective_mode, home=home),
    }


def reset_config(
    scope: str,
    workspace: str,
    mode: Optional[str] = None,
    home: Optional[Path] = None,
) -> Dict[str, Any]:
    """Reset global, project, or all config files (or a single mode override)."""
    if scope not in ("global", "project", "all"):
        raise ConfigError("Reset scope must be 'global', 'project', or 'all', got '{0}'.".format(scope))

    removed: List[str] = []
    for layer in ("global", "project") if scope == "all" else (scope,):
        paths = _config_paths(layer, workspace, home)
        path, source = paths[0], _current(paths)
        if not source.is_file():
            continue
        data = {}
        if mode:
            data = _read_config_file(source)
            modes = data.get("modes")
            if not isinstance(modes, dict) or mode not in modes:
                continue
            del modes[mode]
            if not modes:
                data.pop("modes")
        # Keep an explicit empty layer so a reset cannot resurrect older settings.
        if any(p.is_file() for p in paths[1:]) or set(data) - {"schema_version"}:
            data["schema_version"] = CONFIG_SCHEMA_VERSION
            _atomic_write_json(path, data)
        else:
            path.unlink()
        removed.append(str(path) + ("#" + mode if mode else ""))

    effective_mode = mode or "orch-loop"
    return {
        "scope": scope,
        "removed": removed,
        "resolved": resolve_config(workspace, mode=effective_mode, home=home),
    }


def run_config_wizard(*args: Any, **kwargs: Any) -> Dict[str, Any]:
    from core.config_ui import run_config_wizard as run
    return run(*args, **kwargs)
