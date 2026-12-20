"""Compact controls for the local Verge environment.

The details and assistant pages share model settings, feedback and a request queue.
"""
from __future__ import annotations

from functools import lru_cache
import http.client
import os
from pathlib import Path
import queue
import sys
import threading
import tkinter as tk
from tkinter import ttk

from .hud_style import (
    ACCENT, ACCENT_DEEP, BAD, BG, BORDER, BORDER_HI, DIM, ICON, MUTED, PANEL, TEXT, UI, WARN,
    CommandButton, GradientRule, IconButton, Pill, SectionRule, ThinScrollbar, dialog,
)

NEW_AGGREGATE = "aggregate/new"
PLACEHOLDER = "Agent 的回答会显示在这里。"


def _disp_width(text: str) -> int:
    """列表对齐用：中文按 2 列计算。"""
    return sum(2 if ord(ch) > 0x2E7F else 1 for ch in text)


@lru_cache(maxsize=1)
def _backend():
    home = Path(os.environ["LOCALAPPDATA"]) / "ClashEnvironment"
    if not (home / "desktop_backend.py").is_file():
        raise ValueError("本机环境组件尚未安装。")
    if str(home) not in sys.path:
        sys.path.append(str(home))
    import desktop_backend
    import desktop_models
    return desktop_backend, desktop_models


def _request(action, body):
    backend, models = _backend()
    if action == "/history":
        return backend.local_history(body["hours"])
    if action == "/status":
        choices, default = models.model_options()
        return {"models": choices, "default": default}
    if action == "/chat":
        return backend.chat(body)
    if action == "/settings":
        if "remove" in body:
            models.change_model_visibility(**body)
            message = "已从浮窗移除模型。" if body["remove"] else "已恢复模型。"
            return {"message": message, "selected": None if body["remove"] else body["name"]}
        selected = models.save_model(**body)
        return {"message": "已保存模型设置。", "selected": selected}
    if action == "/whitelist":
        return backend.whitelist()
    if action == "/whitelist/save":
        return backend.save_whitelist(**body)
    return {
        "/egress": backend.egress, "/repair": backend.repair_relay, "/open": backend.open_verge,
        "/leaks": backend.browser_diagnostics,
    }[action]()


