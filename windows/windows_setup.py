"""Install or update the Windows companion for an official Clash Verge installation."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import hashlib
import http.client
import json
import os
import re
import subprocess
import sys
import tkinter as tk
from tkinter import filedialog, messagebox
import winreg
import sqlite3
import time
import shutil


HERE = Path(__file__).resolve().parent
KIT = HERE / "environment-policy"
VENDOR = HERE / "vendor"
TITLE = "Clash 代理环境套件"
POWERSHELL = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
sys.path.insert(0, str(KIT))


def load_script(name):
    spec = spec_from_file_location(name, KIT / (name + ".py"))
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def uninstall_paths():
    key_name = r"Software\Microsoft\Windows\CurrentVersion\Uninstall"
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            try:
                with winreg.OpenKey(root, key_name, 0, winreg.KEY_READ | view) as key:
                    for index in range(winreg.QueryInfoKey(key)[0]):
                        try:
                            with winreg.OpenKey(key, winreg.EnumKey(key, index)) as item:
                                name = winreg.QueryValueEx(item, "DisplayName")[0]
                                if name.lower().startswith("clash verge"):
                                    location = winreg.QueryValueEx(item, "InstallLocation")[0]
                                    if location:
                                        yield Path(location) / "clash-verge.exe"
                        except OSError:
                            pass
            except OSError:
                pass


def read_path(file):
    try:
        value = file.read_text(encoding="utf-8").strip()
        return Path(value) if value else None
    except FileNotFoundError:
        return None


def find_verge(state):
    common = (Path(os.environ["LOCALAPPDATA"]) / "Programs", Path(os.environ["ProgramFiles"]))
    candidates = [read_path(state / "verge-exe.txt"), Path(r"D:\VPN\ClashVerge\clash-verge.exe")]
    candidates.extend(base / "Clash Verge/clash-verge.exe" for base in common)
    candidates.extend(uninstall_paths())
    return next((path for path in candidates if path and path.is_file()), None)


def select_verge(state, parent):
    have = find_verge(state)
    if have:
        return have
    install = messagebox.askyesnocancel(
        TITLE, "没有自动找到 Clash Verge。\n\n选「是」安装随包附带的官方版本，"
        "选「否」手动选择已有的 clash-verge.exe。", parent=parent,
    )
    if install is None:
        return None
    if install:
        asset = json.loads((HERE / "dependencies.json").read_text(encoding="utf-8"))["verge"]
        file = VENDOR / asset["installFile"]
        with file.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != asset["sha256"]:
                raise ValueError("官方 Verge 安装器的完整性校验失败。")
        subprocess.run([str(file)], check=True)
        have = find_verge(state)
        if have:
            return have
    name = filedialog.askopenfilename(
        parent=parent, title="选择 clash-verge.exe", filetypes=[("Clash Verge", "clash-verge.exe")],
    )
    return Path(name) if name else None


def select_agent(state, app):
    saved = read_path(state / "agent-root.txt")
    if saved:
        return saved
    settings = (app / "verge.yaml").read_text(encoding="utf-8-sig")
    script = re.search(r"(?m)^startup_script:[ \t]*([^\r\n]+)", settings)
    if script:
        batch = Path(script[1].strip().strip("\"'"))
        if batch.name.lower() == "verge-hud.bat" and batch.is_file():
            return batch.parent
    legacy = Path(r"D:\VPN\network-agent")
    if (legacy / "na-hud.pyw").is_file():
        return legacy
    return state / "agent"


def legacy_monitor(agent):
    startup = Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs/Startup"
    try:
        script = (startup / "network-agent-daemon.vbs").read_text(encoding="ascii")
    except (FileNotFoundError, UnicodeError):
        return None
    if str(agent / "src").casefold() not in script.casefold():
        return None
    if " -B -m agent daemon" not in script and str(agent / "na-monitor.pyw") not in script:
        raise ValueError("检测到自定义监控启动项，请保留原件并核对启动配置。")
    return startup / "network-agent-daemon.vbs"


def wait_for_verge(host, verge, parent, fresh):
    subprocess.Popen([str(verge)], cwd=verge.parent)
    while True:
        try:
            api = host.controller()
            api.mode()
            if fresh:
                host.selected_node(api)
            return api
        except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException):
            if not messagebox.askretrycancel(
                TITLE,
                "请在刚打开的 Verge 里导入并启用你的订阅，选一个能用的节点。\n\n"
                "在「设置」开启「外部控制器」，监听地址用 127.0.0.1:9097，"
                "API 密钥留在新电脑上。操作完点「重试」。",
                parent=parent,
            ):
                return None


SHORTCUTS = r"""
$ErrorActionPreference = 'Stop'
$shell = New-Object -ComObject WScript.Shell
$desktop = [Environment]::GetFolderPath('DesktopDirectory')
$startup = [Environment]::GetFolderPath('Startup')
$shortcut = $shell.CreateShortcut((Join-Path $desktop 'Clash Environment.lnk'))
$shortcut.TargetPath = $env:CLASH_SETUP_PYTHONW
$shortcut.Arguments = '-B "{0}\na-hud.pyw"' -f $env:CLASH_SETUP_AGENT
$shortcut.WorkingDirectory = $env:CLASH_SETUP_AGENT
$shortcut.Save()
$shortcut = $shell.CreateShortcut((Join-Path $startup 'Clash-Environment-Bridge.lnk'))
$shortcut.TargetPath = $env:CLASH_SETUP_PYTHONW
$shortcut.Arguments = ('-B "{0}\startup_recovery.py" "{1}" --agent "{2}"' -f `
    $env:CLASH_SETUP_STATE,$env:CLASH_SETUP_VERGE,$env:CLASH_SETUP_AGENT) + $env:CLASH_SETUP_LEGACY
$shortcut.WorkingDirectory = $env:CLASH_SETUP_STATE
$shortcut.Save()
"""

STOP_COMPANIONS = r"""
$ErrorActionPreference = 'Stop'
$scripts = @('na-hud.pyw','na-monitor.pyw') | ForEach-Object { Join-Path $env:CLASH_SETUP_AGENT $_ }
$parents = @()
foreach ($item in Get-CimInstance Win32_Process -Filter "Name='pythonw.exe'") {
    if ($env:CLASH_SETUP_LEGACY -and $item.ProcessId -eq $env:CLASH_SETUP_DAEMON_PID -and
        $item.CommandLine -match ' -B -m agent daemon\s*$') {
        $running = Get-Process -Id $item.ProcessId -ErrorAction Stop
        Stop-Process -InputObject $running
        if (!$running.WaitForExit(8000)) { throw 'Legacy monitor did not exit.' }
    }
    foreach ($script in $scripts) {
        $quoted = '"' + $script + '"'
        $command = ([string]$item.CommandLine).TrimEnd()
        if ($command.EndsWith($quoted, 'OrdinalIgnoreCase') -or
            $command.EndsWith(' ' + $script, 'OrdinalIgnoreCase')) {
            $running = Get-Process -Id $item.ProcessId -ErrorAction SilentlyContinue
            if ($running) {
                if ($script -eq $scripts[1]) { $parents += $item.ProcessId }
                Stop-Process -InputObject $running
                if (!$running.WaitForExit(8000)) { throw 'The running companion did not exit.' }
            }
        }
    }
}
# A worker owns the database write loop until it observes its parent's exit.
if ($parents.Count) {
    foreach ($item in Get-CimInstance Win32_Process -Filter "Name='pythonw.exe'") {
        if ($item.ParentProcessId -notin $parents) { continue }
        $pattern = '(?i)(?:^|\s)"?' + [regex]::Escape($scripts[1]) + '"?\s+--worker\s+' + $item.ParentProcessId + '\s*$'
        if ($item.CommandLine -match $pattern) {
            $worker = Get-Process -Id $item.ProcessId -ErrorAction SilentlyContinue
            if ($worker -and !$worker.WaitForExit(8000)) { throw 'The sampling worker did not exit.' }
        }
    }
}
"""


def install_companion(agent, state, verge, *, keep_shortcuts=False, release=None):
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    legacy = legacy_monitor(agent)
    pid_file = agent / "data/daemon.pid"
    pid = pid_file.read_text(encoding="ascii").strip() if legacy and pid_file.is_file() else None
    env = dict(os.environ, CLASH_SETUP_AGENT=str(agent), CLASH_SETUP_STATE=str(state),
               CLASH_SETUP_PYTHONW=str(pythonw), CLASH_SETUP_VERGE=str(verge),
               CLASH_SETUP_DAEMON_PID=str(pid) if pid else "0",
               CLASH_SETUP_LEGACY=" --skip-monitor" if legacy else "")
    shell = [str(POWERSHELL), "-NoProfile", "-NonInteractive", "-Command"]
    desktop = load_script("install-desktop")
    previous = desktop.current_release(agent, state)
    target = release or desktop.archive(agent, state, desktop.VERSION, bundled=True)
    desktop.resolve_release(agent, state, target)
    old_launcher = legacy.read_bytes() if legacy else None
    replacement = None
    if legacy:
        text = old_launcher.decode("ascii")
        replacement = text.replace(' -B -m agent daemon"', ' -B " & Chr(34) & "' +
                                   str(agent / "na-monitor.pyw") + '" & Chr(34)').encode("ascii")
    folder = None
    subprocess.run([*shell, STOP_COMPANIONS], env=env, check=True)
    try:
        folder = desktop.install(agent, state, target)
        if legacy and replacement != old_launcher:
            if not folder:
                from uuid import uuid4
                folder = state / "rollback" / uuid4().hex
                folder.mkdir(parents=True)
                (folder / "files.json").write_text("[]", encoding="utf-8")
            (folder / "previous-launcher.txt").write_bytes(old_launcher)
            (folder / "new-launcher.txt").write_bytes(replacement)
            desktop.replace_file(folder / "new-launcher.txt", legacy)
        start = time.time()
        monitor = subprocess.Popen([str(pythonw), "-B", str(agent / "na-monitor.pyw")], cwd=agent)
        wait_for_snapshot(agent, start, monitor)
        hud = subprocess.Popen([str(pythonw), "-B", str(agent / "na-hud.pyw")], cwd=agent)
        time.sleep(1.5)
        if hud.poll() is not None or monitor.poll() is not None:
            raise ValueError("新版浮窗未能启动。")
        (state / "verge-exe.txt").write_text(str(verge), encoding="utf-8")
        (state / "agent-root.txt").write_text(str(agent), encoding="utf-8")
        if not keep_shortcuts:
            subprocess.run([*shell, SHORTCUTS], env=env, check=True)
        for source, dest in desktop.resolve_release(agent, state, target):
            if desktop.digest(source) != desktop.digest(dest):
                raise ValueError("部署核验失败：" + dest.name)
        desktop.activate(state, target, previous)
    except Exception:
        subprocess.run([*shell, STOP_COMPANIONS], env=env, check=True)
        if folder:
            if legacy and (folder / "previous-launcher.txt").exists() and legacy.read_bytes() == replacement:
                desktop.replace_file(folder / "previous-launcher.txt", legacy)
            desktop.rollback(folder, agent, state)
        if legacy:
            subprocess.Popen(["wscript.exe", str(legacy)])
        elif (agent / "na-monitor.pyw").is_file():
            subprocess.Popen([str(pythonw), "-B", str(agent / "na-monitor.pyw")], cwd=agent)
        if (agent / "na-hud.pyw").is_file():
            subprocess.Popen([str(pythonw), "-B", str(agent / "na-hud.pyw")], cwd=agent)
        raise
    return folder


def wait_for_snapshot(agent, start, process):
    db = (agent / "data/observe.db").resolve().as_uri() + "?mode=ro"
    until = time.monotonic() + 35
    while process.poll() is None and time.monotonic() < until:
        try:
            conn = sqlite3.connect(db, uri=True, timeout=0.1)
            try:
                row = conn.execute("SELECT snapshot FROM monitor_live WHERE id=1").fetchone()
                if row and row[0] and json.loads(row[0]).get("ts", 0) >= start:
                    return
            finally:
                conn.close()
        except (sqlite3.Error, ValueError):
            pass
        time.sleep(0.4)
    raise ValueError("后台采样未能发布新数据。")


def deploy(parent):
    host = load_script("host-setup")
    recovery = load_script("startup_recovery")
    from browser_probe import chrome_path

    verge = select_verge(host.STATE, parent)
    if not verge:
        return
    host.CORE_EXE = verge.with_name("verge-mihomo.exe")
    if not host.CORE_EXE.is_file():
        raise ValueError("在所选 Verge 的安装目录找不到 verge-mihomo.exe。")
    os.environ["PATH"] = str(VENDOR / "node") + os.pathsep + os.environ["PATH"]
    fresh = not (host.STATE / "bundle/policy.json").is_file()
    api = wait_for_verge(host, verge, parent, fresh)
    if api is None:
        return
    if fresh:
        host.prepare()
    policy = host.data()
    ready = api.ready(policy["marker"])
    installed = host.STATE / "bundle/Script.js"
    if not ready and host.checksum(host.PROFILE) == host.checksum(installed):
        while not api.ready(policy["marker"]):
            if not messagebox.askretrycancel(
                TITLE, "策略文件已安装。请从托盘退出并重新打开 Clash Verge，再点「重试」。", parent=parent,
            ):
                return
        ready = True

    recovery.start_relay(host.STATE, host.CORE_HOME, policy["relay"], recover=ready)
    if ready:
        host.report()
    else:
        host.apply_stock()

    agent = select_agent(host.STATE, host.CORE_HOME)
    install_companion(agent, host.STATE, verge)
    chrome = load_script("chrome-policy")
    desired = chrome.settings()
    browser_status = "Chrome 代理策略已写入，本次未重新验证浏览器出口。"
    if chrome.read_policy(winreg.HKEY_CURRENT_USER, desired) != desired:
        browser_status = "以后再运行 Install.cmd，可以为普通 Chrome 启用保护。"
        if chrome_path().is_file() and messagebox.askyesno(
            TITLE, "是否启用普通 Chrome 的代理保护？\n\n"
            "启用后，Chrome 会使用这套本机转发。Windows 可能要求确认。", parent=parent,
        ):
            result = subprocess.run([sys.executable, "-B", str(host.STATE / "chrome-policy.py"), "enable"])
            if result.returncode:
                messagebox.showwarning(TITLE, "浮窗和转发已装好。Chrome 策略未通过验证，可查看窗口中的原因。", parent=parent)
                return
            browser_status = "Chrome 代理策略已通过验证。"
    messagebox.showinfo(TITLE, "部署完成。桌面上的 Clash Environment 会打开浮窗。\n\n"
                        + browser_status, parent=parent)


def switch_version(parent):
    from tkinter import simpledialog
    host = load_script("host-setup")
    state = host.STATE
    record = state / "current.json"
    if not record.is_file():
        raise ValueError("尚未建立本机版本记录。")
    meta = json.loads(record.read_text(encoding="utf-8"))
    names = sorted(p.name for p in (state / "versions").iterdir()
                   if p.is_dir() and (p / "release.json").is_file() and p.name != meta["active"])
    if not names:
        raise ValueError("没有其他本机程序版本。")
    options = "\n".join(f"{i+1}. {name}" for i, name in enumerate(names))
    index = simpledialog.askinteger(TITLE, f"当前版本 {meta['active']}\n选择要切换的版本编号：\n{options}",
                                    minvalue=1, maxvalue=len(names), parent=parent)
    if index is None:
        return
    agent, verge = read_path(state/"agent-root.txt"), find_verge(state)
    if not agent or not verge:
        raise ValueError("请先核对安装路径。")
    if messagebox.askokcancel(TITLE, "将重启监控与浮窗。保留用户数据，运行中转发器下次启动时切换。", parent=parent):
        install_companion(agent, state, verge, keep_shortcuts=True, release=names[index-1])
        messagebox.showinfo(TITLE, "程序版本已切换。", parent=parent)


def main():
    root = tk.Tk()
    root.withdraw()
    try:
        if "--versions" in sys.argv:
            switch_version(root)
            return 0
        if messagebox.askokcancel(TITLE, "安装或更新 Clash 代理环境套件。\n\n"
                                  "首次安装请准备自己的 Clash 订阅。", parent=root):
            deploy(root)
        return 0
    except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException, subprocess.SubprocessError) as error:
        messagebox.showerror(TITLE, f"部署暂未完成。\n\n{error}", parent=root)
        return 1
    finally:
        root.destroy()


if __name__ == "__main__":
    raise SystemExit(main())
