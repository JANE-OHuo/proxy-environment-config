"""Desktop monitor with a compact screen-edge tab and a local environment assistant."""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import time
import sqlite3
import logging
import tkinter as tk
from tkinter import font as tkfont

from .hud_environment import EnvironmentPane
from .hud_style import (
    ACCENT, ACCENT_2, ACCENT_3, BAD, BG, BORDER, DIM, INFO, LEAK, MUTED, PANEL, PANEL_HI, TEXT,
    UI, WARN, EdgeTab, GradientRule, ModeChip, StatusChip, OK, Tooltip, clamp_window,
    configure_theme, monitor_bounds, place_window, round_window, window_handle, window_rect,
)
from .obs.rules import short_label, prioritize
from .hud_overview import Overview, clipped
from .hud_style import dialog, Pill
from .obs.sampler import fmt_bps

FG = TEXT
KEY = MUTED
MENU_BG = PANEL
MENU_HL = PANEL_HI
MENU_BORDER = BORDER

LEVEL_COLOR = {
    "ok": OK,
    "info": INFO,
    "warn": WARN,
    "bad": BAD,
    "leak": LEAK,
}
LEVEL_ICON = {"ok": "✓", "warn": "⚠", "bad": "✕", "leak": "✕", "info": "○"}

FONT_CANDIDATES = ["Cascadia Mono", "Consolas", "JetBrains Mono", "Courier New"]

# ---------------------------------------------------------------- 尺寸
COL_KEY_W = 46
COL_VAL_W = 198
COL_GAP = 32
MAX_ROWS = 10
MIN_WIDTH = 560

DOCK_SNAP = 26
TAB_THICKNESS = 14
TAB_LENGTH = 96
HIT_MARGIN = 5          # 悬停判定的外扩像素
COLLAPSE_DELAY = 0.65
POLL_MS = 160

FS_SMALL = 9
FS_TIME = 10

# Win32
GWL_EXSTYLE = -20
WS_EX_TRANSPARENT = 0x00000020
WS_EX_LAYERED = 0x00080000


def _pick_font(root) -> str:
    try:
        fams = set(tkfont.families(root))
    except Exception:
        return "Consolas"
    for f in FONT_CANDIDATES:
        if f in fams:
            return f
    return "Consolas"


def _ellipsis(s: str, n: int) -> str:
    s = str(s)
    return s if len(s) <= n else s[: n - 1] + "…"


def _disp_width(s: str) -> int:
    """等宽字体下的显示宽度：中文算 2 列。"""
    w = 0
    for ch in s:
        w += 2 if ord(ch) > 0x2E7F else 1
    return w


def _fit(s: str, limit: int = 28) -> str:
    """把过长的值截断，保证不会顶出窗口右边。"""
    s = str(s)
    if _disp_width(s) <= limit:
        return s
    out = ""
    w = 0
    for ch in s:
        cw = 2 if ord(ch) > 0x2E7F else 1
        if w + cw > limit - 1:
            break
        out += ch
        w += cw
    return out + "…"


def _flag(cc: str | None) -> str:
    if not cc or len(cc) != 2:
        return ""
    return cc.upper()


_EMPTY_VALUES = {"-", "探测中…", "未取得", "待测"}


def _value_ink(value: str) -> str:
    """占位值降为 DIM，避免空行比真实数据更抢眼。"""
    return TEXT if value and value not in _EMPTY_VALUES else DIM