class EnvironmentPane:
    def __init__(self, parent, monitor, *, bg, fg, muted, font, refresh_external):
        self.monitor = monitor
        self.parent = parent
        self.detailed = None
        self.pending = set()
        self.queue = queue.SimpleQueue()
        self.models = {}
        self.options = {}
        self.default = None
        self.protection = {}
        self.chrome_egress = {}
        self.leak_results = {}
        self.refresh_external = refresh_external
        self.preferred = None
        self.settings_window = None
        self.whitelist_window = None
        self._message_level = None
        self._message_job = None
        self._default_message = "正在核对配置…"
        self._default_level = "ok"

        self.actions = tk.Frame(parent, bg=bg)
        self._build_commands(bg, font)
        self.status = tk.Frame(parent, bg=bg)
        self._build_status(bg, muted)
        self.chat = tk.Frame(parent, bg=bg)
        self._build_chat(bg, fg, font)
        self.page = "home"

        self.actions.after(100, self._drain)
        self.actions.after(5000, self._tick)

    # ------------------------------------------------------------ 构建
    def _build_commands(self, bg, font):
        grid = tk.Frame(self.actions, bg=bg)
        grid.pack(fill="x", pady=(8, 0))
        for column in range(6):
            grid.columnconfigure(column, weight=1, uniform="command")
        entries = (
            ("打开 Verge", "↗", self.open_verge, True),
            ("检测出口", "◎", lambda: self._run("/egress", {}), False),
            ("检测 DNS 与 WebRTC UDP", "⇄", self.check_leaks, False),
            ("直连白名单", "≡", self.open_whitelist, False),
            ("模型设置", "⚙", self.open_model_settings, False),
            ("刷新观测", "⟳", self.refresh_now, False),
        )
        self.buttons = []
        for index, (title, icon, command, primary) in enumerate(entries):
            button = CommandButton(
                grid, title, command, icon=icon, primary=primary, icon_only=False,
                tooltip=title, font=font, width=44, height=34, icon_size=14,
            )
            button.caption = ("打开 Verge", "查出口", "DNS / RTC", "白名单", "模型", "刷新")[index]
            button.grid(row=0, column=index, sticky="ew", padx=(0, 5) if index < 5 else (0, 0))
            self.buttons.append(button)

    def _build_status(self, bg, muted):
        bar = tk.Frame(self.status, bg=BORDER)
        bar.pack(fill="x")
        inner = tk.Frame(bar, bg=PANEL)
        inner.pack(fill="both", expand=True, padx=1, pady=1)
        row = tk.Frame(inner, bg=PANEL)
        row.pack(fill="x", padx=10, pady=5)
        tk.Label(row, text="状态", bg=PANEL, fg=ACCENT,
                 font=(UI, 9, "bold")).pack(side="left")
        tk.Frame(row, bg=BORDER, width=1, height=12).pack(
            side="left", fill="y", padx=8, pady=(2, 2))
        self._message_dot = tk.Canvas(row, width=7, height=7, bg=PANEL,
                                      borderwidth=0, highlightthickness=0)
        self._message_dot.pack(side="left", padx=(0, 7), pady=(4, 0))
        self._message_dot_id = self._message_dot.create_oval(
            1, 1, 6, 6, fill=ACCENT, outline="")
        self.message = tk.Label(row, text=self._default_message, bg=PANEL, fg=muted,
                                font=(UI, 9), anchor="w")
        self.message.pack(side="left")

    def _build_chat(self, bg, fg, font):
        SectionRule(self.chat, "环境助手", bg=bg).pack(fill="x", pady=(0, 5))
        ask = tk.Frame(self.chat, bg=bg)
        ask.pack(fill="x")
        self.model_wrap = tk.Frame(ask, bg=bg)
        self.model_wrap.pack(side="top", fill="x", pady=(0, 8))
        self.model = ttk.Combobox(self.model_wrap, state="readonly", width=30,
                                  font=font, style="Hud.TCombobox")
        self.model.pack(fill="x", expand=True)
        self.model.update_idletasks()
        glyph_h = max(20, self.model.winfo_reqheight() + 2)
        self.model_glyph = tk.Canvas(self.model_wrap, width=24, height=glyph_h, bg=PANEL,
                                     borderwidth=0, highlightthickness=0, cursor="hand2")
        self.model_glyph.place(relx=1.0, x=-2, rely=0.5, anchor="e")
        try:
            self.model_glyph.tkraise()
        except tk.TclError:
            pass
        self._model_glyph_id = self.model_glyph.create_text(
            12, glyph_h / 2, text="⌄", fill=ACCENT, font=(ICON, 12, "bold"))
        self.model_glyph.bind("<Button-1>", self._post_models)
        self.model_glyph.bind("<Enter>", lambda _event: self._glyph_hover(True))
        self.model_glyph.bind("<Leave>", lambda _event: self._glyph_hover(False))
        self.model.bind("<<ComboboxSelected>>", self._select_model)
        self.model.bind("<FocusIn>", lambda _event: self.model.after_idle(
            self._clear_model_selection))
        self.model.bind("<ButtonRelease-1>", lambda _event: self.model.after_idle(
            self._clear_model_selection))

        self.field = tk.Frame(ask, bg=BORDER)
        self.field.pack(fill="x", expand=True)
        inner = tk.Frame(self.field, bg=PANEL)
        inner.pack(fill="both", expand=True, padx=1, pady=1)
        self.prompt = tk.Entry(inner, font=font, bg=PANEL, fg=fg, relief="flat",
                               borderwidth=0, highlightthickness=0, insertbackground=ACCENT)
        self.prompt.pack(fill="x", padx=(10, 40), pady=6)
        self.prompt.bind("<Return>", lambda _event: self.send())
        self.hint = tk.Label(inner, text="输入问题…", bg=PANEL, fg=DIM, font=font,
                             cursor="xterm")
        self.hint.place(x=10, y=6)
        self.hint.bind("<Button-1>", lambda _event: self.prompt.focus_set())
        self.prompt.bind("<FocusIn>", self._field_focus)
        self.prompt.bind("<FocusOut>", self._field_blur)
        self.prompt.bind("<KeyRelease>", lambda _event: self._show_hint())
        self.field.bind("<Enter>", lambda _event: self._field_hover(True))
        self.field.bind("<Leave>", lambda _event: self._field_hover(False))

        self.ask = IconButton(inner, "↵", self.send, size=27, state="disabled",
                              tooltip="发送（Enter）")
        self.ask.place(relx=1.0, x=-4, rely=0.5, anchor="e")

        self.console = tk.Frame(self.chat, bg=BORDER_HI)
        self.console.pack(fill="x", pady=(8, 0))
        shell = tk.Frame(self.console, bg=PANEL)
        shell.pack(fill="both", expand=True, padx=1, pady=1)
        head = tk.Frame(shell, bg=PANEL)
        head.pack(fill="x", padx=11, pady=(7, 0))
        tk.Label(head, text="回答", bg=PANEL, fg=DIM,
                 font=(UI, 9, "bold")).pack(side="left")
        self.output_state = tk.Label(head, text="● 待机", bg=PANEL, fg=DIM, font=(UI, 8))
        self.output_state.pack(side="right")
        GradientRule(shell, color=ACCENT, height=1, fade=PANEL).pack(
            fill="x", padx=11, pady=(5, 0))
        body = tk.Frame(shell, bg=PANEL)
        body.pack(fill="both", expand=True, padx=11, pady=(7, 9))
        self.answer = tk.Text(body, height=8, width=1, wrap="word", font=font,
                              bg=PANEL, fg=fg, relief="flat", borderwidth=0, padx=0, pady=0,
                              selectbackground="#232A52", selectforeground=TEXT,
                              highlightthickness=0, state="disabled")
        self.scroll = ThinScrollbar(body, command=self.answer.yview)
        self.answer.configure(yscrollcommand=self.scroll.set)
        self.scroll.pack(side="right", fill="y", padx=(8, 0))
        self.answer.pack(side="left", fill="both", expand=True)
        self._show_answer("可直接提问，或查看下方的本机记录。\n\n例如，最近一天出口变过几次？\n切换节点时有没有出现异常？")
        links = tk.Frame(self.chat, bg=bg)
        links.pack(fill="x", pady=(9, 0))
        for title, fn in (("近 1 小时", lambda: self.history(1)), ("近 24 小时", lambda: self.history(24)),
                          ("模型设置", self.open_model_settings)):
            tk.Button(links, text=title, command=fn, bg=PANEL, fg=ACCENT, activebackground=BORDER,
                      activeforeground=TEXT, relief="flat", bd=0, padx=6, pady=5,
                      font=font, cursor="hand2").pack(side="left", expand=True, fill="x", padx=2)

    def _select_model(self, _event=None):
        self.preferred = self.models.get(self.model.get())
        self.refresh()
        self.ask.configure(state="normal" if self.preferred and "/chat" not in self.pending else "disabled")
        self._clear_model_selection()

    def _clear_model_selection(self):
        try:
            self.model.selection_clear()
            self.model.icursor("end")
        except tk.TclError:
            pass

    def _post_models(self, _event=None):
        try:
            self.model.tk.call("ttk::combobox::Post", str(self.model))
        except tk.TclError:
            self.model.focus_set()

    def _glyph_hover(self, hot):
        self.model_glyph.itemconfigure(self._model_glyph_id,
                                       fill=TEXT if hot else ACCENT)

    def _field_focus(self, _event=None):
        self.field.configure(bg=ACCENT_DEEP)
        self.hint.place_forget()

    def _field_blur(self, _event=None):
        self.field.configure(bg=BORDER)
        self._show_hint()

    def _field_hover(self, value):
        if self.prompt.focus_get() != self.prompt:
            self.field.configure(bg=BORDER_HI if value else BORDER)

    def _show_hint(self):
        if not self.prompt.get():
            self.hint.place(x=10, y=6)
        else:
            self.hint.place_forget()

    # ------------------------------------------------------------ 显示模式
    def hide_sections(self):
        for panel in (self.actions, self.status, self.chat):
            panel.pack_forget()

    def show_page(self, page):
        self.page = page
        if page == "details":
            self.actions.pack(fill="x")
            self.status.pack(fill="x", pady=(8, 0))
            self.refresh()
        elif page == "assistant":
            self.chat.pack(fill="x", pady=(10, 0))
            self.status.pack(fill="x", pady=(8, 0))
            self.refresh()

    def history(self, hours):
        if "/chat" not in self.pending:
            self._run("/history", {"hours": hours})

    # ------------------------------------------------------------ 状态 / 反馈
    def _paint_message(self, text, level="ok", temporary=False):
        colors = {"ok": ACCENT, "info": ACCENT, "warn": WARN, "bad": BAD, "dim": DIM}
        self.message.configure(text=text, fg=TEXT if temporary else MUTED)
        self._message_dot.itemconfigure(self._message_dot_id,
                                        fill=colors.get(level, ACCENT))

    def _set_default(self, text, level="ok"):
        self._default_message, self._default_level = text, level
        if self._message_level is None:
            self._paint_message(text, level, temporary=False)

    def _notify(self, text, level="info"):
        self._message_level = level
        self._paint_message(text, level, temporary=True)
        if self._message_job is not None:
            try:
                self.actions.after_cancel(self._message_job)
            except tk.TclError:
                pass
        self._message_job = self.actions.after(8000, self._clear_message)

    def _clear_message(self):
        self._message_job = None
        self._message_level = None
        self._paint_message(self._default_message, self._default_level, temporary=False)

    def _show_status(self, data):
        if data.get("error"):
            self.models = {}
            self.model.set("")
            self._set_default("模型列表读取失败，请检查模型配置", "bad")
            return
        if data.get("status"):
            self.protection = data["status"]
        self._set_default("选择模型后发送问题" if self.page == "assistant" else "浏览器检测仅代表本次请求", "info")
        self.options = data.get("models", {})
        self.default = data.get("default")
        visible = {name: model for name, model in self.options.items()
                   if model.get("ready") and not model.get("hidden")}
        self.models = self._model_labels(visible)
        self.model.configure(values=list(self.models))
        # Pin by model ID. A refresh must never redirect an in-progress question.
        choice = self.preferred or self.default
        selected = next((label for label, name in self.models.items() if name == choice), "")
        if selected:
            self.preferred = choice
        self.model.set(selected or ("模型不可用，请重新选择" if choice else "请选择模型"))
        if selected and self.page == "assistant":
            self._set_default("本地处理 · 可读取脱敏观测摘要" if visible[choice]["local"] else
                              "云端处理 · 发送问题和基础状态，不发送历史记录", "info")
        if not selected and choice and self.page == "assistant":
            self._set_default("所选模型不可用，请手动选择其他模型", "warn")
        if "/chat" not in self.pending and self.output_state.cget("text") != "本机记录":
            self._set_output("就绪" if selected else "待选择", ACCENT if selected else DIM)

    # ------------------------------------------------------------ 动作
    def refresh(self):
        self._run("/status")

    def refresh_now(self):
        if self.refresh_external():
            self._notify("已请求更新外部观测。", "info")
        else:
            self._notify("未连接后台监控，请检查采样进程。", "warn")

    def check_leaks(self):
        if "/leaks" not in self.pending:
            self._notify("正在用临时 Chrome 检测 DNS 和 WebRTC UDP…", "info")
            self._run("/leaks")

    def repair_relay(self):
        self._run("/repair")

    def open_verge(self):
        self._run("/open", {})

    def _tick(self):
        if self.page == "assistant":
            self.refresh()
        self.actions.after(5000, self._tick)

    def send(self):
        prompt = self.prompt.get().strip()
        model = self.models.get(self.model.get())
        if prompt and model and model == self.preferred and not self.pending.intersection({"/chat", "/history"}):
            self._show_answer("模型正在响应…")
            self._set_output("响应中", WARN)
            self.console.configure(bg=ACCENT_DEEP)
            self.ask.configure(state="disabled")
            self._run("/chat", {"model": model, "prompt": prompt})

    def _console_rest(self):
        try:
            self.console.configure(bg=BORDER_HI)
        except tk.TclError:
            pass

    def _console_flash(self, color):
        try:
            self.console.configure(bg=color)
        except tk.TclError:
            return
        self.actions.after(1100, self._console_rest)

    def _run(self, path, body=None):
        if path in self.pending:
            return
        self.pending.add(path)

        def worker():
            try:
                result = _request(path, body)
            except Exception as error:  # Always release the pending action, even for malformed replies.
                message = str(error) if isinstance(error, ValueError) else "本机环境组件暂时不可用。"
                result = {"error": message}
            self.queue.put((path, result))

        threading.Thread(target=worker, daemon=True).start()

    def _set_output(self, text, color):
        self.output_state.configure(text=text, fg=color)

    def _show_answer(self, value):
        self.answer.configure(state="normal")
        self.answer.delete("1.0", "end")
        self.answer.insert("1.0", value)
        self.answer.configure(fg=DIM if value in (PLACEHOLDER, "模型正在响应…") else TEXT)
        self.answer.yview_moveto(0)
        self.answer.configure(state="disabled")

    def _drain(self):
        while not self.queue.empty():
            path, data = self.queue.get_nowait()
            self.pending.discard(path)
            if path == "/status":
                self._show_status(data)
            elif path == "/history":
                self._show_answer(data.get("answer") or data.get("error", "暂无记录"))
                self._set_output("本机记录", ACCENT)
            elif path == "/chat":
                if data.get("answer"):
                    self._show_answer(data["answer"])
                    self._set_output("● 就绪", ACCENT)
                    self._console_rest()
                else:
                    self._show_answer(data.get("error", "模型没有返回回答。"))
                    self._set_output("● 失败", BAD)
                    self._console_flash(BAD)
            elif path == "/settings":
                if getattr(self, "settings_window", None) and self.settings_window.winfo_exists():
                    if data.get("error"):
                        self.settings_message.set(data["error"])
                        self._enable_model_settings()
                    else:
                        self.settings_window.destroy()
                if not data.get("error"):
                    self.preferred = data["selected"]
                    self._notify(data["message"], "ok")
                    self.refresh()
            elif path in {"/whitelist", "/whitelist/save"}:
                if self.whitelist_window is not None and self.whitelist_window.winfo_exists():
                    self._whitelist_result(path, data)
                if path == "/whitelist/save" and not data.get("error"):
                    self._notify(data["message"], "ok")
                    self.refresh()
            elif path == "/leaks":
                self.leak_results = data
                self._notify(data.get("error") or "Chrome 检测完成，见上方观测。",
                             "bad" if data.get("error") else "ok")
            else:
                if path == "/egress":
                    self.chrome_egress = data
                if data.get("error"):
                    self._notify(data["error"], "bad")
                elif data.get("ip"):
                    self._notify(f"Chrome 路径出口 {data['ip']} · {data.get('location', '?')}", "ok")
                else:
                    self._notify(data.get("message") or "操作完成。", "ok")
                if path == "/repair":
                    self.refresh()
            self.ask.configure(state="normal" if self.model.get() in self.models and "/chat" not in self.pending else "disabled")
        self.actions.after(100, self._drain)

    @staticmethod
    def _model_label(name, entry):
        if entry["local"]:
            label = f"{entry['model']} · 本地"
        elif entry.get("aggregate"):
            base = entry['base'].removeprefix('https://').rstrip('/').split('/', 1)[0]
            label = f"云端 · {entry['model']} · {base}"
        else:
            provider = {
                "ds-chat": "DeepSeek", "ds-r1": "DeepSeek 推理", "qwen-plus": "通义千问",
                "glm-4": "智谱", "kimi": "Kimi",
            }.get(name, name)
            label = f"{provider} · 云端"
        return label if len(label) <= 30 else label[:29] + "…"

    def _model_labels(self, options, settings=False):
        labels = {}
        for name, entry in options.items():
            base = self._model_label(name, entry)
            if settings:
                base += " · 已移除" if entry.get("hidden") else " · 待配置" if not entry["ready"] else ""
            label = base
            index = 2
            while label in labels:
                label = f"{base} ({index})"
                index += 1
            labels[label] = name
        return labels

    # ------------------------------------------------------------ 弹窗
    def interaction_open(self):
        return any(window is not None and window.winfo_exists()
                   for window in (self.settings_window, self.whitelist_window))

    def open_model_settings(self):
        if self.settings_window is not None and self.settings_window.winfo_exists():
            self.settings_window.lift()
            return
        if "/settings" in self.pending:
            return
        window, form = dialog(self.parent, "Agent 模型设置")
        self.settings_window = window
        options = dict(self.options)
        options[NEW_AGGREGATE] = {"local": False, "aggregate": True, "model": "", "base": ""}
        labels = {"新增自定义模型": NEW_AGGREGATE}
        labels.update(self._model_labels(self.options, settings=True))
        pick = ttk.Combobox(form, values=list(labels), state="readonly", width=38)
        base_url = ttk.Entry(form, width=40)
        model_id = ttk.Entry(form, width=40)
        api_key = ttk.Entry(form, width=40, show="●")
        default = tk.BooleanVar(window)
        clear_key = tk.BooleanVar(window)
        for label, widget in (("模型", pick), ("HTTPS API 地址", base_url),
                              ("模型 ID", model_id), ("API Key", api_key)):
            ttk.Label(form, text=label, style="Form.TLabel").pack(anchor="w", pady=(3, 3))
            widget.pack(fill="x", pady=(0, 6))
        clear = ttk.Checkbutton(form, text="移除浮窗保存的 API Key", variable=clear_key)
        clear.pack(anchor="w", pady=(6, 0))
        ttk.Checkbutton(form, text="设为浮窗默认模型", variable=default).pack(anchor="w")
        self.settings_message = tk.StringVar(window)
        ttk.Label(form, textvariable=self.settings_message, wraplength=330).pack(anchor="w", pady=7)

        def update(_event=None):
            name = labels[pick.get()]
            entry = options[name]
            local = entry["local"]
            hidden = entry.get("hidden", False)
            for field, value, editable in (
                (base_url, entry.get("base", ""), entry.get("aggregate")),
                (model_id, entry["model"], not local),
                (api_key, "", not local),
            ):
                field.configure(state="normal")
                field.delete(0, "end")
                field.insert(0, value)
                if not editable or hidden:
                    field.configure(state="readonly")
            clear.configure(state="disabled" if local or hidden or name == NEW_AGGREGATE else "normal")
            clear_key.set(False)
            default.set(name == self.default)
            self.settings_remove.configure(
                state="disabled" if name == NEW_AGGREGATE else "normal",
                text="恢复显示" if hidden else "移除模型",
            )
            self.settings_save.configure(state="disabled" if hidden else "normal")
            self.settings_message.set(
                "该模型已从浮窗移除，可以恢复显示。" if hidden else
                "本地模型由 Ollama 提供。" if local else
                "支持 OpenAI 兼容 API。同一地址共用加密 Key，留空沿用已有 Key。"
            )

        def submit(body):
            if "/settings" in self.pending:
                return
            pick.configure(state="disabled")
            self.settings_save.configure(state="disabled")
            self.settings_remove.configure(state="disabled")
            self._run("/settings", body)

        def save():
            submit({
                "name": labels[pick.get()], "model_id": model_id.get().strip(),
                "key": api_key.get().strip(), "make_default": default.get(),
                "clear_key": clear_key.get(), "base_url": base_url.get().strip(),
            })

        def change_visibility():
            name = labels[pick.get()]
            submit({"name": name, "remove": not options[name].get("hidden", False)})

        def enable():
            message = self.settings_message.get()
            pick.configure(state="readonly")
            update()
            self.settings_message.set(message)

        self._enable_model_settings = enable
        self.settings_save = Pill(form, "保存并选择", save, primary=True)
        self.settings_save.pack(side="right")
        Pill(form, "取消", window.destroy).pack(side="right", padx=6)
        self.settings_remove = Pill(form, "移除模型", change_visibility)
        self.settings_remove.pack(side="left")
        selected = self.models.get(self.model.get()) or self.default
        pick.set(next((label for label, name in labels.items() if name == selected),
                      next(iter(labels))))
        pick.bind("<<ComboboxSelected>>", update)
        update()

    def open_whitelist(self):
        if self.whitelist_window is not None and self.whitelist_window.winfo_exists():
            self.whitelist_window.lift()
            return
        window, form = dialog(self.parent, "本机直连白名单")
        self.whitelist_window = window
        ttk.Label(form, text="本机所有订阅共用，仅在规则模式放行。",
                  foreground=MUTED).pack(anchor="w", pady=(0, 12))
        kinds = {"完整域名": "DOMAIN", "域名后缀": "DOMAIN-SUFFIX", "单个 IP": "IP"}
        names = {value: key for key, value in kinds.items()}
        names.update({"IP-CIDR": "单个 IP", "IP-CIDR6": "单个 IP"})
        self._rows = []
        self._base_rows = []
        line = tk.Frame(form, bg=BG)
        line.pack(fill="x", pady=(0, 8))
        kind = ttk.Combobox(line, values=list(kinds), width=11, state="readonly")
        kind.current(0)
        kind.pack(side="left")
        target = ttk.Entry(line, width=29)
        target.pack(side="left", fill="x", expand=True, padx=7)
        header = tk.Frame(form, bg=BG)
        header.pack(fill="x", pady=(0, 5))
        tk.Label(header, text="类型", bg=BG, fg=DIM, font=(UI, 8, "bold")).pack(
            side="left", padx=(4, 0))
        tk.Label(header, text="地址", bg=BG, fg=DIM, font=(UI, 8, "bold")).pack(
            side="left", padx=(54, 0))
        body = tk.Frame(form, bg=BORDER_HI)
        body.pack(fill="both", expand=True)
        inner = tk.Frame(body, bg=PANEL)
        inner.pack(fill="both", expand=True, padx=1, pady=1)
        items = tk.Listbox(
            inner, height=9, width=1, bg=PANEL, fg=TEXT, selectbackground="#232A52",
            selectforeground=TEXT, activestyle="none", highlightthickness=0,
            borderwidth=0, relief="flat", exportselection=False,
            font=("Cascadia Mono", 9),
        )
        scroll = ThinScrollbar(inner, command=items.yview)
        items.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y", padx=(6, 3), pady=3)
        items.pack(side="left", fill="both", expand=True, padx=(3, 0), pady=3)
        footer = tk.Frame(form, bg=BG)
        footer.pack(fill="x", pady=(10, 0))
        status = tk.StringVar(window, "正在读取白名单…")
        ttk.Label(form, textvariable=status, wraplength=500, foreground=ACCENT).pack(
            anchor="w", pady=(8, 0))

        def redraw(select=None):
            items.delete(0, "end")
            for code, value in self._rows:
                display = value.split("/", 1)[0] if code.startswith("IP-") else value
                pad = max(1, 11 - _disp_width(names[code]))
                items.insert("end", f"{names[code]}{' ' * pad}{display}")
            if select is not None:
                items.selection_set(select)
                items.see(select)

        def edit(update=False):
            chosen = items.curselection()
            if update and not chosen:
                status.set("请先选中一条规则。")
                return
            try:
                backend, _ = _backend()
                entry = backend.global_whitelist.normalize(kinds[kind.get()], target.get())
            except (KeyError, ValueError) as error:
                status.set(str(error))
                return
            index = int(chosen[0]) if update else len(self._rows)
            if entry in self._rows and self._rows.index(entry) != index:
                status.set("这条规则已经在列表里。")
                return
            self._rows[index:index + int(update)] = [entry]
            redraw(index)
            status.set("待保存")

        def select_row(_event=None):
            selection = items.curselection()
            if selection:
                code, value = self._rows[int(selection[0])]
                kind.set(names[code])
                target.delete(0, "end")
                target.insert(0, value.split("/", 1)[0] if code.startswith("IP-") else value)

        def remove():
            selection = items.curselection()
            if selection:
                self._rows.pop(int(selection[0]))
                redraw()
                status.set("待保存")

        def save():
            disabled(True)
            status.set("正在应用…")
            self._run("/whitelist/save", {"entries": self._rows.copy(), "base": self._base_rows})

        add = Pill(line, "添加", edit)
        add.pack(side="left")
        change = Pill(footer, "更新所选", lambda: edit(True))
        change.pack(side="left", padx=(0, 6))
        delete = Pill(footer, "移除所选", remove)
        delete.pack(side="left")
        apply = Pill(footer, "保存并应用", save, primary=True)
        apply.pack(side="right")

        def disabled(value):
            for button in (add, change, delete, apply):
                button.configure(state="disabled" if value else "normal")

        def received(path, data):
            error = data.get("error")
            status.set(error or data.get("message") or " ")
            if not error:
                self._base_rows = [tuple(row) for row in data["entries"]]
                self._rows = self._base_rows.copy()
                redraw()
            disabled(bool(error and path == "/whitelist"))

        self._whitelist_result = received
        items.bind("<<ListboxSelect>>", select_row)
        disabled(True)
        self._run("/whitelist")
