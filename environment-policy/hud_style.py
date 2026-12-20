"""深色桌面主题。颜色仅用于交互与状态，控件均由 Tk 绘制。"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import math
import tkinter as tk
from tkinter import font as tkfont, ttk


# ---------------------------------------------------------------- 色板
BG = "#10151D"
SURFACE = PANEL = "#19212D"
PANEL_HI = "#253447"
BORDER = "#283342"
BORDER_HI = "#384A60"
TEXT = "#EFF3FA"
MUTED = "#ABBACD"
DIM = "#8496AE"
ACCENT = "#88B9FF"
ACCENT_2 = "#779BEE"
ACCENT_3 = "#86E1D7"
ACCENT_DEEP = "#4268AA"
ACCENT_SOFT = "#203553"
VIOLET = ACCENT_2
HOVER = PANEL_HI
INK = "#10151D"
GLOW_STOPS = (ACCENT_3, ACCENT, ACCENT_2)
OK = "#65DFB4"
INFO = "#A6B7CD"
WARN = "#FFC778"
BAD = "#FF928E"
LEAK = "#FF7084"

UI = "Microsoft YaHei UI"
ICON = "Segoe UI Symbol"

SWP_NOSIZE = 0x0001
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
USER = ctypes.WinDLL("user32", use_last_error=True)
USER.GetWindowRect.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.RECT))
USER.GetWindowRect.restype = wintypes.BOOL
USER.SetWindowPos.argtypes = (wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                              ctypes.c_int, ctypes.c_int, wintypes.UINT)
USER.SetWindowPos.restype = wintypes.BOOL
USER.GetAncestor.argtypes = (wintypes.HWND, wintypes.UINT)
USER.GetAncestor.restype = wintypes.HWND


class MonitorInfo(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("monitor", wintypes.RECT),
                ("work", wintypes.RECT), ("flags", wintypes.DWORD)]


def monitor_bounds(x, y):
    USER.MonitorFromPoint.argtypes = (wintypes.POINT, wintypes.DWORD)
    USER.MonitorFromPoint.restype = wintypes.HMONITOR
    USER.GetMonitorInfoW.argtypes = (wintypes.HMONITOR, ctypes.POINTER(MonitorInfo))
    info = MonitorInfo()
    info.size = ctypes.sizeof(info)
    monitor = USER.MonitorFromPoint(wintypes.POINT(int(x), int(y)), 2)
    if USER.GetMonitorInfoW(monitor, ctypes.byref(info)):
        return info.work.left, info.work.top, info.work.right, info.work.bottom
    return 0, 0, USER.GetSystemMetrics(0), USER.GetSystemMetrics(1)


def window_handle(window):
    handle = window.winfo_id()
    return USER.GetAncestor(handle, 2) or handle


def window_rect(window):
    bounds = wintypes.RECT()
    if not USER.GetWindowRect(window_handle(window), ctypes.byref(bounds)):
        raise ctypes.WinError(ctypes.get_last_error())
    return bounds.left, bounds.top, bounds.right, bounds.bottom


def place_window(window, x, y, *, topmost=False):
    after = wintypes.HWND(-1) if topmost else None
    flags = SWP_NOSIZE | SWP_NOACTIVATE
    if not topmost:
        flags |= SWP_NOZORDER
    if not USER.SetWindowPos(window_handle(window), after, x, y, 0, 0, flags):
        raise ctypes.WinError(ctypes.get_last_error())


def clamp_window(x, y, width, height, bounds):
    left, top, right, bottom = bounds
    return max(left, min(x, right - width)), max(top, min(y, bottom - height))


def round_window(window, radius=18):
    hwnd = window_handle(window)
    left, top, right, bottom = window_rect(window)
    size = (right - left + 1, bottom - top + 1, radius)
    if getattr(window, "_rounded_size", None) == size or min(size[:2]) < 2:
        return
    create = ctypes.windll.gdi32.CreateRoundRectRgn
    create.argtypes = (ctypes.c_int,) * 6
    create.restype = wintypes.HRGN
    region = create(0, 0, *size[:2], radius * 2, radius * 2)
    if region:
        apply = ctypes.windll.user32.SetWindowRgn
        apply.argtypes = (wintypes.HWND, wintypes.HRGN, wintypes.BOOL)
        window._rounded_size = size
        if not apply(hwnd, region, True):
            window._rounded_size = None
            ctypes.windll.gdi32.DeleteObject(wintypes.HRGN(region))


# ---------------------------------------------------------------- 颜色工具

def _rgb(color: str) -> tuple[int, int, int]:
    color = color.lstrip("#")
    return int(color[0:2], 16), int(color[2:4], 16), int(color[4:6], 16)


def mix(first: str, second: str, amount: float) -> str:
    """把 first 按 amount 混向 second，用于模拟透明度与渐变。"""
    amount = max(0.0, min(1.0, amount))
    a, b = _rgb(first), _rgb(second)
    return "#%02x%02x%02x" % tuple(round(x + (y - x) * amount) for x, y in zip(a, b))


def ramp(t: float, stops=GLOW_STOPS) -> str:
    """在多段色标之间取色，t 超出范围会钳制。"""
    t = max(0.0, min(1.0, t)) * (len(stops) - 1)
    index = min(len(stops) - 2, int(t))
    return mix(stops[index], stops[index + 1], t - index)


def paint_gradient(canvas, x0, y0, x1, y1, *, vertical=True, stops=GLOW_STOPS,
                   phase: float = 0.0, tag=None, brightness: float = 1.0, fade=None):
    """在矩形内画多段流光渐变，用于呼吸下划线和章节刻线。"""
    length = max(1, int((y1 - y0) if vertical else (x1 - x0)))
    for offset in range(length):
        color = ramp((offset / length + phase) % 1.0, stops)
        if brightness < 0.999:
            color = mix(fade or BG, color, max(0.0, brightness))
        if vertical:
            canvas.create_line(x0, y0 + offset, x1, y0 + offset, fill=color, tags=tag)
        else:
            canvas.create_line(x0 + offset, y0, x0 + offset, y1, fill=color, tags=tag)


# ---------------------------------------------------------------- 主题

def configure_theme(window):
    style = ttk.Style(window)
    if "clam" in style.theme_names():
        style.theme_use("clam")
    style.configure("TFrame", background=BG)
    style.configure("TLabel", background=BG, foreground=TEXT, font=(UI, 9))
    style.configure("Form.TLabel", foreground=MUTED, font=(UI, 8, "bold"))
    style.configure("TCheckbutton", background=BG, foreground=MUTED, indicatormargin=7,
                    font=(UI, 9), indicatorbackground=PANEL, indicatorforeground=ACCENT,
                    indicatorrelief="flat", bordercolor=BORDER, lightcolor=BORDER,
                    darkcolor=BORDER, upperbordercolor=BORDER, lowerbordercolor=BORDER)
    style.map("TCheckbutton",
              background=[("active", PANEL)],
              foreground=[("active", TEXT), ("selected", TEXT)],
              indicatorbackground=[("selected", PANEL), ("active", PANEL_HI)],
              indicatorforeground=[("selected", ACCENT)])
    for name in ("TEntry", "TCombobox"):
        style.configure(name, fieldbackground=PANEL, background=PANEL,
                        foreground=TEXT, insertcolor=TEXT, bordercolor=BORDER,
                        lightcolor=BORDER, darkcolor=BORDER, arrowcolor=MUTED,
                        selectbackground=PANEL, selectforeground=TEXT,
                        padding=(8, 5))
        style.map(name, fieldbackground=[("readonly", PANEL), ("disabled", BG)],
                  foreground=[("readonly", TEXT), ("disabled", DIM)],
                  selectbackground=[("readonly", PANEL), ("focus", PANEL)],
                  selectforeground=[("readonly", TEXT)],
                  background=[("active", PANEL_HI)], bordercolor=[("focus", BORDER_HI)])
    style.configure("Treeview", background=PANEL, fieldbackground=PANEL, foreground=TEXT,
                    rowheight=28, borderwidth=0, font=(UI, 9))
    style.configure("Treeview.Heading", background=BG, foreground=DIM, borderwidth=0,
                    lightcolor=BG, darkcolor=BG, font=(UI, 8, "bold"))
    style.map("Treeview", background=[("selected", "#232A52")],
              foreground=[("selected", TEXT)])
    style.configure("Vertical.TScrollbar", background=BORDER, troughcolor=BG,
                    bordercolor=BG, arrowcolor=MUTED, arrowsize=12)
    # 无原生箭头的 Combobox：箭头由 HUD 自己用图案图标绘制。
    style.layout("Hud.TCombobox", [
        ("Combobox.field", {"sticky": "nswe", "children": [
            ("Combobox.padding", {"sticky": "nswe", "children": [
                ("Combobox.textarea", {"sticky": "nswe"}),
            ]}),
        ]}),
    ])
    style.configure("Hud.TCombobox", fieldbackground=PANEL, background=PANEL,
                    foreground=TEXT, insertcolor=TEXT, bordercolor=BORDER,
                    lightcolor=BORDER, darkcolor=BORDER, padding=(8, 5, 28, 5),
                    selectbackground=PANEL, selectforeground=TEXT)
    style.map("Hud.TCombobox",
              fieldbackground=[("readonly", PANEL), ("disabled", BG)],
              foreground=[("readonly", TEXT), ("disabled", DIM)],
              selectbackground=[("readonly", PANEL), ("focus", PANEL)],
              selectforeground=[("readonly", TEXT)],
              bordercolor=[("focus", BORDER_HI)])
    window.option_add("*TCombobox*Listbox.background", PANEL)
    window.option_add("*TCombobox*Listbox.foreground", TEXT)
    window.option_add("*TCombobox*Listbox.selectBackground", "#232A52")
    window.option_add("*TCombobox*Listbox.selectForeground", TEXT)


# ---------------------------------------------------------------- 基础绘制

def rounded_surface(canvas, width, height, radius, color, edge, **options):
    return canvas.create_polygon(
        radius, 1, width - radius, 1, width, 1, width, radius, width, height - 1,
        width - radius, height - 1, radius, height - 1, 1, height - 1, 1, radius, 1, 1,
        smooth=True, splinesteps=24, fill=color, outline=edge, **options,
    )


def chamfered_surface(canvas, width, height, cut, color, edge, **options):
    """切角矩形：用直线代替圆角，避免 Tk 圆角锯齿。"""
    w, h = width - 1, height - 1
    cut = max(1, min(cut, w // 2, h // 2))
    points = (
        cut, 1, w - cut, 1, w, cut, w, h - cut,
        w - cut, h, cut, h, 1, h - cut, 1, cut,
    )
    return canvas.create_polygon(*points, fill=color, outline=edge, **options)


class GradientRule(tk.Canvas):
    """标题下的一条渐隐发丝线，颜色随判定等级变化。"""

    def __init__(self, parent, color=ACCENT, height=2, fade=None):
        super().__init__(parent, height=height, borderwidth=0, highlightthickness=0,
                         bg=parent.cget("bg"))
        self.color = color
        self.fade = fade or parent.cget("bg")
        self.bind("<Configure>", self.redraw)

    def set_color(self, color):
        if color != self.color:
            self.color = color
            self.redraw()

    def redraw(self, _event=None):
        self.delete("all")
        width, height = self.winfo_width(), self.winfo_height()
        steps = 56
        for index in range(steps):
            start = index * width / steps
            end = (index + 1) * width / steps
            shade = mix(self.color, self.fade, (index / (steps - 1)) ** 0.75)
            self.create_rectangle(start, 0, end, height, fill=shade, width=0)


class SectionRule(tk.Frame):
    """章节规：强调刻线 + 中文小标题 + 发丝线 + 英文小字。"""

    def __init__(self, parent, title, hint="", *, bg=None, color=ACCENT):
        base = bg or parent.cget("bg")
        super().__init__(parent, bg=base)
        tick = tk.Canvas(self, width=3, height=10, bg=base, borderwidth=0, highlightthickness=0)
        paint_gradient(tick, 0, 0, 3, 10, vertical=True, stops=(color, ACCENT_2, ACCENT_3))
        tick.pack(side="left", pady=(1, 0))
        tk.Label(self, text=title, bg=base, fg=MUTED, font=(UI, 9, "bold")).pack(
            side="left", padx=(7, 0))
        if hint:
            tk.Label(self, text=hint, bg=base, fg=DIM, font=(UI, 7, "bold")).pack(
                side="right", pady=(1, 0))
        tk.Frame(self, bg=BORDER, height=1).pack(
            side="left", fill="x", expand=True, padx=(9, 9), pady=(3, 0))


class StatusChip(tk.Canvas):
    """标题栏右侧的判定胶囊。"""

    def __init__(self, parent, bg=BG):
        super().__init__(parent, height=28, bg=bg, borderwidth=0, highlightthickness=0)
        self.face = tkfont.Font(parent, font=(UI, 9, "bold"))
        self.color = ACCENT
        self.text = "…"
        self.bind("<Configure>", self.redraw)
        self.set_state(ACCENT, "…")

    def set_state(self, color, text):
        self.color, self.text = color, text
        self.configure(width=self.face.measure(text) + 38)
        self.redraw()

    def redraw(self, _event=None):
        self.delete("all")
        width, height = self.winfo_width() - 1, self.winfo_height() - 1
        if width < 8 or height < 8:
            return
        color = self.color
        rounded_surface(self, width, height, 10, mix(color, BG, 0.90),
                          mix(color, BG, 0.55))
        self.create_oval(10, height / 2 - 2.5, 15, height / 2 + 2.5,
                         fill=color, outline="")
        self.create_text(22, height / 2, text=self.text, anchor="w",
                         fill=TEXT, font=self.face)


class ModeChip(tk.Canvas):
    """标题栏里的代理模式胶囊：规则 / 全局 / 直连。"""

    def __init__(self, parent, bg=BG):
        super().__init__(parent, height=25, bg=bg, borderwidth=0, highlightthickness=0)
        self.face = tkfont.Font(parent, font=(UI, 8, "bold"))
        self.icon_face = tkfont.Font(parent, font=(ICON, 9, "bold"))
        self.text = "—"
        self.color = MUTED
        self.bind("<Configure>", self.redraw)
        self.set_state("—", MUTED)

    def set_state(self, text, color):
        self.text, self.color = text, color
        width = self.face.measure(text) + self.icon_face.measure("⇄") + 27
        self.configure(width=max(52, width))
        self.redraw()

    def redraw(self, _event=None):
        self.delete("all")
        width, height = self.winfo_width() - 1, self.winfo_height() - 1
        if width < 10 or height < 8:
            return
        rounded_surface(self, width, height, 10, mix(self.color, BG, 0.90),
                          mix(self.color, BG, 0.52))
        self.create_text(9, height / 2, text="⇄", anchor="w", fill=self.color,
                         font=self.icon_face)
        self.create_text(24, height / 2, text=self.text, anchor="w",
                         fill=mix(self.color, TEXT, 0.35), font=self.face)


class Card(tk.Canvas):
    def __init__(self, parent, inset=1, fill=None, edge=None, radius=11):
        super().__init__(parent, borderwidth=0, highlightthickness=0, bg=parent.cget("bg"), height=1)
        self.inset = inset
        self.fill = fill or PANEL
        self.edge = edge or BORDER
        self.radius_limit = radius
        self.content = tk.Frame(self, bg=self.fill)
        self.surface = self.create_window(inset, inset, anchor="nw", window=self.content)
        self.bind("<Configure>", self._draw)

    def fit(self, content_height):
        self.configure(height=content_height + 2 * self.inset)
        self.itemconfigure(self.surface, height=content_height)

    def _draw(self, event):
        self.delete("background")
        self.itemconfigure(self.surface, width=max(1, event.width - 2 * self.inset))
        radius = min(self.radius_limit, event.width // 2, event.height // 2)
        shape = rounded_surface(self, event.width - 1, event.height - 1, radius,
                                self.fill, self.edge, tags="background")
        self.tag_lower(shape)


class Pill(tk.Canvas):
    def __init__(self, parent, text, command, *, primary=False, state="normal", font=(UI, 9)):
        self.text = text
        self.command = command
        self.primary = primary
        self.state = state
        self.hot = False
        self.focused = False
        self.face = tkfont.Font(parent, font=font)
        super().__init__(parent, width=self.face.measure(text) + 26,
                         height=max(27, self.face.metrics("linespace") + 12),
                         highlightthickness=0, borderwidth=0, cursor="hand2",
                         bg=BG if isinstance(parent, ttk.Frame) else parent.cget("bg"),
                         takefocus=True)
        self.bind("<Configure>", self.redraw)
        self.bind("<Enter>", lambda _event: self._hover(True))
        self.bind("<Leave>", lambda _event: self._hover(False))
        self.bind("<FocusIn>", lambda _event: self._focus(True))
        self.bind("<FocusOut>", lambda _event: self._focus(False))
        self.bind("<ButtonRelease-1>", lambda event: self.invoke() if
                  0 <= event.x <= self.winfo_width() and 0 <= event.y <= self.winfo_height() else None)
        self.bind("<space>", lambda _event: self.invoke())
        self.bind("<Return>", lambda _event: self.invoke())

    def configure(self, cnf=None, **kwargs):
        text = kwargs.pop("text", None)
        state = kwargs.pop("state", None)
        if text is not None:
            self.text = text
            kwargs["width"] = self.face.measure(text) + 26
        if state is not None:
            self.state = state
            kwargs["takefocus"] = state != "disabled"
        result = super().configure(cnf, **kwargs)
        if text is not None or state is not None:
            self.redraw()
        return result

    config = configure

    def _hover(self, value):
        self.hot = value
        self.redraw()

    def _focus(self, value):
        self.focused = value
        self.redraw()

    def redraw(self, _event=None):
        self.delete("all")
        width, height = self.winfo_width() - 1, self.winfo_height() - 1
        if width < 4 or height < 4:
            return
        if self.state == "disabled":
            face, ink, edge = PANEL, DIM, BORDER
        elif self.primary:
            face = mix(ACCENT_SOFT, ACCENT, 0.16) if self.hot else ACCENT_SOFT
            ink, edge = ACCENT, ACCENT if self.hot or self.focused else ACCENT_DEEP
        else:
            face = PANEL_HI if self.hot else PANEL
            ink = TEXT
            edge = ACCENT if self.focused else (BORDER_HI if self.hot else BORDER)
        chamfered_surface(self, width, height, 4, face, edge)
        if self.hot and self.state != "disabled":
            paint_gradient(self, 8, height - 2, width - 8, height - 1, vertical=False,
                           brightness=0.85, fade=face)
        self.create_text(width / 2, height / 2, text=self.text, fill=ink, font=self.face)

    def invoke(self):
        if self.state != "disabled":
            return self.command()


class Tooltip:
    """悬停名称：渐变竖条 + 深色小卡，不抢焦点。"""

    def __init__(self, widget, text, delay=360):
        self.widget = widget
        self.text = text
        self.delay = delay
        self.top = None
        self.job = None
        widget.bind("<Enter>", self._enter, add="+")
        widget.bind("<Leave>", self._leave, add="+")
        widget.bind("<ButtonPress-1>", self._leave, add="+")
        widget.bind("<Destroy>", self._destroy, add="+")

    def _enter(self, _event=None):
        self._cancel()
        self.job = self.widget.after(self.delay, self.show)

    def _leave(self, _event=None):
        self._cancel()
        self.hide()

    def _cancel(self):
        if self.job is not None:
            try:
                self.widget.after_cancel(self.job)
            except tk.TclError:
                pass
            self.job = None

    def show(self):
        if self.top is not None or not self.widget.winfo_viewable():
            return
        text = self.text() if callable(self.text) else self.text
        if not text:
            return
        top = tk.Toplevel(self.widget)
        top.withdraw()
        top.overrideredirect(True)
        top.attributes("-topmost", True)
        top.configure(bg=BORDER_HI)
        shell = tk.Frame(top, bg=PANEL_HI)
        shell.pack(fill="both", expand=True, padx=1, pady=1)
        row = tk.Frame(shell, bg=PANEL_HI)
        row.pack(fill="x", padx=(9, 12), pady=6)
        tick = tk.Canvas(row, width=2, height=14, bg=PANEL_HI, borderwidth=0,
                         highlightthickness=0)
        paint_gradient(tick, 0, 0, 2, 14, vertical=True)
        tick.pack(side="left", pady=(1, 0))
        tk.Label(row, text=text, bg=PANEL_HI, fg=TEXT, font=(UI, 9),
                 justify="left", wraplength=420).pack(
            side="left", padx=(8, 0))
        top.update_idletasks()
        width, height = top.winfo_reqwidth(), top.winfo_reqheight()
        owner_x, owner_y = self.widget.winfo_rootx(), self.widget.winfo_rooty()
        owner_w, owner_h = self.widget.winfo_width(), self.widget.winfo_height()
        x = owner_x + owner_w // 2 - width // 2
        y = owner_y - height - 6
        bounds = monitor_bounds(owner_x + owner_w // 2, owner_y + owner_h // 2)
        if y < bounds[1] + 4:
            y = owner_y + owner_h + 6
        x, y = clamp_window(x, y, width, height, bounds)
        top.geometry(f"{width}x{height}")
        top.attributes("-alpha", 0.0)
        top.deiconify()
        top.update_idletasks()
        place_window(top, x, y, topmost=True)
        self.top = top
        self._fade(0)

    def _fade(self, step):
        if self.top is None or not self.top.winfo_exists():
            return
        alpha = min(0.97, (step + 1) / 6 * 0.97)
        try:
            self.top.attributes("-alpha", alpha)
        except tk.TclError:
            return
        if step < 5:
            self.top.after(14, lambda: self._fade(step + 1))

    def hide(self):
        top, self.top = self.top, None
        if top is not None and top.winfo_exists():
            top.destroy()

    def _destroy(self, _event=None):
        self._cancel()
        self.hide()


class CommandButton(tk.Canvas):
    """文字操作按钮，悬停时显示完整说明。"""

    def __init__(self, parent, text, command, *, icon="", primary=False,
                 icon_only=False, tooltip=None, state="normal", font=(UI, 9),
                 width=110, height=33, icon_size=13):
        self.text = text
        self.icon = icon
        self.command = command
        self.primary = primary
        self.icon_only = icon_only
        self.state = state
        self.hot = False
        self.focused = False
        self.pressed = False
        self.base = parent.cget("bg")
        self.face = tkfont.Font(parent, font=font)
        self.icon_face = tkfont.Font(parent, font=(ICON, icon_size, "bold"))
        super().__init__(parent, width=width, height=height, bg=self.base,
                         borderwidth=0, highlightthickness=0, takefocus=True, cursor="hand2")
        self.tooltip = Tooltip(self, tooltip or text)
        self.bind("<Configure>", self.redraw)
        self.bind("<Enter>", lambda _event: self._hover(True))
        self.bind("<Leave>", lambda _event: self._hover(False))
        self.bind("<FocusIn>", lambda _event: self._focus(True))
        self.bind("<FocusOut>", lambda _event: self._focus(False))
        self.bind("<ButtonPress-1>", self._press)
        self.bind("<ButtonRelease-1>", self._release)
        self.bind("<space>", lambda _event: self.invoke())
        self.bind("<Return>", lambda _event: self.invoke())

    def configure(self, cnf=None, **kwargs):
        state = kwargs.pop("state", None)
        if state is not None:
            self.state = state
            kwargs["takefocus"] = state != "disabled"
        result = super().configure(cnf, **kwargs)
        if state is not None:
            self.redraw()
        return result

    config = configure

    def _hover(self, value):
        self.hot = value
        self.redraw()

    def _focus(self, value):
        self.focused = value
        self.redraw()

    def _press(self, _event):
        self.pressed = True
        self.redraw()

    def _release(self, event):
        self.pressed = False
        inside = 0 <= event.x <= self.winfo_width() and 0 <= event.y <= self.winfo_height()
        self.redraw()
        if inside:
            self.invoke()

    def redraw(self, _event=None):
        self.delete("all")
        width, height = self.winfo_width() - 1, self.winfo_height() - 1
        if width < 8 or height < 8:
            return
        face = ACCENT_SOFT if self.primary else PANEL
        edge = face
        ink = ACCENT if self.primary else TEXT
        if self.state == "disabled":
            ink = DIM
        elif self.pressed or self.hot or self.focused:
            face, edge, ink = PANEL_HI, ACCENT_DEEP, ACCENT
        rounded_surface(self, width, height, 9, face, edge)
        label = getattr(self, "caption", self.text)
        self.create_text(width / 2, height / 2, text=self.icon if self.icon_only else label,
                         fill=ink, font=self.icon_face if self.icon_only else self.face)

    def invoke(self):
        if self.state != "disabled":
            return self.command()


class IconButton(tk.Canvas):
    """圆形小按钮：用于输入框内嵌的发送键。"""

    def __init__(self, parent, text, command, *, size=27, state="normal", tooltip=""):
        self.text = text
        self.command = command
        self.state = state
        self.hot = False
        self.pressed = False
        self.base = parent.cget("bg")
        self.face = tkfont.Font(parent, font=(ICON, 13, "bold"))
        super().__init__(parent, width=size, height=size, bg=self.base,
                         borderwidth=0, highlightthickness=0, cursor="hand2",
                         takefocus=False)
        self.tooltip = Tooltip(self, tooltip or text)
        self.bind("<Configure>", self.redraw)
        self.bind("<Enter>", lambda _event: self._hover(True))
        self.bind("<Leave>", lambda _event: self._hover(False))
        self.bind("<ButtonPress-1>", self._press)
        self.bind("<ButtonRelease-1>", self._release)

    def configure(self, cnf=None, **kwargs):
        state = kwargs.pop("state", None)
        if state is not None:
            self.state = state
        result = super().configure(cnf, **kwargs)
        if state is not None:
            self.redraw()
        return result

    config = configure

    def _hover(self, value):
        self.hot = value
        self.redraw()

    def _press(self, _event):
        self.pressed = True
        self.redraw()

    def _release(self, event):
        self.pressed = False
        self.redraw()
        if 0 <= event.x <= self.winfo_width() and 0 <= event.y <= self.winfo_height():
            self.invoke()

    def redraw(self, _event=None):
        self.delete("all")
        width, height = self.winfo_width(), self.winfo_height()
        if width < 8 or height < 8:
            return
        if self.state == "disabled":
            ink = DIM
        elif self.pressed:
            ink = mix(ACCENT, TEXT, 0.45)
        elif self.hot:
            ink = TEXT
        else:
            ink = ACCENT
        self.create_text(width / 2, height / 2, text=self.text,
                         fill=ink, font=self.face)

    def invoke(self):
        if self.state != "disabled":
            return self.command()


class ThinScrollbar(tk.Canvas):
    """细长流光滚动条：1px 轨道 + 4px 渐变滑块。"""

    def __init__(self, parent, command, width=10):
        super().__init__(parent, width=width, height=1, bg=parent.cget("bg"),
                         borderwidth=0, highlightthickness=0, cursor="hand2")
        self.command = command
        self.first, self.last = 0.0, 1.0
        self.hot = False
        self.dragging = False
        self.bind("<Configure>", lambda _event: self.redraw())
        self.bind("<Enter>", lambda _event: self._hover(True))
        self.bind("<Leave>", lambda _event: self._hover(False))
        self.bind("<Button-1>", self._press)
        self.bind("<B1-Motion>", self._jump)
        self.bind("<ButtonRelease-1>", self._release)

    def _hover(self, value):
        self.hot = value
        self.redraw()

    def _press(self, event):
        self.dragging = True
        self._jump(event)

    def _release(self, _event):
        self.dragging = False
        self.redraw()

    def set(self, first, last):
        self.first, self.last = float(first), float(last)
        self.redraw()

    def redraw(self):
        self.delete("all")
        width, height = self.winfo_width(), self.winfo_height()
        if width < 4 or height < 12:
            return
        bar = width - 3
        self.create_line(bar, 2, bar, height - 2, fill=BORDER, width=1)
        if self.last - self.first >= 0.999:
            return
        start = 2 + self.first * (height - 4)
        end = max(start + 18, 2 + self.last * (height - 4))
        end = min(end, height - 2)
        active = self.hot or self.dragging
        span = max(1, end - start)
        for y in range(int(start), int(end)):
            color = ramp((y - start) / span)
            if not active:
                color = mix(color, PANEL, 0.35)
            self.create_rectangle(bar - 2, y, bar + 2, y + 1,
                                  fill=color, outline="")
        if active:
            self.create_line(bar, start, bar, end, fill=mix(ACCENT, "#FFFFFF", 0.25),
                             width=4, capstyle="round")

    def _jump(self, event):
        height = max(1, self.winfo_height())
        span = min(1.0, max(0.05, self.last - self.first))
        fraction = max(0.0, min(1.0 - span, event.y / height - span / 2))
        self.command("moveto", fraction)


class Notice:
    """轻提示：挂在浮窗下方，3.6 秒后自动消失，不抢焦点。"""

    def __init__(self, widget):
        self.widget = widget
        self.top = None

    def show(self, text, level="info"):
        self.close()
        color = {"ok": OK, "info": ACCENT, "warn": WARN, "bad": BAD}.get(level, ACCENT)
        top = tk.Toplevel(self.widget)
        top.withdraw()
        top.overrideredirect(True)
        top.attributes("-topmost", True)
        top.configure(bg=BORDER_HI)
        shell = tk.Frame(top, bg=PANEL)
        shell.pack(fill="both", expand=True, padx=1, pady=1)
        row = tk.Frame(shell, bg=PANEL)
        row.pack(fill="x", padx=(8, 13), pady=8)
        tick = tk.Canvas(row, width=2, height=16, bg=PANEL, borderwidth=0,
                         highlightthickness=0)
        paint_gradient(tick, 0, 0, 2, 16, vertical=True)
        tick.pack(side="left", pady=(1, 0))
        dot = tk.Canvas(row, width=8, height=8, bg=PANEL, borderwidth=0, highlightthickness=0)
        dot.pack(side="left", padx=(8, 0), pady=(2, 0))
        dot.create_oval(1, 1, 7, 7, fill=color, outline="")
        tk.Label(row, text=text, bg=PANEL, fg=TEXT, font=(UI, 9), anchor="w",
                 justify="left", wraplength=420).pack(side="left", padx=(8, 0))
        top.update_idletasks()
        width, height = top.winfo_reqwidth(), top.winfo_reqheight()
        try:
            owner = window_rect(self.widget.winfo_toplevel())
            x = owner[0] + (owner[2] - owner[0] - width) // 2
            y = owner[3] + 8
            bounds = monitor_bounds(x, y)
            if y + height > bounds[3] - 4:
                y = owner[1] - height - 8
            x, y = clamp_window(x, y, width, height, bounds)
            top.geometry(f"{width}x{height}")
            top.attributes("-alpha", 0.0)
            top.deiconify()
            top.update_idletasks()
            place_window(top, x, y, topmost=True)
            round_window(top, 10)
        except OSError:
            top.destroy()
            return
        top.bind("<Button-1>", lambda _event: self.close())
        self.top = top
        self._fade(0)
        top.after(3600, self.close)

    def _fade(self, step):
        if self.top is None or not self.top.winfo_exists():
            return
        try:
            self.top.attributes("-alpha", min(0.97, (step + 1) / 6 * 0.97))
        except tk.TclError:
            return
        if step < 5:
            self.top.after(14, lambda: self._fade(step + 1))

    def close(self):
        top, self.top = self.top, None
        if top is not None and top.winfo_exists():
            top.destroy()


class EdgeTab(tk.Toplevel):
    """贴边收起后的信号呼吸灯：正常粉蓝紫，预警/异常显示信号色。"""

    def __init__(self, parent, width, height, *, vertical=True, stops=None, command=None):
        super().__init__(parent)
        self.withdraw()
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.configure(bg=BG)
        self.width, self.height, self.vertical = width, height, vertical
        self.stops = stops or (ACCENT_2, ACCENT, ACCENT_3)
        self.canvas = tk.Canvas(self, width=width, height=height, bg=BG,
                                borderwidth=0, highlightthickness=0)
        self.canvas.pack()
        self.phase = 0.0
        self.job = None
        self.canvas.bind("<Button-1>", lambda _event: command() if command else None)
        self.bind("<Button-1>", lambda _event: command() if command else None)
        self.bind("<Destroy>", self._stop, add="+")
        self.paint()
        self._animate()

    def set_stops(self, stops):
        self.stops = stops
        self.paint()

    def paint(self):
        self.canvas.delete("all")
        length = self.height if self.vertical else self.width
        span = self.width if self.vertical else self.height
        breath = 0.55 + 0.45 * (0.5 + 0.5 * math.sin(2 * math.pi * self.phase))
        for offset in range(length):
            t = (offset / max(1, length - 1) + self.phase * 0.35) % 1.0
            base = ramp(t, self.stops)
            halo = mix(BG, base, 0.18 + 0.30 * breath)
            core = mix(BG, base, 0.55 + 0.42 * breath)
            shine = mix(base, "#FFFFFF", 0.18 * breath)
            if self.vertical:
                self.canvas.create_line(0, offset, span, offset, fill=halo)
                self.canvas.create_line(span / 2 - 2, offset, span / 2 + 2, offset, fill=core)
                self.canvas.create_line(span / 2 - 1, offset, span / 2 + 1, offset, fill=shine)
            else:
                self.canvas.create_line(offset, 0, offset, span, fill=halo)
                self.canvas.create_line(offset, span / 2 - 2, offset, span / 2 + 2, fill=core)
                self.canvas.create_line(offset, span / 2 - 1, offset, span / 2 + 1, fill=shine)

    def _animate(self):
        try:
            if not self.winfo_exists():
                return
            self.phase = (self.phase + 0.014) % 1.0
            self.paint()
            self.job = self.after(80, self._animate)
        except tk.TclError:
            self.job = None

    def _stop(self, _event=None):
        if self.job is not None:
            try:
                self.after_cancel(self.job)
            except tk.TclError:
                pass
            self.job = None


def dialog(parent, title):
    window = tk.Toplevel(parent)
    window.withdraw()
    window.title(title)
    window.overrideredirect(True)
    window.configure(bg=BORDER)
    window.attributes("-topmost", True)

    shell = tk.Frame(window, bg=BG)
    shell.pack(fill="both", expand=True, padx=1, pady=1)
    header = tk.Frame(shell, bg=BG, cursor="fleur")
    header.pack(fill="x", padx=18, pady=(13, 10))
    tick = tk.Canvas(header, width=3, height=16, bg=BG, borderwidth=0, highlightthickness=0)
    paint_gradient(tick, 0, 0, 3, 16, vertical=True)
    tick.pack(side="left", pady=(1, 0))
    heading = tk.Label(header, text=title, bg=BG, fg=TEXT, font=(UI, 12, "bold"),
                       cursor="fleur")
    heading.pack(side="left", padx=(9, 0))
    Pill(header, "关闭", window.destroy).pack(side="right")
    GradientRule(shell, color=ACCENT, height=1).pack(fill="x", padx=18)
    body = ttk.Frame(shell, padding=(18, 13, 18, 18))
    body.pack(fill="both", expand=True)
    anchor = None

    def press(event):
        nonlocal anchor
        x, y, _, _ = window_rect(window)
        anchor = (event.x_root - x, event.y_root - y)

    def move(event):
        if anchor is not None:
            place_window(window, event.x_root - anchor[0], event.y_root - anchor[1])

    def finish(event):
        nonlocal anchor
        if anchor is None:
            return
        x, y, right, bottom = window_rect(window)
        place_window(window, *clamp_window(
            x, y, right - x, bottom - y, monitor_bounds(event.x_root, event.y_root),
        ))
        anchor = None

    for handle in (header, heading):
        handle.bind("<ButtonPress-1>", press)
        handle.bind("<B1-Motion>", move)
        handle.bind("<ButtonRelease-1>", finish)

    def show():
        if not window.winfo_exists():
            return
        window.update_idletasks()
        width, height = window.winfo_reqwidth(), window.winfo_reqheight()
        owner_left, owner_top, owner_right, owner_bottom = window_rect(parent.winfo_toplevel())
        x, y = (owner_left + owner_right - width) // 2, (owner_top + owner_bottom - height) // 2
        bounds = monitor_bounds((owner_left + owner_right) // 2, (owner_top + owner_bottom) // 2)
        window.geometry(f"{width}x{height}")
        window.deiconify()
        window.update_idletasks()
        place_window(window, *clamp_window(x, y, width, height, bounds), topmost=True)
        round_window(window, 14)
        window.focus_force()

    window.bind("<Configure>", lambda event: round_window(window, 14) if event.widget == window else None)
    window.bind("<Escape>", lambda _event: window.destroy())
    window.after(0, show)
    return window, body
