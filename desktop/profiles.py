"""Conservative configuration of the user's default local profile."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shlex
import subprocess

BIN = "orchctl.exe" if os.name == "nt" else "orchctl"


class Problem(Exception):
    """Bilingual messages are safe to show without printing host credentials."""

    def __init__(self, zh, en):
        super().__init__(en)
        self.zh = zh
        self.en = en


def conflict():
    return Problem("发现同名安装、文件改动或不兼容的设置。请保留原件，先检查客户端中的旧插件。",
                   "Conflicting installation, changed files or unsupported settings. Check existing plugins first.")


def command(binary):
    text = str(binary)
    if os.name == "nt":
        if any(c in text for c in '%!&|<>^"'):
            raise conflict()
        return subprocess.list2cmdline([text])
    return shlex.quote(text)


def profile(home, host):
    if host == "claude-chat":
        relative = "AppData/Roaming" if os.name == "nt" else "Library/Application Support"
        return home / relative / "Claude/claude_desktop_config.json"
    if host == "hermes":
        return home / ".hermes/config.yaml"
    if host.startswith("opencode"):
        directory = home / ".config/opencode"
        if any((directory / name).exists() for name in ("opencode.jsonc", "config.json")):
            raise conflict()
        return directory / "opencode.json"
    return None


def unique(pairs):
    out = {}
    for k, v in pairs:
        if k in out:
            raise conflict()
        out[k] = v
    return out


def hermes_profile(original, folder):
    import yaml
    from yaml.tokens import AliasToken, AnchorToken, TagToken

    class Strict(yaml.SafeLoader):
        def construct_mapping(self, node, deep=False):
            if len({key.value for key, _ in node.value}) != len(node.value):
                raise conflict()
            return super().construct_mapping(node, deep)

    if os.name == "nt":
        raise Problem("Hermes 的 Shell 钩子当前仅支持 macOS 和 Linux。",
                      "Hermes shell hooks currently support macOS and Linux.")
    text = original.decode("utf-8")
    if any(isinstance(t, (AliasToken, AnchorToken, TagToken)) for t in yaml.scan(text)):
        raise conflict()
    data = yaml.load(text, Loader=Strict)
    if data is None and not text.strip():
        data = {}
    if not isinstance(data, dict):
        raise conflict()
    # Append only missing mapping keys. Keep comments and all other lines intact.
    extra = {"hooks": {}, "mcp_servers": {"orchledger": {"command": str(folder / BIN), "args": ["mcp"]}},
             "skills": {"external_dirs": [str(folder / "skills")]}}
    for event in ("pre_tool_call", "post_tool_call"):
        row = {"command": f"{command(folder / BIN)} guard --host hermes --event {event}", "timeout": 15}
        if event == "pre_tool_call":
            row["fail_closed"] = True
        extra["hooks"][event] = [row]
    import copy
    expected = copy.deepcopy(data)
    node = yaml.compose(text, Loader=Strict)
    edits = []
    for key, additions in extra.items():
        if key not in data:
            expected[key] = additions
            edits.append((len(text), yaml.safe_dump({key: additions}, allow_unicode=True)))
            continue
        if not isinstance(data[key], dict) or set(data[key]) & set(additions):
            raise conflict()
        expected[key].update(additions)
        child = next(v for k, v in node.value if k.value == key)
        if child.flow_style:
            if data[key]:
                raise conflict()
            text_value = json.dumps(additions, ensure_ascii=False)
            edits.append((child.start_mark.index, text_value, child.end_mark.index))
        else:
            indent = " " * child.start_mark.column
            block = yaml.safe_dump(additions, allow_unicode=True)
            edits.append((child.end_mark.index, "".join(indent + line for line in block.splitlines(True))))
    for edit in sorted(edits, key=lambda e: e[0], reverse=True):
        pos, insert, *end = edit
        newline = "\n" if not end and pos and text[pos-1] != "\n" else ""
        text = text[:pos] + newline + insert + text[end[0] if end else pos:]
    if yaml.load(text, Loader=Strict) != expected:
        raise conflict()
    return text.encode("utf-8")


def chat_entry(folder):
    return {"command": str(folder / BIN), "args": ["mcp"]}


def without_chat(current, original, folder):
    """Claude rewrites preferences on exit. Only our exact registration is owned."""
    try:
        doc = json.loads(current, object_pairs_hook=unique)
        servers = doc["mcpServers"]
        if servers.pop("orchledger") != chat_entry(folder):
            raise conflict()
        before = json.loads(original or b"{}", object_pairs_hook=unique)
        if not servers and "mcpServers" not in before:
            del doc["mcpServers"]
        if json.dumps(doc, sort_keys=True) == json.dumps(before, sort_keys=True):
            return original
        return (json.dumps(doc, ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode()
    except Exception as error:
        raise conflict() from error


def configure(original, folder: Path, host):
    try:
        if host == "hermes":
            return hermes_profile(original, folder)
        doc = json.loads(original or b"{}", object_pairs_hook=unique)
        if host == "claude-chat":
            servers = doc.setdefault("mcpServers", {})
            if not isinstance(servers, dict) or any(k.casefold() in ("orchledger", "orch-suite") for k in servers):
                raise conflict()
            servers["orchledger"] = chat_entry(folder)
            return (json.dumps(doc, ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode()
        key = "plugin" if host == "opencode1" else "plugins"
        other = "plugins" if key == "plugin" else "plugin"
        if not isinstance(doc, dict) or other in doc:
            raise conflict()
        plugins = doc.setdefault(key, [])
        mcp = doc.setdefault("mcp", {})
        instructions = doc.setdefault("instructions", [])
        if (not isinstance(plugins, list) or not isinstance(mcp, dict) or not isinstance(instructions, list)
                or "orchledger" in mcp or "orchledger" in str(plugins + instructions).lower()):
            raise conflict()
        path = folder / "adapters"
        plugins.append((path / "orch-guard.js").as_uri() if key == "plugin" else str(path / "opencode-v2"))
        mcp["orchledger"] = {"type": "local", "command": [str(folder / BIN), "mcp"], "enabled": True}
        instructions.extend(str(folder / "skills" / name / "SKILL.md")
                            for name in ("boost", "orchestrator", "route", "swarm", "teamwork"))
        return (json.dumps(doc, ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode()
    except Problem:
        raise
    except Exception as error:
        raise conflict() from error
