"""Keep the observation database up to date when the HUD is closed."""
import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import sys
import time
import threading
from collections import deque
import logging
from logging.handlers import RotatingFileHandler
import subprocess


root = Path(__file__).resolve().parent
sys.path.insert(0, str(root / "src"))
from agent.config import DATA_DIR, _ensure_dirs, load_settings
from agent.obs.sampler import Sampler
from agent.obs.rules import protection_issue


kernel = ctypes.WinDLL("kernel32", use_last_error=True)
kernel.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
kernel.CreateMutexW.restype = wintypes.HANDLE
kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel.OpenProcess.restype = wintypes.HANDLE
kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
kernel.CloseHandle.argtypes = [wintypes.HANDLE]


def popup(level, text):
    import tkinter as tk
    from agent.hud_style import PANEL, TEXT, UI, BAD, OK, monitor_bounds, round_window
    window = tk.Tk()
    window.overrideredirect(True)
    window.attributes("-topmost", True)
    window.configure(bg=PANEL, padx=18, pady=14)
    tk.Label(window, text="观测已恢复" if level == "ok" else "网络观测异常",
             font=(UI, 10, "bold"), bg=PANEL, fg=OK if level == "ok" else BAD).pack(anchor="w")
    tk.Label(window, text=text, font=(UI, 10), bg=PANEL, fg=TEXT,
             wraplength=320, justify="left").pack(anchor="w", pady=(5, 0))
    window.update_idletasks()
    _, _, right, bottom = monitor_bounds(0, 0)
    window.geometry(f"+{right-window.winfo_width()-24}+{bottom-window.winfo_height()-24}")
    round_window(window)
    window.bind("<Button-1>", lambda _: window.destroy())
    window.after(7000, window.destroy)
    window.mainloop()


def notify(level, code, message):
    if level in ("bad", "leak") or code in {"recovered", "bridge_restored"}:
        subprocess.Popen([sys.executable, "-B", __file__, "--notice", level, message],
                         creationflags=subprocess.CREATE_NO_WINDOW, close_fds=True)


class Protection:
    """Independent of slow host sampling, the HUD, model discovery and SQLite."""
    def __init__(self, check, emit):
        self.check, self.emit = check, emit
        self.latest = None
        self.issue = None
        self.good = 0
        self.expected = False
        self.since = time.monotonic()
        self.expected_ready = False

    def poll(self):
        try:
            status = self.check()
        except Exception as exc:
            logging.warning("Protection check: %s", type(exc).__name__)
            status = {"relay": False, "ready": False, "protected": False, "chrome_policy": False}
        self.expected |= bool(status.get("chrome_policy") or status.get("policy_expected"))
        self.latest = dict(status, policy_expected=self.expected, checked_at=time.time())
        problem = protection_issue(self.latest)
        if problem:
            self.good = 0
            if problem.level == "bad" and self.issue != problem.code and (self.expected_ready or time.monotonic()-self.since >= 15):
                self.emit(problem.level, problem.code, problem.msg)
                self.issue = problem.code
        else:
            self.expected_ready = True
            if not self.issue:
                return
            self.good += 1
            if self.good >= 2:
                self.emit("ok", "bridge_restored", "Chrome 策略、规则与端口已重新就绪")
                self.issue = None

    def read(self):
        if self.latest and 0 <= time.time() - self.latest["checked_at"] <= 15:
            return self.latest

    def run(self):
        while True:
            try:
                self.poll()
            except Exception as exc:
                logging.warning("Protection notification: %s", type(exc).__name__)
            time.sleep(5)


def worker(parent_pid):
    parent = kernel.OpenProcess(0x100000, False, parent_pid)
    if not parent:
        return 0
    try:
        sys.path.insert(1, str(Path(os.environ["LOCALAPPDATA"]) / "ClashEnvironment"))
        import desktop_backend
        guard = Protection(desktop_backend.snapshot, notify)
        threading.Thread(target=guard.run, daemon=True).start()
        sampler = Sampler(load_settings(), on_event=notify, protection=guard.read).start()
        while kernel.WaitForSingleObject(parent, 1000) == 258:
            if sampler.stalled():
                logging.error("Sampling stalled")
                return 2
        return 0
    finally:
        kernel.CloseHandle(parent)


def supervise(spawn, emit, clock=time.monotonic, sleep=time.sleep):
    failures = deque()
    while True:
        try:
            child = spawn()
            result = child.wait()
        except OSError as exc:
            logging.error("Monitor start: %s", type(exc).__name__)
            result = -1
        if result == 0:
            return
        now = clock()
        while failures and now - failures[0] > 600:
            failures.popleft()
        if len(failures) >= 3:
            logging.error("Monitor restart limit reached")
            emit("bad", "offline", "监控反复退出，已暂停重试。请查看监控日志。")
            return
        failures.append(now)
        logging.warning("Worker exit %d, retry %d", result, len(failures))
        sleep((2, 5, 15)[len(failures)-1])


def main():
    mutex = kernel.CreateMutexW(None, False, "Local\\ClashEnvironmentMonitor")
    if not mutex:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        if ctypes.get_last_error() == 183:
            return
        (DATA_DIR / "daemon.pid").write_text(str(os.getpid()), encoding="ascii")
        supervise(lambda: subprocess.Popen([sys.executable, "-B", __file__, "--worker", str(os.getpid())],
                                            cwd=root, close_fds=True), notify)
    finally:
        kernel.CloseHandle(mutex)


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "--notice":
        popup(*sys.argv[2:])
    else:
        _ensure_dirs()
        logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(message)s",
                            handlers=[RotatingFileHandler(DATA_DIR / "logs/monitor.log",
                                      maxBytes=65536, backupCount=1, encoding="utf-8")])
        if len(sys.argv) == 3 and sys.argv[1] == "--worker":
            try:
                sys.exit(worker(int(sys.argv[2])))
            except Exception as error:
                logging.error("Worker unavailable: %s", type(error).__name__)
                sys.exit(1)
        else:
            main()
