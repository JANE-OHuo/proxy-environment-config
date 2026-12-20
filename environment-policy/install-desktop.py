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
    for name in ("hud.py", "hud_environment.py", "hud_style.py"):
        yield HERE / name, agent / "src" / "agent" / name
    for name in ("desktop_backend.py", "desktop_models.py", "browser_probe.py", "chrome-policy.py",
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


def install(agent, state):
    state.mkdir(parents=True, exist_ok=True)
    changes = []
    for source, dest in managed_files(agent, state):
        if source.is_relative_to(HERE / "monitor") and dest.exists() and (agent / "src/agent/daemon.py").exists():
            if source.name not in {"config.py", "external.py", "rules.py", "sampler.py", "store.py"}:
                continue  # A legacy Agent owns its own drivers and CLI.
        if source.suffix in (".py", ".pyw"):
            compile(source.read_bytes(), str(source), "exec")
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
