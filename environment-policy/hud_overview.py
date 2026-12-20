"""Compact overview, with a static illustration and two independent live traces."""
from pathlib import Path
import time
import tkinter as tk
from tkinter import font as tkfont

from .hud_style import (BG, ACCENT, ACCENT_3, BORDER, DIM, MUTED, PANEL, PANEL_HI, TEXT,
                        UI, OK, WARN, BAD, Tooltip, mix, rounded_surface)
from .obs.rules import protection_issue
from .obs.sampler import fmt_bps


def clipped(face, text, width):
    if face.measure(text) <= width:
        return text
    text = text[:96]
    while text and face.measure(text + "…") > width:
        text = text[:-1]
    return text + "…"


class Overview(tk.Frame):
    def __init__(self, parent, hud):
        super().__init__(parent, bg=BG)
        self.hud = hud
        self.art = tk.PhotoImage(file=str(Path(__file__).with_name("orbit.png")))
        self.hero = tk.Canvas(self, bg=BG, width=1, height=148, highlightthickness=0, cursor="fleur")
        self.hero.pack(fill="x")
        self.stats = tk.Canvas(self, bg=BG, height=82, width=1, highlightthickness=0, cursor="fleur")
        self.stats.pack(fill="x")
        self.history = []
        self.last = None
        self.title = tkfont.Font(self, family="Segoe UI", size=20, weight="bold")
        self.waiting = tkfont.Font(self, family=UI, size=14, weight="bold")
        self.node = tkfont.Font(self, family=UI, size=9)
        self.number = tkfont.Font(self, family="Segoe UI", size=13, weight="bold")
        self.metric = tkfont.Font(self, family=UI, size=9)
        self._tag = None
        self._hint = ""
        Tooltip(self.hero, lambda: self._hint)
        Tooltip(self.stats, lambda: "下载和上传为字节每秒。曲线分别按最近 40 个样本缩放。\n延迟优先取内核节点测量，无法取得时使用 TCP 参考值。")

    def update_sample(self, snap):
        values = snap.get("intl") or {}
        if snap.get("ts") != self.last:
            self.last = snap.get("ts")
            if self.last and values.get("client_ok"):
                self.history = [*self.history[-39:], (values.get("down_bps"), values.get("up_bps"))]
            else:
                self.history.clear()
        if not self.winfo_ismapped():
            self._tag = None
            return
        ext = snap.get("ext") or {}
        status = self.hud.environment.protection
        issue = protection_issue(status)
        too_old = not 0 <= time.time() - (ext.get("ts") or 0) <= values.get("_ttl", 120)
        w = self.hero.winfo_width()
        key = (self.last, w, issue.code if issue else None, too_old)
        if w < 40 or key == self._tag:
            return
        self._tag = key
        c = self.hero
        c.delete("all")
        c.create_image(w+10, 0, image=self.art, anchor="ne")
        status_color = WARN if issue else OK
        if issue and issue.level == "bad":
            status_color = BAD
        c.create_oval(4, 23, 11, 30, fill=status_color, outline="")
        summary = "Chrome 配置就绪" if not issue else {
            "policy": "Chrome 策略未接入", "bridge": "转发离线", "route": "路由异常"
        }.get(issue.code, "等待保护检查")
        c.create_text(19, 26, text=summary, font=(UI, 9, "bold"), fill=status_color, anchor="w")
        ip = ext.get("ip") if ext.get("probe_ok") and not too_old else None
        address = ip or ("观测已过期" if ext and too_old else "等待出口检测")
        face = self.title if ip else self.waiting
        c.create_text(2, 59, font=face, anchor="w", fill=TEXT,
                      text=clipped(face, address, w-179))
        geo = "  ·  ".join(filter(None, [ext.get("cc"), ext.get("city")])) if ip else ""
        c.create_text(4, 92, font=self.metric, anchor="w", fill=MUTED,
                      text=clipped(self.metric, "主机出口" + ("   /   " + geo if geo else ""), w-176))
        node = values.get("node") or "暂未取得节点"
        mode = {"rule":"规则", "global":"全局", "direct":"直连"}.get(values.get("mode"), "未知")
        c.create_text(4, 122, font=(UI, 9, "bold"), anchor="w", fill=ACCENT, text=mode)
        c.create_text(48, 122, font=self.node, anchor="w", fill=TEXT,
                      text=clipped(self.node, node, w-213))
        self._hint = (f"主机出口  {address}\n节点  {node}\n" +
                      (issue.msg if issue else "策略和端口已核对，实际 Chrome 出口请在详情页检测。"))
        self.draw_stats(snap)

    def draw_stats(self, snap):
        c = self.stats
        w = c.winfo_width() - 1
        c.delete("all")
        rounded_surface(c, w, 81, 15, PANEL, PANEL)
        down, up = self.history[-1] if self.history else (None, None)
        data = (("↓  下载", fmt_bps(down), ACCENT_3), ("↑  上传", fmt_bps(up), ACCENT),
                ("延迟", f"{snap['latency']} ms" if snap.get("latency") is not None else "—", MUTED))
        for i, (label, value, ink) in enumerate(data):
            left, right = w * (0, .365, .73)[i], w * (.365, .73, 1)[i]
            if i:
                c.create_line(left, 17, left, 64, fill=BORDER)
            x = left + 15
            c.create_text(x, 20, text=label, font=self.metric, fill=ink, anchor="w")
            number, _, unit = value.partition(" ")
            c.create_text(x, 46, text=number if number != "-" else "—", font=self.number, fill=TEXT, anchor="w")
            c.create_text(x+self.number.measure(number)+6, 48, text=unit, font=("Segoe UI", 9),
                          fill=MUTED, anchor="w")
            if i == 2:
                c.create_text(x, 66, text="最近测量", font=(UI, 8), fill=DIM, anchor="w")
            else:
                points = [p[i] or 0 for p in self.history]
                if len(points) < 2:
                    continue
                peak = max(max(points), 1)
                coords = [(x+j*(right-x-16)/(len(points)-1), 70-11*v/peak) for j,v in enumerate(points)]
                c.create_polygon([(x,71), *coords, (right-16,71)], fill=mix(PANEL,ink,.15))
                c.create_line(coords, fill=ink, width=1.4, smooth=True, splinesteps=5)
