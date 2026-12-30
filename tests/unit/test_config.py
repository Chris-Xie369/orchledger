"""Unit and CLI integration tests for core/config.py and orchctl config/init."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List

import pytest

from conftest import stage_plan
from core import config, ledger

REPO_ROOT = Path(__file__).resolve().parent.parent.parent


def _run_orchctl(args: List[str], env_home: Path) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["ORCHLEDGER_CONFIG_HOME"] = str(env_home)
    return subprocess.run(
        [sys.executable, str(REPO_ROOT / "core" / "orchctl.py")] + args,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
        check=False,
    )


def test_parse_role_spec_and_validation() -> None:
    assert config.parse_role_spec("sonnet") == ("sonnet", None)
    assert config.parse_role_spec("sonnet:high") == ("sonnet", "high")
    assert config.parse_role_spec(":low") == (None, "low")
    assert config.parse_role_spec("glm-5.3-flash") == ("glm-5.3-flash", None)
    assert config.parse_role_spec("glm-5.3-flash[1M]:xhigh") == ("glm-5.3-flash[1M]", "xhigh")
    assert config.parse_role_spec("openrouter:deepseek-r1:high") == ("openrouter:deepseek-r1", "high")
    assert config.parse_role_spec("ollama:qwen2.5") == ("ollama:qwen2.5", None)

    with pytest.raises(config.ConfigError):
        config.parse_role_spec(":ultra")
    with pytest.raises(config.ConfigError):
        config.parse_role_spec("")
    with pytest.raises(config.ConfigError):
        config.validate_model_name("bad model;rm")


def test_three_tier_precedence_and_mode_override(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg_home = tmp_path / "global_cfg"
    monkeypatch.setenv("ORCHLEDGER_CONFIG_HOME", str(cfg_home))
    ws = tmp_path / "ws"
    ws.mkdir()

    # 1. Defaults
    d = config.resolve_config(str(ws))
    assert d["planner"] == {
        "model": "inherit",
        "effort": "high",
        "model_source": "default",
        "effort_source": "default",
    }
    assert d["executor"] == {
        "model": "inherit",
        "effort": "medium",
        "model_source": "default",
        "effort_source": "default",
    }

    # 2. Global roles + mode-specific override within global
    config.update_config("global", str(ws), {"planner": {"model": "opus", "effort": "xhigh"}})
    config.update_config(
        "global",
        str(ws),
        {"executor": {"model": "sonnet", "effort": "low"}},
        mode="orch-loop",
    )
    g = config.resolve_config(str(ws), mode="orch-loop")
    assert g["planner"]["model"] == "opus"
    assert g["planner"]["effort"] == "xhigh"
    assert g["planner"]["model_source"] == "global"
    assert g["executor"]["model"] == "sonnet"
    assert g["executor"]["effort"] == "low"
    assert g["executor"]["model_source"] == "global"

    # 3. Project overrides global
    config.update_config("project", str(ws), {"planner": {"model": "glm-5.3-flash", "effort": None}})
    p = config.resolve_config(str(ws), mode="orch-loop")
    assert p["planner"]["model"] == "glm-5.3-flash"
    assert p["planner"]["model_source"] == "project"
    assert p["planner"]["effort"] == "xhigh"
    assert p["planner"]["effort_source"] == "global"

    # 4. Single-run override wins over project & global
    o = config.resolve_config(
        str(ws),
        mode="orch-loop",
        overrides={"executor": {"model": "haiku", "effort": "max"}},
    )
    assert o["executor"] == {
        "model": "haiku",
        "effort": "max",
        "model_source": "override",
        "effort_source": "override",
    }


def test_orchctl_config_and_init_cli(tmp_path: Path) -> None:
    cfg_home = tmp_path / "global_cfg"
    ws = tmp_path / "project"
    ws.mkdir()

    # Show defaults
    res_show = _run_orchctl(["--workspace", str(ws), "config", "show"], cfg_home)
    assert res_show.returncode == 0, res_show.stdout + res_show.stderr
    show_data: Dict[str, Any] = json.loads(res_show.stdout)
    assert show_data["planner"]["model"] == "inherit"
    assert show_data["planner"]["effort"] == "high"
    assert show_data["executor"]["model"] == "inherit"
    assert show_data["executor"]["effort"] == "medium"

    # Persist global config
    res_set_g = _run_orchctl(
        [
            "--workspace",
            str(ws),
            "config",
            "set",
            "--scope",
            "global",
            "--planner",
            "opus:max",
            "--executor",
            "sonnet:low",
        ],
        cfg_home,
    )
    assert res_set_g.returncode == 0, res_set_g.stdout + res_set_g.stderr
    assert (cfg_home / "config.json").is_file()

    # Persist project override
    res_set_p = _run_orchctl(
        [
            "--workspace",
            str(ws),
            "config",
            "set",
            "--scope",
            "project",
            "--planner",
            "glm-5.3-flash:high",
        ],
        cfg_home,
    )
    assert res_set_p.returncode == 0, res_set_p.stdout + res_set_p.stderr
    assert (ws / ".orchledger.json").is_file()

    # Init with single-run executor override records model_config in state.json & status
    res_init = _run_orchctl(
        [
            "--workspace",
            str(ws),
            "init",
            "--mode",
            "orch-loop",
            "--run-id",
            "cfg-run-1",
            "--executor",
            "haiku:medium",
        ],
        cfg_home,
    )
    assert res_init.returncode == 0, res_init.stdout + res_init.stderr
    init_state = json.loads(res_init.stdout)
    assert init_state["model_config"]["planner"]["model"] == "glm-5.3-flash"
    assert init_state["model_config"]["planner"]["model_source"] == "project"
    assert init_state["model_config"]["executor"]["model"] == "haiku"
    assert init_state["model_config"]["executor"]["model_source"] == "override"

    res_status = _run_orchctl(["--workspace", str(ws), "status", "--run-id", "cfg-run-1"], cfg_home)
    assert res_status.returncode == 0
    assert json.loads(res_status.stdout)["model_config"] == init_state["model_config"]

    # Reset all configs returns to defaults
    res_reset = _run_orchctl(["--workspace", str(ws), "config", "reset", "--scope", "all"], cfg_home)
    assert res_reset.returncode == 0
    reset_data = json.loads(res_reset.stdout)
    assert reset_data["resolved"]["planner"]["model"] == "inherit"
    assert reset_data["resolved"]["planner"]["effort"] == "high"
    assert not (cfg_home / "config.json").exists()
    assert not (ws / ".orchledger.json").exists()

    # Init without flags after closing previous run stays backward-compatible
    argv = [sys.executable, "-c", "print('verified')"]
    stage_plan(ledger.load_active_run(str(ws)), argv)
    _run_orchctl(["--workspace", str(ws), "phase", "--to", "EXECUTING", "--run-id", "cfg-run-1"], cfg_home)
    _run_orchctl(["--workspace", str(ws), "phase", "--to", "REVIEWING", "--run-id", "cfg-run-1"], cfg_home)
    _run_orchctl(["--workspace", str(ws), "verify", "--", *argv], cfg_home)
    _run_orchctl(["--workspace", str(ws), "close", "--run-id", "cfg-run-1"], cfg_home)
    res_init_default = _run_orchctl(
        ["--workspace", str(ws), "init", "--mode", "orch-loop", "--run-id", "cfg-run-2"],
        cfg_home,
    )
    assert res_init_default.returncode == 0
    default_state = json.loads(res_init_default.stdout)
    assert default_state["model_config"]["planner"]["model"] == "inherit"
    assert default_state["model_config"]["executor"]["effort"] == "medium"


def test_config_wizard_and_cli_ui(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg_home = tmp_path / "global_cfg"
    monkeypatch.setenv("ORCHLEDGER_CONFIG_HOME", str(cfg_home))
    ws = tmp_path / "ws"
    ws.mkdir()

    # 1. Exit without changes
    answers_exit = iter(["4"])
    res_exit = config.run_config_wizard(
        str(ws),
        input_fn=lambda _p: next(answers_exit),
        output_fn=lambda _m: None,
    )
    assert res_exit["action"] == "noop"

    # 2. Save custom global planner & executor via wizard (no hardcoded opus/sonnet/haiku fallback)
    rendered_generic: List[str] = []
    answers_save = iter(["1", "custom-planner", "5", "custom-executor", "2"])
    res_save = config.run_config_wizard(
        str(ws),
        host="generic",
        input_fn=lambda _p: next(answers_save),
        output_fn=rendered_generic.append,
    )
    assert res_save["action"] == "updated"
    resolved = res_save["result"]["resolved"]
    assert resolved["planner"]["model"] == "custom-planner"
    assert resolved["planner"]["effort"] == "xhigh"
    assert resolved["executor"]["model"] == "custom-executor"
    assert resolved["executor"]["effort"] == "low"
    generic_blob = "\n".join(rendered_generic)
    assert "opus" not in generic_blob
    assert "sonnet" not in generic_blob
    assert "haiku" not in generic_blob

    # 3. Reset all via CLI subprocess `orchctl.py config ui`
    env = dict(os.environ)
    env["ORCHLEDGER_CONFIG_HOME"] = str(cfg_home)
    proc = subprocess.run(
        [sys.executable, str(REPO_ROOT / "core" / "orchctl.py"), "--workspace", str(ws), "config", "ui"],
        input="3\n3\n",
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert not (cfg_home / "config.json").exists()


def test_discover_host_models_and_symmetric_wizard(tmp_path: Path) -> None:
    assert config.detect_active_host({"CODEX_THREAD_ID": "abc"}) == "codex"
    assert config.detect_active_host({"CLAUDECODE": "1"}) == "claude-code"
    assert config.detect_active_host({"ANTIGRAVITY_LS_ADDRESS": "127.0.0.1:1"}) == "antigravity"
    assert config.detect_active_host({}) == "generic"

    fake_home = tmp_path / "fake_home"
    (fake_home / ".claude").mkdir(parents=True)
    (fake_home / ".claude" / "settings.json").write_text(
        json.dumps(
            {
                "maxEffortLevel": "high",
                "env": {
                    "ANTHROPIC_DEFAULT_OPUS_MODEL": "glm-5.3[1M]",
                    "ANTHROPIC_DEFAULT_FABLE_MODEL": "glm-5.4[1m]",
                    "ANTHROPIC_DEFAULT_FABLE_MODEL_NAME": "glm-5.4",
                    "ANTHROPIC_DEFAULT_SONNET_MODEL": "glm-5.3-flash[1M]",
                    "ANTHROPIC_DEFAULT_SONNET_MODEL_NAME": "glm-5.3-flash",
                    "ANTHROPIC_DEFAULT_HAIKU_MODEL": "glm-5.3-flash[1M]",
                    "ANTHROPIC_DEFAULT_HAIKU_MODEL_NAME": "glm-5.3-flash",
                    "ANTHROPIC_MODEL": "glm-5.3-flash[1M]",
                },
            }
        ),
        encoding="utf-8",
    )
    (fake_home / ".codex").mkdir(parents=True)
    (fake_home / ".codex" / "config.toml").write_text(
        'model = "gpt-5.4"\n[profiles.fast]\nmodel = "gpt-5.4-mini"\n',
        encoding="utf-8",
    )

    ws = tmp_path / "ws"
    ws.mkdir()

    # 0. Static CLI config files on disk MUST NOT pollute model discovery across clients/desktop
    assert config.discover_host_models(home=fake_home, host="generic", env={}) == []

    claude_live_env = {
        "CLAUDE_CODE_MAX_EFFORT_LEVEL": "high",
        "ANTHROPIC_DEFAULT_OPUS_MODEL": "glm-5.3[1M]",
        "ANTHROPIC_DEFAULT_FABLE_MODEL": "glm-5.4[1m]",
        "ANTHROPIC_DEFAULT_FABLE_MODEL_NAME": "glm-5.4",
        "ANTHROPIC_DEFAULT_SONNET_MODEL": "glm-5.3-flash[1M]",
        "ANTHROPIC_DEFAULT_SONNET_MODEL_NAME": "glm-5.3-flash",
        "ANTHROPIC_MODEL": "glm-5.3-flash[1M]",
    }
    codex_live_env = {"CODEX_MODEL": "gpt-5.4"}
    combined_live_env = dict(claude_live_env)
    combined_live_env.update(codex_live_env)

    # 1. Host isolation: Codex reads ONLY live Codex env without Claude models or 'max' effort
    codex_models = config.discover_host_models(home=fake_home, host="codex", env=combined_live_env)
    assert [m["id"] for m in codex_models] == ["gpt-5.4"]
    assert all(m["host"] == "codex" for m in codex_models)
    assert "max" not in codex_models[0]["supported_efforts"]
    assert "xhigh" in codex_models[0]["supported_efforts"]

    # 2. Host isolation: Claude Code reads ONLY live Claude env and respects CLAUDE_CODE_MAX_EFFORT_LEVEL=high
    cc_models = config.discover_host_models(home=fake_home, host="claude-code", env=combined_live_env)
    assert [m["id"] for m in cc_models] == ["glm-5.3[1M]", "glm-5.4[1m]", "glm-5.3-flash[1M]"]
    assert cc_models[0]["supported_efforts"] == ["low", "medium", "high", "inherit"]

    # 3. Antigravity exposes runtime tiers with supports_effort=False and supported_efforts=['inherit']
    agy_models = config.discover_host_models(home=fake_home, host="antigravity", env={})
    assert [m["id"] for m in agy_models] == ["pro", "flash", "flash_lite"]
    assert all(not m["supports_effort"] and m["supported_efforts"] == ["inherit"] for m in agy_models)

    # 4. Generic supports live ORCHLEDGER_MODELS and combined live env cleanly
    explicit_models = config.discover_host_models(
        host="generic",
        env={"ORCHLEDGER_MODELS": "deepseek-v4.1-flash,deepseek-v4-pro"},
    )
    assert [m["id"] for m in explicit_models] == ["deepseek-v4.1-flash", "deepseek-v4-pro"]

    discovered = config.discover_host_models(home=fake_home, host="generic", env=combined_live_env)
    assert [m["id"] for m in discovered] == [
        "glm-5.3[1M]",
        "glm-5.4[1m]",
        "glm-5.3-flash[1M]",
        "gpt-5.4",
    ]
    assert discovered[1]["label"] == "glm-5.4"
    assert "slots" not in discovered[1]
    assert "slots" not in discovered[2]

    # Planner menu (cur=inherit -> no duplicate inherit): 1=keep current (inherit), 2=glm-5.3[1M], 3=glm-5.4[1m], 4=glm-5.3-flash[1M], 5=gpt-5.4
    # Planner chooses glm-5.4[1m] (3), effort high (1=keep,2=low,3=medium,4=high,5=inherit -> 4)
    # Executor chooses gpt-5.4 (5), effort xhigh (1=keep,2=low,3=medium,4=high,5=xhigh,6=inherit -> 5)
    rendered: List[str] = []
    answers = iter(["1", "3", "4", "5", "5"])
    res = config.run_config_wizard(
        str(ws),
        home=fake_home,
        host="generic",
        env=combined_live_env,
        input_fn=lambda _p: next(answers),
        output_fn=rendered.append,
    )
    assert res["action"] == "updated"
    resolved = res["result"]["resolved"]
    assert resolved["planner"]["model"] == "glm-5.4[1m]"
    assert resolved["planner"]["effort"] == "high"
    assert resolved["executor"]["model"] == "gpt-5.4"
    assert resolved["executor"]["effort"] == "xhigh"
    menu_blob = "\n".join(rendered)
    assert "glm-5.4 [glm-5.4[1m]]" in menu_blob
    assert "glm-5.3[1M]" in menu_blob
    for vendor_slot in ("opus", "fable", "sonnet", "haiku"):
        assert vendor_slot not in menu_blob





def test_legacy_project_config_remains_active_until_shared_config_exists(tmp_path: Path) -> None:
    legacy = tmp_path / ".orch" / "config.json"
    legacy.parent.mkdir()
    legacy.write_text('{"roles":{"planner":{"model":"legacy-model"}}}', encoding="utf-8")
    assert config.resolve_config(str(tmp_path), home=tmp_path)["planner"]["model"] == "legacy-model"
    (tmp_path / ".orch-suite.json").write_text('{"roles":{"planner":{"model":"shared-model"}}}', encoding="utf-8")
    assert config.resolve_config(str(tmp_path), home=tmp_path)["planner"]["model"] == "shared-model"


@pytest.mark.parametrize("scope,old,new", [
    ("global", ".orch-suite/config.json", ".orchledger/config.json"),
    ("project", ".orch-suite.json", ".orchledger.json"),
    ("project", ".orch/config.json", ".orchledger.json"),
])
def test_config_upgrade_and_reset_leave_legacy_intact(tmp_path: Path, scope, old, new) -> None:
    source = tmp_path / old
    source.parent.mkdir(exist_ok=True)
    original = '{"roles":{"planner":{"model":"old"}},"modes":{"orch-loop":{"executor":{"model":"special"}}}}'
    source.write_text(original, encoding="utf-8")
    workspace = str(tmp_path)
    before = config.resolve_config(workspace, home=tmp_path)
    assert before["planner"]["model"] == "old"
    assert before["sources"][scope + "_path"] == str(source.resolve())
    assert not (tmp_path / new).exists()

    changed = config.update_config(scope, workspace, {"planner": {"effort": "medium"}}, home=tmp_path)
    assert changed["path"] == str((tmp_path / new).resolve())
    assert changed["resolved"]["planner"]["model"] == "old"
    assert changed["resolved"]["executor"]["model"] == "special"
    assert changed["resolved"]["planner"]["effort"] == "medium"
    partial = config.reset_config(scope, workspace, mode="orch-loop", home=tmp_path)["resolved"]
    assert partial["planner"]["model"] == "old" and partial["executor"]["model"] == "inherit"
    reset = config.reset_config(scope, workspace, home=tmp_path)["resolved"]
    assert reset["planner"]["model"] == reset["executor"]["model"] == "inherit"
    assert source.read_text(encoding="utf-8") == original


def test_environment_aliases_prefer_new_names(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("ORCHLEDGER_CONFIG_HOME", raising=False)
    monkeypatch.setenv("ORCH_SUITE_CONFIG_HOME", str(tmp_path / "old"))
    assert config.global_config_path() == tmp_path.resolve() / "old/config.json"
    monkeypatch.setenv("ORCHLEDGER_CONFIG_HOME", str(tmp_path / "new"))
    assert config.global_config_path() == tmp_path.resolve() / "new/config.json"
    env = {"ORCH_SUITE_MODELS": "old"}
    assert config.discover_host_models(env=env)[0]["id"] == "old"
    env["ORCHLEDGER_MODELS"] = "new"
    assert config.discover_host_models(env=env)[0]["id"] == "new"


@pytest.mark.parametrize("answers", [[], ["2", "new-planner"], ["2", "new-planner", "1", "new-executor"]])
def test_cancel_role_choice_before_saving_does_not_write_config(tmp_path, answers):
    choices = iter(answers)

    def prompt(_question):
        reply = next(choices, None)
        if reply is None:
            raise EOFError
        return reply

    result = config.run_config_wizard(str(tmp_path), home=tmp_path, host="generic", env={},
                                      input_fn=prompt, output_fn=lambda _message: None)
    assert result["action"] == "noop"
    assert not (tmp_path / ".orchledger.json").exists()
    assert not (tmp_path / ".orchledger/config.json").exists()
