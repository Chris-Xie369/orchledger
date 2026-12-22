"""One bounded Codex app-server conversation over local stdio."""
from __future__ import annotations

import contextlib
import json
import shutil
import subprocess
import threading
import uuid
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Set, Union

from core import __version__, ledger, plan


class MissingThread(ledger.LedgerError):
    """The server explicitly confirmed that the requested history is absent."""


def staged_names(root: Path, names: List[str]) -> Set[str]:
    """Check the same exact staged files before submission, in hooks and after patches."""
    if not isinstance(names, list) or not names or any(not isinstance(n, str) for n in names):
        raise ledger.LedgerError("Missing staged file names.")
    try:
        if plan.normalize_paths(root, names) != names:
            raise ledger.LedgerError("Use unique canonical staged file names.")
        for name in names:
            path = root / name
            if (any(part.lower() in (".git", ".orch") or ":" in part for part in Path(name).parts)
                    or path.resolve(strict=True) != path or not path.is_file() or path.stat().st_nlink != 1):
                raise ledger.LedgerError("Invalid staged file or link.")
    except (OSError, ValueError, RuntimeError) as exc:
        raise ledger.LedgerError("Could not validate staged files.") from exc
    return set(names)


def patch_name(root: Path, path: str, allowed: Set[str]) -> str:
    """Compare the host's path with the staged set before following any aliases."""
    if isinstance(path, str):
        candidate = root / path
        if candidate.is_relative_to(root):
            name = candidate.relative_to(root).as_posix()
            if name in allowed:
                return name
    raise ledger.LedgerError("Unexpected Codex file change.")


