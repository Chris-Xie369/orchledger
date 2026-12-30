"""Point-and-click setup. Uses the same operations for normal and isolated runs."""
from __future__ import annotations

import json
import locale
import os
from pathlib import Path
from queue import Empty, Queue
import subprocess
import sys
import tempfile
import threading
import tkinter as tk
from tkinter import ttk, messagebox

from core import __version__
from desktop.manager import HOSTS, Manager, Problem, CLIENTS

ARCHIVE = Path(getattr(sys, "_MEIPASS", Path(__file__).parent)) / "payload.zip"
INK, MUTED, BLUE, BG = "#122339", "#485f74", "#1657c4", "#f0f4f9"
LABELS = ("ChatGPT · Codex", "Claude Code", "Antigravity", "OpenCode 2", "OpenCode 1", "Hermes Agent", "Claude Chat")


class Setup:
    def __init__(self, root, trial=False):
        self.root = root
        self.zh = (locale.getlocale()[0] or os.getenv("LANG", "")).startswith("zh")
        self.busy = False
        self.queue = Queue()
        self.trial = tk.BooleanVar(value=trial)
        self.scratch = None
        self.host = "codex"
        self.font = "Helvetica Neue" if sys.platform == "darwin" else "Segoe UI" if os.name == "nt" else "DejaVu Sans"
        root.title("OrchLedger")
        root.resizable(False, False)
        root.configure(bg=BG)
        root.protocol("WM_DELETE_WINDOW", self.close)
        style = ttk.Style(root)
        style.theme_use("clam")
        for name, fg, bg in [("TButton", INK, "white"), ("Go.TButton", "white", BLUE)]:
            style.configure(name, font=(self.font, 12, "bold"), foreground=fg, background=bg,
                            borderwidth=0, padding=(16, 10), focuscolor=bg)
            style.map(name, background=[("active", "#13479e" if fg == "white" else "#dae7f6")],
                      foreground=[("disabled", "#8797ae")])
        style.configure("TCheckbutton", background=BG, foreground=MUTED, font=(self.font, 11))
        style.map("TCheckbutton", background=[("active", BG)])
        self.draw()

    def t(self, zh, en):
        return zh if self.zh else en

    def close(self):
        if not self.busy:
            if self.scratch:
                self.scratch.cleanup()
            self.root.destroy()

    def switch(self):
        self.zh = not self.zh
        self.draw()

    def draw(self):
        for w in self.root.winfo_children():
            w.destroy()
        t = self.t
        self.controls = []
        top = tk.Frame(self.root, bg=INK, padx=24, pady=16)
        top.pack(fill="x")
        logo = tk.Canvas(top, width=46, height=42, bg=INK, highlightthickness=0)
        logo.pack(side="left", padx=(0, 12))
        logo.create_line(8, 9, 37, 9, 23, 34, 8, 9, fill="#dbeafe", width=2)
        for x, y, c in [(8, 9, "#38bdf8"), (37, 9, "#34d399"), (23, 34, "#fbbf24")]:
            logo.create_oval(x-6, y-6, x+6, y+6, fill=c, outline=INK, width=2)
        tk.Label(top, text="OrchLedger", fg="white", bg=INK, font=(self.font, 21, "bold")).pack(side="left")
        tk.Label(top, text="v" + __version__, fg="#a1b7cb", bg=INK, font=(self.font, 12)).pack(side="left", padx=8)
        lang = ttk.Button(top, text=t("English", "简体中文"), command=self.switch)
        lang.pack(side="right")
        self.controls.append(lang)
        body = tk.Frame(self.root, bg=BG, padx=24, pady=18)
        body.pack(fill="both")

        def label(parent, text, size, color, weight="normal", **kw):
            return tk.Label(parent, text=text, bg=parent["bg"], fg=color, anchor="w", justify="left",
                            font=(self.font, size, weight), **kw)
        label(body, t("选择客户端", "Choose a client"), 17, INK, "bold").pack(anchor="w")
        label(body, t("本地安装 · 已包含运行环境 · 不会自动授予权限",
                      "Local setup  ·  Runtime included  ·  You approve permissions"),
              11, MUTED).pack(anchor="w", pady=(2, 14))
        grid = tk.Frame(body, bg=BG)
        grid.pack(fill="x")
        self.cards = {}
        available = [host for host in HOSTS if host != "hermes" or os.name != "nt"]
        if "claude-chat" in available:
            available.insert(2, available.pop())
        for n, host in enumerate(available):
            btn = ttk.Button(grid, text=LABELS[HOSTS.index(host)], width=17, command=lambda h=host: self.choose(h))
            btn.grid(column=n % 3, row=n // 3, sticky="ew", padx=(0 if n % 3 == 0 else 8, 0), pady=(0, 8))
            grid.columnconfigure(n % 3, weight=1, uniform="hosts")
            self.cards[host] = btn
            self.controls.append(btn)
        panel = tk.Frame(body, bg="white", padx=16, pady=12)
        panel.pack(fill="x", pady=(6, 12))
        self.title = label(panel, "", 13, INK, "bold")
        self.title.pack(anchor="w")
        self.note = label(panel, "", 11, MUTED, height=4, wraplength=540)
        self.note.pack(fill="x")
        row = tk.Frame(body, bg=BG)
        row.pack(fill="x")
        self.isolate = ttk.Checkbutton(row, variable=self.trial, command=lambda: self.choose(self.host),
                                      text=t("隔离试装（退出即清理）", "Try in isolation (clears on exit)"))
        self.isolate.pack(side="left")
        self.controls.append(self.isolate)
        self.actions = {"install": t("安装 / 更新", "Install / update"),
                        "remove": t("卸载", "Remove"), "check": t("检查", "Check")}
        for key in ("install", "check", "remove"):
            btn = ttk.Button(row, text=self.actions[key], command=lambda k=key: self.start(k),
                             style="Go.TButton" if key == "install" else "TButton")
            btn.pack(side="right", padx=(6, 0))
            self.controls.append(btn)
        self.bar = ttk.Progressbar(body, mode="indeterminate")
        self.bar.pack(fill="x", pady=(15, 2))
        self.status = label(body, "", 11, MUTED, height=3, wraplength=570)
        self.status.pack(fill="x")
        self.choose(self.host)

    def choose(self, host):
        self.host = host
        t = self.t
        for key, card in self.cards.items():
            card.configure(style="Go.TButton" if key == host else "TButton")
        self.title.configure(text=LABELS[HOSTS.index(host)] + ("   ·   " + t("隔离试装", "Isolated trial")
                                                             if self.trial.get() else ""))
        if host in CLIENTS:
            detail = t("安装本机编程插件，提供 5 个技能、8 个工具和 4 个操作检查。新开本地项目并审核钩子。",
                       "Install five skills, eight tools and four hooks. Start a local project and review hooks.")
            if host == "claude":
                detail += t(" 普通聊天请选择 Claude Chat。", " For regular chat choose Claude Chat.")
        elif host == "claude-chat":
            detail = t("请先完全退出 Claude。备份设置并为普通聊天添加 8 个本地工具。已有扩展时请勿重复安装。",
                       "Quit Claude first. Back up settings and add eight local tools for chat. Skip if the extension is installed.")
        elif host == "antigravity":
            detail = t("添加到用户插件目录。重启后在「已安装」查看技能和操作检查。",
                       "Add skills and hooks to the user plugin folder. Restart and review Installed.")
        else:
            detail = t("自动备份并更新默认配置，添加工具、技能和操作检查。请先关闭客户端，确认版本正确。",
                       "Close the client first. Back up and update the default profile with tools, instructions and hooks.")
        self.note.configure(text=detail)
        self.status.configure(text=t("试装使用临时资料，退出后不影响日常配置。" if self.trial.get() else "仅当前用户。项目记录会保留。",
                                     "Uses temporary profiles only." if self.trial.get() else "Current user only. Project records are preserved."), fg=MUTED)

    def start(self, action):
        if self.busy:
            return
        if self.trial.get() and not self.scratch:
            self.scratch = tempfile.TemporaryDirectory(prefix="orchledger-trial-")
        trial = self.trial.get()
        home = Path(self.scratch.name) if trial else Path.home()
        try:
            manager = Manager(home, self.host, ARCHIVE, sandbox=trial)
        except Problem as e:
            self.status.configure(text=e.zh if self.zh else e.en, fg="#a72a22")
            return
        if action != "check":
            dest = str(manager.dest)
            if manager.config:
                dest += "\n" + str(manager.config)
            extra = self.t("将通过客户端管理当前用户的本地插件市场。", "Manage the local marketplace via the client.") if self.host in CLIENTS else ""
            text = self.t("请先暂停正在进行的任务。仅处理以下安装位置，保留项目账本。",
                          "Pause active tasks first. Project records will be preserved.")
            if not messagebox.askokcancel(self.actions[action] + " · " + LABELS[HOSTS.index(self.host)],
                                         f"{text}\n{extra}\n{dest}", parent=self.root, default="cancel"):
                return
        self.busy = True
        for c in self.controls:
            c.state(["disabled"])
        self.status.configure(text=self.t("正在处理，请保持窗口打开…", "Working. Please leave this window open…"), fg=MUTED)
        self.bar.start()
        def worker():
            try:
                self.queue.put((True, manager.apply(action)))
            except Problem as e:
                self.queue.put((False, e.zh if self.zh else e.en))
            except Exception as e:
                self.queue.put((False, self.t("未完成。请检查写入权限、文件完整性和客户端版本。",
                                             "Not completed. Check permissions, file integrity and client version.")
                                + " (" + type(e).__name__ + ")"))
        threading.Thread(target=worker).start()
        self.root.after(100, self.finish, action, trial)

    def finish(self, action, trial):
        try:
            ok, text = self.queue.get_nowait()
        except Empty:
            self.root.after(100, self.finish, action, trial)
            return
        self.busy = False
        for c in self.controls:
            c.state(["!disabled"])
        self.bar.stop()
        if ok:
            suffix = self.t("请重启客户端，检查权限并让助手调用 orch_version。",
                            "Restart the client, review permissions and ask it to call orch_version.")
            if trial:
                suffix = self.t("仅限临时资料，日常客户端未改变。", "Temporary profile only. Your regular profile is unchanged.")
            if action == "remove":
                suffix = self.t("已卸载，项目记录已保留。", "Removed. Project records kept.")
            elif self.host == "antigravity" and not trial:
                suffix = self.t("重启后在「已安装」查看插件。", "Restart and review Installed.")
            text = self.actions[action] + " ✓   " + text + "   " + suffix
        self.status.configure(text=text, fg="#086449" if ok else "#af2820")


if __name__ == "__main__":
    win = tk.Tk()
    smoke = sys.argv[1:] == ["--check-window"]
    setup = Setup(win, smoke or "--trial" in sys.argv)
    if smoke:
        # Exercise both layouts and the bundled worker in a disposable profile.
        win.update_idletasks()
        setup.switch()
        setup.cards["opencode2"].invoke()
        win.update_idletasks()
        if not setup.trial.get() or setup.host != "opencode2" or not win.winfo_width() > 1:
            sys.exit(1)
        with tempfile.TemporaryDirectory(prefix="orchledger-trial-") as profile:
            test = Manager(profile, setup.host, ARCHIVE, sandbox=True)
            for operation in ("install", "check", "remove"):
                if test.apply(operation) != __version__:
                    sys.exit(1)
        setup.close()
    else:
        win.mainloop()
