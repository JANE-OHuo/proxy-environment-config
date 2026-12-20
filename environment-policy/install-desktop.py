"""Install the desktop companion while retaining local model and observation data."""
import argparse
import os
from pathlib import Path
import shutil
import hashlib
import json
import tempfile
from uuid import uuid4


HERE = Path(__file__).resolve().parent


def managed_files(agent, state):
    shipped = HERE / "monitor" / "src" / "agent"
    for module in sorted(shipped.rglob("*.py")):
        rel = module.relative_to(shipped)
        target = agent / "src" / "agent" / rel
        yield module, target
    for name in ("hud.py", "hud_environment.py", "hud_style.py", "hud_overview.py", "orbit.png", "core_http.py"):
        yield HERE / name, agent / "src" / "agent" / name
    for name in ("core_http.py", "desktop_backend.py", "desktop_models.py", "browser_probe.py", "chrome-policy.py",
                 "global_whitelist.py", "startup_recovery.py", "chrome-bridge.py", "host-setup.py"):
        yield HERE / name, state / name
    for name in ("na-hud.pyw", "na-monitor.pyw", "verge-hud.bat"):
        yield HERE / name, agent / name


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None


def replace_file(source, dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as temp:
        pending = Path(temp.name)
    try:
        shutil.copyfile(source, pending)
        os.replace(pending, dest)
    finally:
        pending.unlink(missing_ok=True)


def rollback(folder, agent, state):
    allowed = {dest for _, dest in managed_files(agent, state)}
    records = json.loads((folder / "files.json").read_text(encoding="utf-8"))
    for index, item in enumerate(records):
        dest = Path(item["path"])
        if dest not in allowed or digest(dest) not in (item["after"], item["before"]):
            raise ValueError("Component changed independently: " + dest.name)
        if item["before"] and digest(folder / str(index)) != item["before"]:
            raise ValueError("Invalid rollback copy: " + dest.name)
    for index, item in reversed(list(enumerate(records))):
        dest = Path(item["path"])
        if item["before"]:
            replace_file(folder / str(index), dest)
        else:
            dest.unlink(missing_ok=True)


VERSION = "0.9.0"


def release_files(agent, state):
    legacy = (agent / "src/agent/daemon.py").exists()
    for src, dest in managed_files(agent, state):
        if legacy and src.is_relative_to(HERE / "monitor") and dest.exists():
            if src.name not in {"config.py", "clashapi.py", "external.py", "rules.py", "sampler.py", "store.py"}:
                continue
        yield src, dest


def release_id(version, files):
    return version + "-" + hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()[:12]


def archive(agent, state, version, *, bundled=False):
    root = state / "versions"
    root.mkdir(parents=True, exist_ok=True)
    inputs = {str(dest): src if bundled else dest for src, dest in release_files(agent, state)}
    files = {dst: digest(path) for dst, path in inputs.items()}
    if bundled and None in files.values():
        raise ValueError("程序包缺少必要组件")
    name = release_id(version, files)
    if not (root / name).exists():
        with tempfile.TemporaryDirectory(dir=root) as work:
            folder = Path(work) / "staged"
            folder.mkdir()
            for idx, src in enumerate(inputs.values()):
                if src.is_file():
                    shutil.copyfile(src, folder / str(idx))
            (folder / "release.json").write_text(json.dumps({"version": version, "files": files}),
                                                  encoding="utf-8")
            folder.rename(root / name)
    resolve_release(agent, state, name)
    return name


def resolve_release(agent, state, name):
    root = (state / "versions").resolve()
    folder = (root / name).resolve()
    if folder.parent != root or folder.name != name:
        raise ValueError("Invalid release path")
    meta = json.loads((folder / "release.json").read_text(encoding="utf-8"))
    if release_id(meta["version"], meta["files"]) != name:
        raise ValueError("Release manifest mismatch")
    if set(meta["files"]) != {str(dest) for _, dest in release_files(agent, state)}:
        raise ValueError("The managed file list or installation location changed")
    result = []
    for idx, (target, expected) in enumerate(meta["files"].items()):
        src = folder / str(idx)
        if digest(src) != expected:
            raise ValueError("Release integrity check failed: " + Path(target).name)
        result.append((src, Path(target)))
    return result


def current_release(agent, state):
    record = state / "current.json"
    if record.is_file():
        active = json.loads(record.read_text(encoding="utf-8"))["active"]
        for src, dest in resolve_release(agent, state, active):
            if digest(src) != digest(dest):
                raise ValueError("本机程序存在独立修改，请先核对：" + dest.name)
        return active
    if all((agent/name).exists() for name in ("na-monitor.pyw","na-hud.pyw")):
        return archive(agent, state, "previous")
    return None


def activate(state, active, previous):
    record = state / "current.json"
    if active == previous and record.exists():
        return
    with tempfile.NamedTemporaryFile(dir=state, delete=False) as out:
        tmp = Path(out.name)
        out.write(json.dumps({"active": active, "previous": previous}).encode())
    try:
        os.replace(tmp, record)
    finally:
        tmp.unlink(missing_ok=True)


def install(agent, state, release=None):
    state.mkdir(parents=True, exist_ok=True)
    changes = []
    pairs = resolve_release(agent, state, release) if release else release_files(agent, state)
    for source, dest in pairs:
        if source.exists() and dest.suffix in (".py", ".pyw"):
            compile(source.read_bytes(), str(source), "exec")
        elif not source.exists() and not release:
            raise FileNotFoundError(source)
        before, after = digest(dest), digest(source)
        if before != after:
            changes.append((source, dest, {"path": str(dest), "before": before, "after": after}))
    config = agent / "config" / "models.toml"
    if not config.exists():
        config.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(HERE / "monitor" / "models.example.toml", config)
    if not changes:
        return None
    folder = state / "rollback" / uuid4().hex
    folder.mkdir(parents=True)
    for index, (_, dest, item) in enumerate(changes):
        if item["before"]:
            shutil.copyfile(dest, folder / str(index))
    (folder / "files.json").write_text(json.dumps([row[2] for row in changes]), encoding="utf-8")
    try:
        for source, dest, item in changes:
            if digest(dest) != item["before"]:
                raise ValueError("Component changed during installation: " + dest.name)
            if item["after"] is None:
                dest.unlink(missing_ok=True)
            else:
                replace_file(source, dest)
            if digest(dest) != item["after"]:
                raise OSError("Component verification failed: " + dest.name)
    except Exception:
        rollback(folder, agent, state)
        raise
    return folder


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--agent", type=Path, default=Path(r"D:\VPN\network-agent"))
    parser.add_argument("--rollback", type=Path, help="Restore a verified component backup with HUD and monitor stopped.")
    args = parser.parse_args()
    if os.name != "nt":
        parser.error("The desktop companion requires Windows.")
    state = Path(os.environ["LOCALAPPDATA"]) / "ClashEnvironment"
    if (state / "current.json").exists():
        parser.error("Use Install.cmd to upgrade or Versions.cmd to switch a managed installation.")
    if args.rollback:
        folder = args.rollback.resolve()
        if folder.parent != (state / "rollback").resolve():
            parser.error("Choose a local component backup")
        launcher = Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs/Startup/network-agent-daemon.vbs"
        if (folder / "previous-launcher.txt").exists():
            if digest(launcher) != digest(folder / "new-launcher.txt"):
                parser.error("The monitor launcher changed independently")
        rollback(folder, args.agent, state)
        if (folder / "previous-launcher.txt").exists():
            replace_file(folder / "previous-launcher.txt", launcher)
    else:
        install(args.agent, state)
    print(f"Verge Startup Script: {args.agent / 'verge-hud.bat'}")
