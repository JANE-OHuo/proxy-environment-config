"""Keep the observation database up to date when the HUD is closed."""
import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import sys
import threading
import logging
from logging.handlers import RotatingFileHandler
import subprocess


root = Path(__file__).resolve().parent
sys.path.insert(0, str(root / "src"))
from agent.config import DATA_DIR, _ensure_dirs, load_settings
from agent.obs.sampler import Sampler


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
    if level in ("bad", "leak") or code == "recovered":
        subprocess.Popen([sys.executable, "-B", __file__, "--notice", level, message],
                         creationflags=subprocess.CREATE_NO_WINDOW, close_fds=True)


def main():
    mutex = kernel.CreateMutexW(None, False, "Local\\ClashEnvironmentMonitor")
    if not mutex:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        if ctypes.get_last_error() == 183:
            return
        _ensure_dirs()
        pid_file = DATA_DIR / "daemon.pid"
        try:
            pid = int(pid_file.read_text(encoding="ascii"))
        except (FileNotFoundError, ValueError):
            pid = 0
        if pid:
            process = kernel.OpenProcess(0x100000, False, pid)
            if process:
                try:
                    if kernel.WaitForSingleObject(process, 0) == 258:
                        return
                finally:
                    kernel.CloseHandle(process)
        pid_file.write_text(str(os.getpid()), encoding="ascii")
        logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(message)s",
                            handlers=[RotatingFileHandler(DATA_DIR / "logs/monitor.log",
                                      maxBytes=65536, backupCount=1, encoding="utf-8")])
        Sampler(load_settings(), on_event=notify).start()
        threading.Event().wait()
    finally:
        kernel.CloseHandle(mutex)


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "--notice":
        popup(*sys.argv[2:])
    else:
        main()