class Hud:
    def __init__(self, sampler, store=None, alpha: float = 0.92,
                 detailed: bool = False, auto_hide: bool = True, activation=None):
        self.sampler = sampler
        self.store = store
        self.detailed = detailed
        self.page = "details" if detailed else "home"
        self.baseline_window = None
        self.active_code = "waiting"
        self.auto_hide = auto_hide
        self.activation = activation

        self.dock: str | None = None
        self.collapsed = False
        self._hover = False
        self._dragging = False
        self._click_through = False
        self._menu_win: tk.Toplevel | None = None
        self._level = "info"
        self._tip_text = {}
        self._history = []
        self._last_sample = None
        self._change_sample = None
        self._ip_change = None

        self._x = 0
        self._y = 0
        self._w = 400
        self._h = 150
        self._tab = None
        self._idle_since = None
        self._wake_until = time.monotonic() + 1.4
        self._bounds = monitor_bounds(0, 0)

        self.root = tk.Tk()
        self.root.title("na-hud")
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.attributes("-alpha", alpha)
        self.root.configure(bg=BG)
        configure_theme(self.root)

        self.font = _pick_font(self.root)
        cell_font = tkfont.Font(root=self.root, font=(self.font, FS_SMALL))
        key_labels = ("Chrome 出口", "WebRTC UDP", "Chrome 转发", "Chrome 策略")
        key_font = tkfont.Font(root=self.root, font=(UI, FS_SMALL))
        self.key_w = max(COL_KEY_W, max(key_font.measure(label) for label in key_labels) + 12)
        self.val_w = max(COL_VAL_W, cell_font.measure("0" * 24) + 8)
        self._build()
        self.root.update_idletasks()
        self._restore_pos()

        self._bind_events()
        self.root.after(120, self._poll)
        self._refresh_tick()
        try:
            from .config import LOG_DIR
            with (LOG_DIR / "hud.log").open("a", encoding="utf-8") as f:
                f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  启动 "
                        f"{self._w}x{self._h} dock={self.dock} "
                        f"collapsed={self.collapsed} detailed={self.detailed}\n")
        except OSError as exc:
            logging.warning("HUD log unavailable: %s", type(exc).__name__)

    # ------------------------------------------------------------ 构建
    def _build(self):
        """一次性建好所有控件，切换视图只显示/隐藏，不销毁，避免绑定丢失。"""
        self.outer = tk.Frame(self.root, bg=BORDER)
        self.outer.pack(fill="both", expand=True)

        inner = tk.Frame(self.outer, bg=BG)
        inner.pack(fill="both", expand=True, padx=1, pady=1)

        body = tk.Frame(inner, bg=BG)
        body.pack(side="left", fill="both", expand=True, padx=(13, 13), pady=(10, 10))
        self.body = body

        self.header = tk.Frame(body, bg=BG, cursor="fleur")
        self.header.pack(fill="x", pady=(0, 6))
        logo = tk.Canvas(self.header, width=28, height=28, bg=BG, highlightthickness=0)
        logo.pack(side="left", padx=(2, 12))
        for x, y, color in ((5, 15, ACCENT), (11, 8, ACCENT), (17, 12, ACCENT_3), (23, 4, ACCENT_3)):
            logo.create_line(x, y, x, 24, width=4, fill=color, capstyle="round")
        self.tabs = {}
        self.tab_lines = {}
        for page, title in (("home", "概览"), ("details", "详情"), ("assistant", "助手")):
            group = tk.Frame(self.header, bg=BG)
            group.pack(side="left", padx=2)
            btn = tk.Button(group, text=title, font=(UI, 9, "bold"), command=lambda p=page: self.select(p),
                            bg=BG, fg=MUTED, activebackground=PANEL_HI, activeforeground=TEXT,
                            relief="flat", bd=0, highlightthickness=0, cursor="hand2", padx=12, pady=4)
            btn.pack()
            line = tk.Frame(group, bg=BG, height=2)
            line.pack(fill="x", padx=11, pady=(0, 1))
            self.tab_lines[page] = line
            self.tabs[page] = btn
        self.more = tk.Button(self.header, text="•••", font=("Segoe UI", 10, "bold"), bg=BG, fg=MUTED,
            activebackground=PANEL_HI, activeforeground=TEXT, relief="flat", bd=0, cursor="hand2",
            command=lambda: self._popup(self.more.winfo_rootx()-100,self.more.winfo_rooty()+30))
        self.more.pack(side="right", padx=2)
        Tooltip(self.more, lambda: "更多操作 · 出口基线、转发修复、贴边、退出")
        self.lbl_time = tk.Label(self.header, bg=BG, fg=DIM, font=(self.font, 9))
        self.lbl_time.pack(side="right", padx=10)
        tk.Frame(body, bg=BORDER, height=1).pack(fill="x")
        self.overview = Overview(body, self)
        self.footer = tk.Frame(body, bg=BG)
        self.verdict = StatusChip(self.footer)
        self.verdict.pack(side="left")
        self.verdict.configure(cursor="hand2")
        self.verdict.bind("<Button-1>", lambda _: self.follow_issue())
        self.verdict_tip = Tooltip(self.verdict, lambda: self._tip_text.get("verdict"))
        self.issue_button = tk.Button(self.footer, text="查看详情", command=self.follow_issue,
            bg=BG, fg=ACCENT, activebackground=BG, activeforeground=TEXT, relief="flat", bd=0,
            font=(UI, 9), cursor="hand2")
        self.issue_button.pack(side="right")
        self.note = tk.Label(self.footer, text="", font=(UI, 9), bg=BG, fg=MUTED, anchor="w")
        self.note.pack(side="left", fill="x", expand=True, padx=8)

        # ---- 观测网格
        self.grid = tk.Frame(body, bg=BG)
        self.grid.pack(fill="x")
        for col, w in ((0, self.key_w), (1, self.val_w), (3, self.key_w), (4, self.val_w)):
            self.grid.columnconfigure(col, minsize=w)
        self.grid.columnconfigure(2, minsize=COL_GAP)

        for col, name in ((0, "出口与浏览器"), (3, "连接与代理")):
            head = tk.Frame(self.grid, bg=BG)
            head.grid(row=0, column=col, columnspan=2, sticky="ew", pady=(0, 5))
            tk.Label(head, text=name, bg=BG, fg=ACCENT, font=(UI, 9, "bold")).pack(side="left")
            if col == 3:
                self.traffic = tk.Canvas(head, bg=BG, width=94, height=19, highlightthickness=0)
                self.traffic.pack(side="right", padx=(0, 7))
                Tooltip(self.traffic, lambda: "最近 40 个样本的下载速率，相对刻度")

        self.divider = tk.Frame(self.grid, bg=BORDER, width=1)
        self.divider.grid(row=0, column=2, rowspan=MAX_ROWS + 1, sticky="ns", pady=(1, 1))

        # ---- 数据行（建满，按需显示）
        self.rows: list[dict] = []
        for i in range(MAX_ROWS):
            r = 1 + i
            ek = tk.Label(self.grid, text="", bg=BG, fg=MUTED,
                          font=(UI, FS_SMALL), anchor="w", pady=2)
            ek.grid(row=r, column=0, sticky="w")
            ev = tk.Label(self.grid, text="", bg=BG, fg=FG,
                          font=(UI, FS_SMALL), anchor="w", pady=2)
            ev.grid(row=r, column=1, sticky="w")
            ik = tk.Label(self.grid, text="", bg=BG, fg=MUTED,
                          font=(UI, FS_SMALL), anchor="w", pady=2)
            ik.grid(row=r, column=3, sticky="w")
            iv = tk.Label(self.grid, text="", bg=BG, fg=FG,
                          font=(UI, FS_SMALL), anchor="w", pady=2)
            iv.grid(row=r, column=4, sticky="w")
            for label, key in ((ek, ek), (ev, ek), (ik, ik), (iv, ik)):
                Tooltip(label, lambda key=key: self._tip_text.get(key.cget("text")))
            self.rows.append({"ek": ek, "ev": ev, "ik": ik, "iv": iv, "shown": True})

        self.environment = EnvironmentPane(
            body, self.grid, bg=BG, fg=FG, muted=KEY,
            font=(UI, FS_SMALL), refresh_external=self._refresh_external,
        )

    def _visible_rows(self):
        return MAX_ROWS if self.detailed else 0

    def _relayout(self):
        self.detailed = self.page == "details"
        for key, btn in self.tabs.items():
            btn.configure(fg=ACCENT_3 if key == self.page else MUTED)
            self.tab_lines[key].configure(bg=ACCENT_3 if key == self.page else BG)
        self.overview.pack_forget()
        self.grid.pack_forget()
        self.footer.pack_forget()
        self.environment.hide_sections()
        if self.page == "home":
            self.overview.pack(fill="x")
        elif self.detailed:
            self.grid.pack(fill="x", pady=(12, 0))
        self.environment.show_page(self.page)
        self.footer.pack(fill="x", pady=(13, 1))
        self.body.update_idletasks()
        scale = self.root.winfo_fpixels("1i") / 96
        self._w = max(440, round(410 * scale))
        if self.detailed:
            self._w = max(self._w, self.grid.winfo_reqwidth()+34, 610)
        self._h = max(120, self.body.winfo_reqheight()+24)
        self._apply_size()

    def select(self, page):
        self.page = page
        self._relayout()
        self._clamp()
        self._apply(*self._expanded_xy())
        self._save_state()
        self.refresh()

    def follow_issue(self):
        if self.active_code == "R07" or self.detailed and self.active_code == "ok":
            self.open_baseline()
        elif self.active_code == "bridge":
            self.select("details")
            self.environment.repair_relay()
        elif self.active_code == "route":
            self.environment.open_verge()
        elif self.active_code == "offline":
            self.start_monitor()
        elif self.active_code == "browser" and self.detailed:
            self.environment.check_leaks()
        elif self.detailed:
            self.environment.refresh_now()
        else:
            self.select("details")

    def start_monitor(self):
        from .config import ROOT
        import sys, subprocess
        try:
            subprocess.Popen([str(Path(sys.executable).with_name("pythonw.exe")), "-B",
                              str(ROOT / "na-monitor.pyw")], cwd=ROOT, close_fds=True)
            self.note.configure(text="已请求启动监控")
        except OSError:
            self.note.configure(text="启动失败，请检查安装")

    def open_baseline(self):
        from .config import load_state
        if self.baseline_window is not None and self.baseline_window.winfo_exists():
            self.baseline_window.lift()
            return
        top, body = dialog(self.root, "主机出口基线")
        self.baseline_window = top
        try:
            previous = load_state(strict=True).get("baseline_ip")
            candidate = self.store.baseline_candidate()
        except (ValueError, OSError, AttributeError, sqlite3.Error):
            tk.Label(body, text="当前观测暂不可确认，请复测出口并排除其他异常。", bg=BG, fg=WARN).pack()
            return
        for label, value in (("已保存基线", previous or "未设置"), ("当前主机出口", candidate)):
            tk.Label(body, text=label, font=(UI, 9), bg=BG, fg=MUTED).pack(anchor="w")
            tk.Label(body, text=value, font=(self.font, 13), bg=BG, fg=TEXT).pack(anchor="w", pady=(1, 9))
        msg = tk.Label(body, text="仅在确认这是预期出口后更新。不会更改代理或白名单。",
                       font=(UI, 9), bg=BG, fg=WARN)
        msg.pack(anchor="w", pady=5)
        def confirm():
            try:
                self.store.confirm_baseline(previous, candidate)
            except (OSError, ValueError, sqlite3.Error):
                msg.configure(text="保存失败或观测已变化，请关闭后重新核对。")
                return
            top.destroy()
            self.note.configure(text="基线已确认")
        if previous != candidate:
            Pill(body, "确认使用当前出口", confirm).pack(anchor="e", pady=(8, 0))

    # ------------------------------------------------------------ 窗口句柄
    def _hwnd(self):
        return window_handle(self.root)

    def _apply(self, x: int, y: int):
        place_window(self.root, int(x), int(y))
        self._x, self._y = int(x), int(y)

    def _apply_size(self):
        self.root.geometry(f"{self._w}x{self._h}")
        self.root.update_idletasks()
        if not self.collapsed:
            round_window(self.root)

    def _expanded_xy(self):
        left, top, right, bottom = self._bounds
        x = {"left": left, "right": right - self._w}.get(self.dock, self._x)
        y = {"top": top, "bottom": bottom - self._h}.get(self.dock, self._y)
        return x, y

    def _restore_pos(self):
        from .config import load_state
        state = load_state()
        self.page = state.get("hud_page", self.page)
        if self.page not in self.tabs:
            self.page = "home"
        if self.auto_hide:
            self.auto_hide = bool(state.get("hud_auto_dock", True))
        self.dock = state.get("hud_dock")
        self._relayout()
        pos = state.get("hud_pos")
        if isinstance(pos, (list, tuple)) and len(pos) == 2:
            self._x, self._y = map(int, pos)
            self._bounds = monitor_bounds(self._x + self._w // 2, self._y + self._h // 2)
        else:
            left, top, right, bottom = self._bounds
            self._x, self._y = right - self._w - 24, top + 60
        self._clamp()
        self._apply(*self._expanded_xy())

    def _clamp(self):
        self._x, self._y = clamp_window(self._x, self._y, self._w, self._h, self._bounds)

    def _detect_dock(self, x, y):
        left, top, right, bottom = self._bounds
        distances = {"left": x - left, "right": right - x - self._w,
                     "top": y - top, "bottom": bottom - y - self._h}
        closest = min(distances, key=distances.get)
        return closest if distances[closest] <= DOCK_SNAP else None

    def _save_state(self):
        try:
            from .config import load_state, save_state
            st = load_state(strict=True)
            st["hud_pos"] = [self._x, self._y]
            st["hud_dock"] = self.dock
            st["hud_page"] = self.page
            st["hud_auto_dock"] = self.auto_hide
            save_state(st)
        except (OSError, ValueError) as exc:
            logging.warning("Cannot persist HUD state: %s", type(exc).__name__)

    def _expand(self):
        if not self.collapsed:
            return
        self.collapsed = False
        if self._tab is not None:
            self._tab.destroy()
        self._tab = None
        self._idle_since = None
        self.root.deiconify()
        self.root.update_idletasks()
        round_window(self.root)
        self._apply(*self._expanded_xy())
        self.root.lift()

    def _collapse(self):
        if not self.dock or self.collapsed or not self.auto_hide:
            return
        left, top, right, bottom = self._bounds
        vertical = self.dock in {"left", "right"}
        width, height = (TAB_THICKNESS, TAB_LENGTH) if vertical else (TAB_LENGTH, TAB_THICKNESS)
        x = min(max(self._x + (self._w - width) // 2, left), right - width)
        y = min(max(self._y + (self._h - height) // 2, top), bottom - height)
        x = {"left": left, "right": right - width}.get(self.dock, x)
        y = {"top": top, "bottom": bottom - height}.get(self.dock, y)
        stops = self._tab_stops()
        tab = EdgeTab(self.root, width, height, vertical=vertical,
                      stops=stops, command=self._expand)
        tab.deiconify()
        tab.update_idletasks()
        try:
            place_window(tab, x, y, topmost=True)
        except OSError:
            tab.destroy()
            self._idle_since = None
            return
        self._tab = tab
        self.collapsed = True
        self.root.withdraw()

    def _tab_stops(self):
        level = getattr(self, "_level", "ok")
        if level == "warn":
            return (WARN, "#FFB25E", WARN)
        if level in {"bad", "leak"}:
            return (BAD, LEAK, BAD)
        if level == "info":
            return (MUTED, INFO, MUTED)
        return (ACCENT_2, ACCENT, ACCENT_3)

    def _hit_area(self):
        if self.collapsed:
            x, y, right, bottom = window_rect(self._tab)
            width, height = right - x, bottom - y
        else:
            x, y, width, height = self._x, self._y, self._w, self._h
        m = HIT_MARGIN
        return x - m, y - m, width + 2 * m, height + 2 * m

    def _apply_click_through(self, on: bool):
        try:
            u = ctypes.windll.user32
            hwnd = self._hwnd()
            cur = u.GetWindowLongW(wintypes.HWND(hwnd), GWL_EXSTYLE)
            if on:
                u.SetWindowLongW(wintypes.HWND(hwnd), GWL_EXSTYLE, cur | WS_EX_TRANSPARENT | WS_EX_LAYERED)
            else:
                u.SetWindowLongW(wintypes.HWND(hwnd), GWL_EXSTYLE, (cur & ~WS_EX_TRANSPARENT) | WS_EX_LAYERED)
        except OSError:
            self._click_through = False

    def _poll(self):
        try:
            now = time.monotonic()
            if self.activation:
                kernel, event = self.activation
                if kernel.WaitForSingleObject(event, 0) == 0:
                    self._expand()
                    self._wake_until = now + 1.6
                    self.root.lift()
            px, py = self.root.winfo_pointerxy()
            hx, hy, width, height = self._hit_area()
            inside = hx <= px <= hx + width and hy <= py <= hy + height
            if inside != self._hover:
                self._hover = inside
                if self._click_through and not self.collapsed:
                    self._apply_click_through(not inside)
            if inside and self.collapsed:
                self._expand()
            active = (inside or self._dragging or self._menu_win is not None or self.environment.interaction_open()
                      or (self.baseline_window is not None and self.baseline_window.winfo_exists()))
            if active or self.collapsed or not self.auto_hide or not self.dock or now < self._wake_until:
                self._idle_since = None
            elif self._idle_since is None:
                self._idle_since = now
            elif now - self._idle_since >= COLLAPSE_DELAY:
                self._collapse()
        finally:
            self.root.after(POLL_MS, self._poll)

    def _bind_events(self):
        anchor = None

        def can_drag(widget):
            return widget.winfo_toplevel() == self.root and isinstance(
                widget, (tk.Tk, tk.Frame, tk.Label),
            ) or widget in (self.overview.hero, self.overview.stats
            )

        def press(e):
            nonlocal anchor
            if not can_drag(e.widget):
                return
            self._close_menu()
            anchor = e.x_root, e.y_root, self._x, self._y

        def move(e):
            if anchor is None:
                return
            x, y, ox, oy = anchor
            dx, dy = e.x_root - x, e.y_root - y
            if self._dragging or max(abs(dx), abs(dy)) >= 4:
                self._dragging = True
                self._apply(ox + dx, oy + dy)

        def release(e):
            nonlocal anchor
            anchor = None
            if not self._dragging:
                return
            self._dragging = False
            self._bounds = monitor_bounds(e.x_root, e.y_root)
            self.dock = self._detect_dock(self._x, self._y)
            self._clamp()
            self._apply(*self._expanded_xy())
            self._idle_since = None
            self._save_state()

        def dbl(e):
            nonlocal anchor
            if not can_drag(e.widget) or self._dragging:
                return
            anchor = None
            self._toggle_detail()
            return "break"

        self.root.bind("<ButtonPress-1>", press)
        self.root.bind("<B1-Motion>", move)
        self.root.bind("<ButtonRelease-1>", release)
        self.root.bind("<Double-Button-1>", dbl)
        self.root.bind("<Button-3>", lambda e: self._popup(e.x_root, e.y_root))
        self.root.bind("<Escape>", lambda e: self._close_menu())

    def _toggle_detail(self):
        self.select("home" if self.detailed else "details")

    # ------------------------------------------------------------ 自绘菜单
    def _popup(self, x: int, y: int):
        self._close_menu()

        items = [
            ("打开 Clash Verge", self.environment.open_verge),
            ("修复 Chrome 转发", self.environment.repair_relay),
            None,
            ("主机出口基线", self.open_baseline),
            ("切换 概览 / 详情", self._toggle_detail),
            ("关闭贴边收起" if self.auto_hide else "开启贴边收起", self._toggle_auto_hide),
            ("取消点击穿透" if self._click_through else "开启点击穿透", self._toggle_click_through),
            None,
            ("贴到屏幕右侧", lambda: self._snap("right")),
            ("取消贴边", self._undock),
            None,
            ("退出浮窗", self.close),
        ]

        top = tk.Toplevel(self.root)
        top.withdraw()
        top.overrideredirect(True)
        top.attributes("-topmost", True)
        top.configure(bg=MENU_BORDER)
        self._menu_win = top

        inner = tk.Frame(top, bg=MENU_BG)
        inner.pack(fill="both", expand=True, padx=1, pady=6)

        for it in items:
            if it is None:
                tk.Frame(inner, bg=MENU_BORDER, height=1).pack(fill="x", pady=4)
                continue
            label, cmd = it
            row = tk.Label(inner, text=label, bg=MENU_BG, fg=FG, cursor="hand2",
                           font=(UI, 9), anchor="w", padx=15, pady=6)
            row.pack(fill="x")

            def enter(e, w=row):
                w.configure(bg=MENU_HL, fg=ACCENT)

            def leave(e, w=row):
                w.configure(bg=MENU_BG, fg=FG)

            def click(e, c=cmd):
                self._close_menu()
                c()
                return "break"

            row.bind("<Enter>", enter)
            row.bind("<Leave>", leave)
            row.bind("<Button-1>", click)

        top.update_idletasks()
        mw, mh = top.winfo_reqwidth(), top.winfo_reqheight()
        px, py = clamp_window(x, y, mw, mh, monitor_bounds(x, y))
        top.deiconify()
        top.update_idletasks()
        place_window(top, px, py, topmost=True)
        round_window(top, 11)
        top.bind("<Button-1>", lambda _event: self._close_menu())
        top.bind("<Escape>", lambda _event: self._close_menu())
        top.bind("<FocusOut>", lambda event: self._close_menu() if event.widget == top else None)
        try:
            top.grab_set()
            top.focus_force()
        except tk.TclError:
            self._close_menu()

    def _close_menu(self):
        top = self._menu_win
        self._menu_win = None
        if top is not None and top.winfo_exists():
            if top.grab_current() == top:
                top.grab_release()
            top.destroy()

    # ------------------------------------------------------------ 开关
    def _toggle_auto_hide(self):
        self.auto_hide = not self.auto_hide
        if not self.auto_hide and self.collapsed:
            self._expand()
        self._save_state()

    def _snap(self, side: str):
        self._expand()
        self.dock = side
        self._clamp()
        x, y = self._expanded_xy()
        self._apply(x, y)
        self._save_state()
        self._idle_since = None

    def _undock(self):
        self._expand()
        self.dock = None
        self._clamp()
        self._apply(self._x, self._y)
        self._save_state()

    def _toggle_click_through(self):
        self._click_through = not self._click_through
        # 开启立即生效；关闭时确保恢复可交互（悬停状态下本来就该可交互）
        self._apply_click_through(self._click_through and not self._hover)

    # ------------------------------------------------------------ 刷新
    def _refresh_external(self):
        if self.sampler is None:
            return False
        return self.sampler.request_external() is not False

    def refresh(self):
        try:
            s = self.sampler.snapshot() if self.sampler else {}
            self._render(s)
        except Exception as exc:
            self.verdict.set_state(WARN, "显示异常")
            self._tip_text["verdict"] = type(exc).__name__
            self._level = "warn"
            self.active_code = "unknown"
            self.issue_button.configure(text="查看详情  ›")

    def _refresh_tick(self):
        self.refresh()
        self.root.after(700, self._refresh_tick)

    def _ext_cells(self, s: dict) -> list[tuple[str, str]]:
        ext = s.get("ext") or {}
        cc = (ext.get("cc") or "").upper()
        ip = ext.get("ip")
        cells = [("出口", f"{_flag(cc)} {ip}".strip() if ip else ("探测中…" if not ext else "未取得"))]
        timestamp = ext.get("ts")
        if timestamp and timestamp != self._change_sample and self.store is not None:
            self._ip_change = self.store.latest_ip_change(timestamp)
            self._change_sample = timestamp
        change = self._ip_change
        self._tip_text["出口"] = f"当前主机出口：{ip or '未取得'}\n" + (
            f"最近观察到的主机出口变化\n{change['before']} → {change['after']}\n"
            f"{_sample_time(change['ts'])}" if change else "保留的样本中暂无出口 IP 变化。"
        )
        org = ext.get("asn") or ext.get("isp") or ""
        dcc = (ext.get("dns_cc") or "").upper()
        dip = ext.get("dns_ip")
        cells.append(("DNS IP", f"{_flag(dcc)} {dip}".strip() if dip else ("未取得" if ext else "探测中…")))
        self._tip_text["DNS IP"] = f"主机探测所见 DNS 解析器\n{dip or '未取得'}"
        if dcc:
            self._tip_text["DNS IP"] += f" · {dcc} {ext.get('dns_isp') or ''}".rstrip()

        chrome = self.environment.chrome_egress
        chrome_ip = chrome.get("ip")
        chrome_value = f"{_flag(chrome.get('location'))} {chrome_ip}".strip() if chrome_ip else "待检测"
        if "/egress" in self.environment.pending:
            chrome_value = "检测中…"
        elif chrome_ip and not 0 <= time.time() - chrome.get("ts", 0) < 120:
            chrome_value = "已过期 · 请复测"
        elif chrome.get("error"):
            chrome_value = "未取得"
        cells.append(("Chrome 出口", chrome_value))
        self._tip_text["Chrome 出口"] = (
            f"Cloudflare 看到的 Chrome 转发 HTTPS 出口\n{chrome_ip} · {_sample_time(chrome.get('ts'))}"
            if chrome_ip else chrome.get("error") or "点击「检测出口」查询 Chrome 转发的 HTTPS 出口。"
        )
        cells.extend(self._browser_cells())
        age = time.time() - timestamp if timestamp else None
        expired = age is not None and not 0 <= age <= (s.get("intl") or {}).get("_ttl", 120)
        cells.append(("采样时间", ("已过期 · " if expired else "") + _sample_time(timestamp, "%H:%M:%S")
                      if timestamp else "等待采样"))
        self._tip_text["采样时间"] = "最近一轮主机外部观测时间。点击「刷新观测」可立即请求新一轮探测。"

        if self.detailed:
            wok = ext.get("web_ok")
            web = f"可达 {ext.get('web_ms')}ms" if wok == 1 else "不可达" if wok == 0 else "待测"
            v6 = (s.get("intl") or {}).get("ipv6_global")
            cells.extend([
                ("归属", _short_isp(org) if org else "-"),
                ("城市", ext.get("city") or "-"),
                ("Web", web),
                ("IPv6", "待测" if v6 is None else "无全局地址" if not v6 else f"{v6} 个候选地址"),
            ])
        return cells

    def _browser_cells(self):
        results = self.environment.leak_results
        if "/leaks" in self.environment.pending:
            return [("DNS 检测", "检测中…"), ("WebRTC UDP", "检测中…")]
        if not results.get("ts"):
            error = results.get("error")
            for label in ("DNS 检测", "WebRTC UDP"):
                self._tip_text[label] = error or "点击「检测 DNS 与 WebRTC UDP」运行一次临时 Chrome 检测。"
            state = "检测失败" if error else "待检测"
            return [("DNS 检测", state), ("WebRTC UDP", state)]

        dns = results["dns"]
        resolvers = dns["resolvers"]
        if not resolvers:
            dns_value = "未取得解析器"
        elif dns["unexpected"]:
            dns_value = "解析器地区异常"
        elif dns["matched"]:
            dns_value = "解析器地区符合"
        else:
            dns_value = "已取得解析器"
        if not 0 <= time.time() - results["ts"] < 120:
            return [("DNS 检测", "已过期 · 请复测"), ("WebRTC UDP", "已过期 · 请复测")]
        checked = _sample_time(results["ts"])
        dns_location = "\n".join(f"{row['ip']} {row['geo']}".rstrip() for row in resolvers)
        expected = "、".join(dns["expected"]) or "未配置"
        self._tip_text["DNS 检测"] = (
            f"临时 Chrome · edns.ip-api.com · {checked}\n"
            f"取得 {dns['completed']}/3 个探测响应\n"
            f"{dns_location or '未取得解析器'}\n配置的允许地区：{expected}。"
            "地区匹配仅是线索，覆盖本次测试域名。"
        )

        rtc = results["webrtc"]
        public = rtc["public_udp"]
        rtc_value = "发现公网 UDP" if public else "未见公网 UDP" if rtc["complete"] else "收集未完成"
        self._tip_text["WebRTC UDP"] = (
            f"临时 Chrome · Google / Cloudflare STUN · {checked}\n"
            + ("公开 ICE 地址：" + "、".join(public) if public else rtc_value)
        )
        if rtc["errors"]:
            self._tip_text["WebRTC UDP"] += "\nICE 错误码：" + "、".join(map(str, rtc["errors"]))
        return [("DNS 检测", dns_value), ("WebRTC UDP", rtc_value)]

    def _int_cells(self, s: dict) -> list[tuple[str, str]]:
        intl = s.get("intl") or {}
        cells: list[tuple[str, str]] = []

        if not intl.get("client_ok"):
            cells.append(("模式", "未取得"))
        else:
            cells.append(("接管方式", {1: "TUN 已开启", 0: "TUN 已关闭"}.get(intl.get("tun"), "未取得")))

        cells.append(("节点", _fit(intl.get("node") or "-", 28)))

        d = intl.get("direct_conns") or 0
        p = intl.get("proxy_conns") or 0
        cells.append(("连接", f"{intl.get('conns') or 0} (直{d}/代{p})"))

        cells.append(("吞吐", f"▼{fmt_bps(intl.get('down_bps'))} ▲{fmt_bps(intl.get('up_bps'))}"))

        chrome = self.environment.protection
        relay = "等待状态"
        policy = "等待状态"
        if chrome:
            relay = ("就绪" if chrome.get("protected") and chrome.get("ready") else "转发在线 · 路由待就绪"
                     ) if chrome.get("relay") else "未运行"
            policy = "已写入" if chrome.get("chrome_policy") else "未接入"
        cells.extend([("Chrome 转发", relay), ("Chrome 策略", policy)])
        self._tip_text["节点"] = intl.get("node") or "未取得"
        self._tip_text["Chrome 转发"] = "本机转发由 Windows 登录项自动启动。异常时可右键修复。"
        self._tip_text["Chrome 策略"] = "当前用户的固定代理、QUIC 与 WebRTC 设置。实际连接需单独验证。"

        if self.detailed:
            jit = s.get("jitter")
            cells.append(("抖动", f"{jit} ms" if jit is not None else "-"))
            loss = s.get("loss")
            cells.append(("探测失败率", f"{loss * 100:.1f}%" if loss is not None else "待测"))
            cells.append(("规则", f"{intl.get('rules') or 0} / {intl.get('nodes') or 0} 节点"))
            cells.append(("网卡", f"TUN {intl.get('tun_count') or 0} · {_ellipsis(intl.get('route_if') or '-', 12)}"))
        if not intl.get("client_ok"):
            cells = [(k, val if k.startswith("Chrome") else "未取得") for k, val in cells]
        return cells

    def _draw_traffic(self, snap):
        if snap.get("ts") == self._last_sample:
            return
        self._last_sample = snap.get("ts")
        value = (snap.get("intl") or {}).get("down_bps")
        self.traffic.delete("all")
        if value is None:
            self._history.clear()
            return
        self._history = [*self._history[-39:], value]
        if len(self._history) > 1:
            peak = max(1, max(self._history))
            self.traffic.create_line(*[(92 - 2.3*i, 17 - 14*v/peak)
                                       for i, v in enumerate(reversed(self._history))],
                                     fill=ACCENT_3, width=1.6)

    def _render(self, s: dict):
        self._tip_text.clear()
        host = s.get("verdict") or {"level": "info", "code": "waiting", "msg": "等待后台快照"}
        chrome = s.get("protection") if "protection" in s else self.environment.protection
        if "protection" in s:
            self.environment.protection = chrome or {}
        if host["code"] in ("offline", "storage", "waiting") and not s.get("ts"):
            if host["code"] in ("offline", "storage"):
                self.environment.protection = {}
            v = host
        else:
            evidence = host if host["code"] == "recovering" else s.get("host", host)
            v = prioritize(evidence, chrome, self.environment.leak_results).to_dict()
        level = v["level"]
        self.active_code = code = v["code"]
        self._tip_text["verdict"] = "\n".join(dict.fromkeys(
            [v.get("msg", "")] + [hit["msg"] for hit in v.get("hits", [])]))
        if s.get("issues"):
            self._tip_text["verdict"] += "\n后台异常：" + ", ".join(s["issues"])
        action = {"R07": "核对基线", "bridge": "修复转发", "route": "打开 Verge",
                  "offline": "启动监控", "browser": "重新检测" if self.detailed else "查看详情",
                  "ok": "出口基线" if self.detailed else "查看详情"}
        self.issue_button.configure(text=action.get(code, "刷新检测" if self.detailed else "查看详情") + "  ›")
        prompts = {"R07": "与已保存的出口不同", "bridge": "Chrome 转发已中断",
                   "route": "请检查代理内核", "offline": "未收到后台快照", "ok": "最近一轮检测通过",
                   "stale": "请重新检测出口", "browser": "请检查 DNS / UDP",
                   "policy": "请检查 Chrome 设置", "R05": "连续多轮未成功"}
        self.note.configure(text=prompts.get(code, ""), fg=MUTED if level in ("info","ok") else WARN)
        color = LEVEL_COLOR.get(level, LEVEL_COLOR["ok"])
        self._level = level
        self._level_color = color
        if self.collapsed and self._tab is not None:
            try:
                self._tab.set_stops(self._tab_stops())
            except (AttributeError, tk.TclError):
                pass

        self._draw_traffic(s)
        self.lbl_time.configure(text=time.strftime("%H:%M:%S"))

        self.overview.update_sample(s)
        txt = "主机观测正常" if level == "ok" else short_label(v.get("code"), level)
        self.verdict.set_state(color, txt)

        ext = self._ext_cells(s)
        intl = self._int_cells(s)
        if code == "R07":
            self._tip_text["verdict"] += "\n" + self._tip_text["出口"]

        for i, rr in enumerate(self.rows[: self._visible_rows()]):
            e = ext[i] if i < len(ext) else ("", "")
            n = intl[i] if i < len(intl) else ("", "")
            rr["ek"].configure(text=e[0])
            rr["ev"].configure(text=_fit(e[1]), fg=_value_ink(e[1]))
            rr["ik"].configure(text=n[0])
            rr["iv"].configure(text=_fit(n[1]), fg=_value_ink(n[1]))

        # 关键项着色
        if (s.get("intl") or {}).get("client_ok") and (s.get("intl") or {}).get("tun") == 0:
            for rr in self.rows:
                if rr["ik"].cget("text") == "接管方式":
                    rr["iv"].configure(fg=LEVEL_COLOR["warn"])
        web_ok = (s.get("ext") or {}).get("web_ok")
        leaks = self.environment.leak_results
        for rr in self.rows:
            if rr["ek"].cget("text") == "Web" and web_ok == 0:
                rr["ev"].configure(fg=LEVEL_COLOR["bad"])
            if "/leaks" not in self.environment.pending:
                if rr["ek"].cget("text") == "DNS 检测" and leaks.get("dns", {}).get("unexpected"):
                    rr["ev"].configure(fg=LEVEL_COLOR["warn"])
                if rr["ek"].cget("text") == "WebRTC UDP" and leaks.get("webrtc", {}).get("public_udp"):
                    rr["ev"].configure(fg=LEVEL_COLOR["leak"])

    # ------------------------------------------------------------ 生命周期
    def run(self):
        try:
            self.root.mainloop()
        except KeyboardInterrupt:
            self.close()

    def close(self):
        self._close_menu()
        self._save_state()
        try:
            self.root.destroy()
        except tk.TclError:
            return


_SHORT_ISP = {
    "akamai": "Akamai", "cloudflare": "Cloudflare", "google": "Google",
    "cogent": "Cogent", "amazon": "AWS", "hkt": "HKT", "pccw": "PCCW",
    "chinanet": "电信", "unicom": "联通", "mobile": "移动",
    "alibaba": "阿里", "tencent": "腾讯",
}


def _sample_time(ts, fmt="%Y-%m-%d %H:%M:%S"):
    return time.strftime(fmt, time.localtime(ts)) if ts else "时间未知"


def _short_isp(s: str) -> str:
    if not s:
        return ""
    low = s.lower()
    for k, v in _SHORT_ISP.items():
        if k in low:
            return v
    return s.split(",")[0].split(" ")[0][:14]


def launch(sampler, store=None, alpha: float = 0.92, detailed: bool = False,
           auto_hide: bool = True, interval: float = 1.0):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateEventW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_wchar_p]
    kernel.CreateEventW.restype = ctypes.c_void_p
    kernel.SetEvent.argtypes = [ctypes.c_void_p]
    kernel.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    event = kernel.CreateEventW(None, False, False, r"Local\ClashEnvironmentHud")
    if not event:
        raise ctypes.WinError(ctypes.get_last_error())
    if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        kernel.SetEvent(event)
        kernel.CloseHandle(event)
        return
    try:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
        if hasattr(sampler, "start"):
            sampler.start(interval=interval)
        hud = Hud(sampler, store=store, alpha=alpha, detailed=detailed, auto_hide=auto_hide,
                  activation=(kernel, event))
        hud.run()
    finally:
        kernel.CloseHandle(event)