class Codex:
    def __init__(self, process: subprocess.Popen):
        self.process = process
        self.sequence = 0
        self.targets: Set[str] = set()
        self.root: Optional[Path] = None

    def send(self, message: dict) -> None:
        stream = self.process.stdin
        assert stream is not None
        stream.write(json.dumps(message) + "\n")
        stream.flush()

    def receive(self) -> dict:
        stream = self.process.stdout
        assert stream is not None
        line = stream.readline()
        if not line:
            raise ledger.LedgerError("Codex app-server disconnected or timed out.")
        message = json.loads(line)
        if not isinstance(message, dict):
            raise ledger.LedgerError("Invalid Codex response.")
        if "method" in message and "id" in message:
            # Never grant approvals, provide credentials or run client-side tools.
            raise ledger.LedgerError("Codex requested an interactive action. No approval was granted.")
        return message

    def call(self, method: str, **params: Any) -> dict:
        self.sequence += 1
        self.send({"id": self.sequence, "method": method, "params": params})
        while True:
            message = self.receive()
            if message.get("id") != self.sequence:
                continue
            if "error" in message:
                error = message["error"]
                if method == "thread/resume" and error.get("code") == -32600:
                    thread = params["threadId"]
                    if error.get("message") == "no rollout found for thread id " + thread:
                        raise MissingThread("Codex history unavailable.")
                    if error.get("message") == (f"session {thread} is archived. "
                                                 f"Run `codex unarchive {thread}` to unarchive it first."):
                        # An intentional archive is not proof that history is missing.
                        raise ledger.LedgerError("Codex role session is archived. Check the original role "
                                                 "in usage --details before restoring it or requesting --fresh.")
                raise ledger.LedgerError("Codex rejected {} ({}).".format(method, error.get("code")))
            return message["result"]

    def open_thread(self, cwd: Path, model: str, effort: str, previous: Optional[dict],
                    write_file: Optional[Union[str, List[str]]] = None) -> dict:
        config: Dict[str, Any] = {"web_search": "disabled", "features.shell_tool": False}
        self.root = cwd
        names = [write_file] if isinstance(write_file, str) else write_file
        self.targets = staged_names(cwd, names) if names is not None else set()
        if write_file:
            config.update({
                # This CLI only advertises apply_patch with its shell tool family.
                "features.shell_tool": True,
                "features.multi_agent": False,
                "features.multi_agent_v2": False,
                "sandbox_workspace_write.exclude_slash_tmp": True,
                "sandbox_workspace_write.exclude_tmpdir_env_var": True,
                "sandbox_workspace_write.network_access": False,
                "sandbox_workspace_write.writable_roots": [],
            })
        if effort != "inherit":
            config["model_reasoning_effort"] = effort
        params: Dict[str, Any] = {"sandbox": "workspace-write" if write_file else "read-only",
                                  "approvalPolicy": "never", "config": config}
        if model != "inherit":
            params["model"] = model
        if previous:
            # Do not override cwd on resume. Check the host's original association.
            result = self.call("thread/resume", threadId=previous["thread_id"], excludeTurns=True, **params)
        else:
            result = self.call("thread/start", cwd=str(cwd), ephemeral=False, **params)
        thread = result["thread"]
        sandbox = result["sandbox"]
        if (sandbox.get("type") != ("workspaceWrite" if write_file else "readOnly")
                or sandbox.get("networkAccess") is not False
                or result.get("approvalPolicy") != "never" or thread.get("ephemeral") is not False):
            raise ledger.LedgerError("Codex did not confirm the requested sandbox and approval settings.")
        if write_file and (sandbox.get("writableRoots") != [] or sandbox.get("excludeSlashTmp") is not True
                           or sandbox.get("excludeTmpdirEnvVar") is not True):
            raise ledger.LedgerError("Codex did not isolate writable roots to the staged workspace.")
        if any(Path(item["cwd"]).resolve() != cwd for item in (thread, result)):
            raise ledger.LedgerError("Codex thread workspace mismatch.")
        identity = {"thread_id": thread["id"], "model": result["model"], "provider": result["modelProvider"],
                    "effort": result.get("reasoningEffort")}
        if (not identity["model"] or not identity["provider"]
                or str(uuid.UUID(thread["id"])) != thread["id"]
                or (model != "inherit" and identity["model"] != model)
                or (effort != "inherit" and identity["effort"] != effort)
                or (previous and any(previous[k] != v for k, v in identity.items()))):
            raise ledger.LedgerError("Codex thread, model, provider or effort mismatch.")
        if previous:
            # Reject intervening manual turns before sending data or using a
            # cumulative counter baseline. Do not fetch saved message bodies.
            page = self.call("thread/turns/list", threadId=thread["id"], limit=1,
                             sortDirection="desc", itemsView="notLoaded")
            turns = page["data"]
            if (not turns or turns[0]["id"] != previous["turn_id"]
                    or turns[0]["status"] != "completed"):
                raise ledger.LedgerError("Codex thread advanced outside this run. Inspect it before --fresh.")
        return identity

    def turn(self, identity: dict, prompt: str) -> dict:
        tid = identity["thread_id"]
        result = self.call("turn/start", threadId=tid, input=[{"type": "text", "text": prompt}],
                           effort=identity["effort"])
        turn_id = result["turn"]["id"]
        answer: List[str] = []
        usage: Dict[str, Any] = {}
        patch_paths: Set[str] = set()
        host_compacted = False
        patches = updates = 0
        while True:
            event = self.receive()
            params = event.get("params", {})
            if params.get("threadId") != tid:
                continue
            method = event.get("method")
            if method == "turn/completed" and params["turn"]["id"] == turn_id:
                if params["turn"]["status"] != "completed":
                    raise ledger.LedgerError("Codex turn did not complete. Check your login and model availability.")
                if not any(text.strip() for text in answer):
                    raise ledger.LedgerError("Codex returned no final text.")
                window = usage.get("modelContextWindow")
                return {"turn_id": turn_id, "answer": "\n".join(answer), "counters": usage,
                        "patch_events": patches, "patch_paths": sorted(patch_paths), "usage_updates": updates,
                        "context_window": window if type(window) is int and window > 0 else None,
                        "host_compacted": host_compacted}
            if params.get("turnId") != turn_id:
                continue
            if method == "thread/compacted":
                host_compacted = True
            elif method == "thread/tokenUsage/updated":
                usage = params["tokenUsage"]
                updates += 1
            elif method == "item/completed":
                item = params["item"]
                if item["type"] == "contextCompaction":
                    host_compacted = True
                if self.targets and item["type"] not in (
                    "userMessage", "hookPrompt", "agentMessage", "reasoning", "plan", "fileChange",
                    "contextCompaction", "functionCallOutput",
                ):
                    raise ledger.LedgerError("Only patch edits are accepted from a staged executor.")
                if item["type"] == "agentMessage" and item.get("phase") != "commentary":
                    answer.append(item["text"])
                elif item["type"] == "fileChange" and item["status"] == "completed":
                    changes = item.get("changes")
                    if not self.root or not self.targets or not isinstance(changes, list) or not changes:
                        raise ledger.LedgerError("Unexpected Codex file change.")
                    staged_names(self.root, sorted(self.targets))
                    for change in changes:
                        kind = change.get("kind") if isinstance(change, dict) else None
                        if (not isinstance(kind, dict) or kind.get("type") != "update"
                                or any(d.get(key) is not None for d in (change, kind)
                                       for key in ("move_path", "movePath"))):
                            raise ledger.LedgerError("Staged edits must update existing files in place.")
                        patch_paths.add(patch_name(self.root, change.get("path"), self.targets))
                    patches += 1


@contextlib.contextmanager
def connect(cwd: Path, timeout: int) -> Iterator[Codex]:
    binary = shutil.which("codex")
    if not binary:
        raise ledger.LedgerError("Codex CLI not found on PATH.")
    try:
        with subprocess.Popen(
            [binary, "app-server", "--stdio"], cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True, encoding="utf-8",
        ) as process:
            deadline = threading.Timer(timeout, process.kill)
            deadline.start()
            try:
                client = Codex(process)
                client.call("initialize", clientInfo={"name": "orchledger", "version": __version__})
                client.send({"method": "initialized"})
                yield client
            finally:
                deadline.cancel()
                if process.stdin:
                    process.stdin.close()
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise ledger.LedgerError("Could not complete the Codex app-server protocol.") from exc
