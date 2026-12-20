"""Exercise the desktop appearance and Windows coordinates with a local mock backend."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep, time


HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "monitor" / "src"))
from agent import config

for name in ("hud_style", "hud_environment", "hud_overview", "hud"):
    spec = spec_from_file_location("agent." + name, HERE / (name + ".py"))
    module = module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)

from agent.hud import Hud
from agent.hud_style import EdgeTab, clamp_window, window_rect
from agent import hud_environment


def mock_request(action, body):
    if action == "/chat":
        assert body["prompt"] == "fixture"
        return {"answer": "A visible test reply."}
    if action == "/whitelist":
        return {"entries": [("DOMAIN", "fixture.invalid")]}
    if action == "/leaks":
        return {"ts": time(), "dns": {"resolvers": [{"ip": "8.8.8.8", "geo": "United States", "country": "US"}],
                                 "expected": ["US"], "unexpected": False, "matched": True, "completed": 3},
                "webrtc": {"public_udp": ["8.8.4.4"], "complete": True, "errors": []}}
    return {"status": {"mode": "rule", "tun": True, "relay": True, "protected": True, "ready": True,
                       "chrome_policy": True},
            "models": {"local": {"local": True, "model": "test-model", "ready": True}}, "default": "local"}


def tick(root, seconds):
    end = monotonic() + seconds
    while monotonic() < end:
        root.update()
        sleep(0.015)


def verify(hud):
    root = hud.root
    pane = hud.environment
    tick(root, 0.25)
    assert not pane.chat.winfo_viewable()
    assert [button.text for button in pane.buttons] == [
        "打开 Verge", "检测出口", "检测 DNS 与 WebRTC UDP",
        "直连白名单", "模型设置", "刷新观测",
    ]
    assert (hud.grid.winfo_rooty() < pane.actions.winfo_rooty()
            < pane.status.winfo_rooty())
    assert len({button.winfo_rooty() for button in pane.buttons}) == 1
    assert pane.status.winfo_height() < 50
    assert hud.tabs["details"].winfo_viewable()
    hud.select("assistant")
    tick(root, .2)
    assert pane.chat.winfo_viewable()
    assert all(button.caption for button in pane.buttons)
    pane.model.selection_range(0, "end")
    pane._clear_model_selection()
    root.update()
    assert not pane.model.selection_present()
    pane._post_models()
    root.update()
    popdown = pane.model.tk.call("ttk::combobox::PopdownWindow", str(pane.model))
    assert pane.model.tk.call("winfo", "ismapped", popdown)
    pane.model.tk.call("ttk::combobox::Unpost", str(pane.model))
    hud.select("details")
    tick(root, .15)
    button = pane.buttons[1]
    button.tooltip.show()
    tick(root, 0.1)
    assert button.tooltip.top is not None and button.tooltip.top.winfo_viewable()
    button.tooltip.hide()
    pane.check_leaks()
    tick(root, 0.25)
    hud._render({"intl": {"node": "A representative long node label fills the value column."}})
    root.update_idletasks()
    assert hud.rows[4]["iv"].cget("text") == "就绪"
    assert hud.rows[5]["iv"].cget("text") == "已写入"
    assert "8.8.8.8" in hud._tip_text["DNS 检测"]
    assert "8.8.4.4" in hud._tip_text["WebRTC UDP"]
    node = hud.rows[1]["iv"]
    assert node.winfo_rootx() + node.winfo_width() <= window_rect(root)[2]
    hud.select("assistant")
    tick(root, .15)
    pane.prompt.insert(0, "fixture")
    pane.send()
    tick(root, 0.25)
    assert pane.answer.get("1.0", "end-1c") == "A visible test reply."
    assert pane.answer.winfo_height() == pane.answer.winfo_reqheight()
    assert pane.answer.dlineinfo("1.0")

    offline = mock_request("/status", {})
    offline["models"]["local"]["ready"] = False
    offline["models"]["remote"] = {"local": False, "model": "test-remote", "ready": True}
    pane._show_status(offline)
    assert pane.model.get() not in pane.models
    pane.send()
    assert "/chat" not in pane.pending
    pane._show_status(mock_request("/status", {}))
    assert pane.models[pane.model.get()] == "local"
    hud.select("home")
    root.update()
    assert not pane.chat.winfo_viewable()
    assert hud.overview.winfo_viewable() and not pane.actions.winfo_viewable()
    hud.select("details")
    tick(root, .15)
    pane._notify("精简模式下的操作反馈", "ok")
    tick(root, 0.1)
    assert pane.message.cget("text") == "精简模式下的操作反馈"
    hud.select("assistant")
    root.update()
    assert pane.answer.dlineinfo("1.0") and pane.answer.get("1.0", "end-1c") == "A visible test reply."
    redraw_jobs = [job for job in root.tk.call("after", "info")
                   if str(root.tk.call("after", "info", job)[0]).endswith("_refresh_tick")]
    assert len(redraw_jobs) == 1

    left, top, right, bottom = hud._bounds
    hud._apply(left + 150, top + 120)
    hud._popup(left + 165, top + 137)
    menu = hud._menu_win
    root.update()
    placed = clamp_window(left + 165, top + 137, menu.winfo_width(), menu.winfo_height(), hud._bounds)
    assert window_rect(menu)[:2] == placed, window_rect(menu)
    hud._close_menu()

    for open_dialog, attr in ((pane.open_model_settings, "settings_window"),
                              (pane.open_whitelist, "whitelist_window")):
        open_dialog()
        tick(root, 0.2)
        dialog = getattr(pane, attr)
        assert dialog.winfo_viewable() and dialog.overrideredirect()
        dx, dy, _, _ = window_rect(dialog)
        assert (dx, dy) != (left, top)
        dialog.destroy()

    target = hud.header
    assert hud.dock is None
    target.event_generate("<ButtonPress-1>", x=16, y=10, rootx=left + 166, rooty=top + 130)
    target.event_generate("<B1-Motion>", x=16, y=10, rootx=right - max(hud._w - 110, 16), rooty=top + 130)
    target.event_generate("<ButtonRelease-1>", x=16, y=10,
                          rootx=right - max(hud._w - 110, 16), rooty=top + 130)
    assert hud.dock == "right" and hud._x == right - hud._w, (hud.dock, hud._x)

    root.winfo_pointerxy = lambda: (left + 8, bottom - 8)
    hud._wake_until = 0
    tick(root, 1.1)
    assert hud.collapsed and isinstance(hud._tab, EdgeTab)
    tx, ty, tr, tb = window_rect(hud._tab)
    assert tr == right and ty > top and tb <= bottom, (tx, ty, tr, tb)
    root.winfo_pointerxy = lambda: ((tx + tr) // 2, (ty + tb) // 2)
    tick(root, 0.3)
    assert not hud.collapsed and pane.answer.dlineinfo("1.0")


if __name__ == "__main__":
    hud_environment._request = mock_request
    with TemporaryDirectory() as folder:
        config.LOG_DIR = Path(folder)
        config.STATE_FILE = Path(folder) / "state.json"
        hud = Hud(None, detailed=True)
        try:
            verify(hud)
        finally:
            hud.close()
    print("Rendered reply, layout order, compact controls, view modes, menu placement, "
          "frameless dialogs, drag, and edge-tab recovery verified.")
