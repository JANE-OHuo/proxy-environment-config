import argparse
from contextlib import closing
import hashlib
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
from tempfile import NamedTemporaryFile, TemporaryDirectory
from time import monotonic, sleep
from urllib.parse import quote
import global_whitelist


HERE = Path(__file__).resolve().parent
APP_ID = "io.github.clash-verge-rev.clash-verge-rev"
PROFILE = Path(os.environ["APPDATA"]) / APP_ID / "profiles" / "Script.js"
MERGE = PROFILE.with_name("Merge.yaml")
CORE_HOME = PROFILE.parent.parent
STATE = Path(os.environ["LOCALAPPDATA"]) / "ClashEnvironment"
CORE_EXE = Path(r"D:\VPN\ClashVerge\verge-mihomo.exe")
CHROME_KEY = r"Software\Policies\Google\Chrome"
SPEC = spec_from_file_location("chrome_bridge", HERE / "chrome-bridge.py")
bridge_module = module_from_spec(SPEC)
SPEC.loader.exec_module(bridge_module)


def checksum(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def atomic_copy(source, target):
    with NamedTemporaryFile(dir=target.parent, delete=False) as temp:
        path = Path(temp.name)
        temp.write(source.read_bytes())
    try:
        os.replace(path, target)
    finally:
        path.unlink(missing_ok=True)


def data():
    return json.loads((STATE / "bundle" / "policy.json").read_text(encoding="utf-8"))


def controller():
    return bridge_module.Controller(CORE_HOME / "config.yaml")


def selected_node(api):
    rules = api.get("/rules")["rules"]
    name = rules[-1]["proxy"]
    seen = set()
    while name not in seen and name.upper() not in {"GLOBAL", "DIRECT", "REJECT", "PASS", "COMPATIBLE"}:
        seen.add(name)
        item = api.get("/proxies/" + quote(name, safe=""))
        choice = item.get("now")
        if not choice:
            if item.get("type") not in {"Direct", "Reject", "Pass", "Compatible"}:
                return name
            break
        name = choice
    raise ValueError("Cannot retain the current outgoing proxy")


def verify_candidate(yaml):
    with NamedTemporaryFile(prefix="candidate-", suffix=".yaml", dir=STATE, delete=False) as file:
        candidate = Path(file.name)
        file.write(yaml.read_bytes())
    try:
        with TemporaryDirectory(prefix="verge-check-") as folder:
            root = Path(folder)
            for name in ("Country.mmdb", "ASN.mmdb", "geoip.dat", "geosite.dat"):
                source = CORE_HOME / name
                if source.is_file():
                    shutil.copyfile(source, root / name)
            result = subprocess.run(
                [str(CORE_EXE), "-d", str(root), "-f", str(candidate), "-t"],
                capture_output=True, timeout=20, creationflags=subprocess.CREATE_NO_WINDOW,
            )
            if result.returncode:
                raise ValueError("The stock core rejected the candidate configuration")
    finally:
        candidate.unlink(missing_ok=True)


def prepare():
    STATE.mkdir(parents=True, exist_ok=True)
    if (STATE / "bundle").exists():
        raise ValueError("A managed policy bundle already exists")
    try:
        api = controller()
        with TemporaryDirectory(prefix="verge-prepare-", dir=STATE) as folder:
            work = Path(folder)
            original = work / "original-script.js"
            bundle = work / "bundle"
            shutil.copyfile(PROFILE, original)
            if "environment-stock-" in original.read_text(encoding="utf-8-sig"):
                raise ValueError("The global extension is already managed")
            preserve = work / "selected-node.json"
            preserve.write_text(json.dumps(selected_node(api)), encoding="utf-8")
            subprocess.run([
                "node", str(HERE / "prepare-stock.mjs"), str(bundle),
                str(CORE_HOME / "clash-verge.yaml"), str(original), str(preserve),
            ], check=True)
            candidate = bundle / "candidate.yaml"
            verify_candidate(candidate)
            candidate.unlink()
            atomic_copy(original, STATE / original.name)
            for file in ("core_http.py", "chrome-bridge.py", "host-setup.py", "global_whitelist.py"):
                atomic_copy(HERE / file, STATE / file)
            bundle.rename(STATE / "bundle")
        print("Preflight succeeded. Original global extension backed up.")
    except Exception:
        print("Preparation failed. The installed profile was not changed.", file=sys.stderr)
        raise


def stage():
    original = STATE / "original-script.js"
    installed = STATE / "bundle" / "Script.js"
    if checksum(PROFILE) == checksum(installed):
        return
    if checksum(PROFILE) != checksum(original):
        raise ValueError("The global extension changed after preparation")
    prior = MERGE.read_text(encoding="utf-8-sig")
    policy = data()
    if global_whitelist.field_line(policy["marker"]).search(prior):
        raise ValueError("A global whitelist already exists")
    (STATE / "original-merge.yaml").write_text(prior, encoding="utf-8")
    global_whitelist.atomic_text(MERGE, global_whitelist.write_list(prior, policy["marker"], policy["allow"]))
    try:
        atomic_copy(installed, PROFILE)
    except OSError:
        global_whitelist.atomic_text(MERGE, prior)
        raise
    print("Global extension staged. Use Verge to apply the profile.")


def restore_script():
    installed = STATE / "bundle" / "Script.js"
    original = STATE / "original-script.js"
    if checksum(PROFILE) not in {checksum(original), checksum(installed)}:
        raise ValueError("The global extension has independent edits")
    saved_merge = STATE / "original-merge.yaml"
    if saved_merge.is_file():
        previous = saved_merge.read_text(encoding="utf-8")
        policy = data()
        if MERGE.read_text(encoding="utf-8-sig") == global_whitelist.write_list(previous, policy["marker"], policy["allow"]):
            global_whitelist.atomic_text(MERGE, previous)
    atomic_copy(original, PROFILE)
    print("Previous global extension restored. Apply it from Verge.")


def probe(port):
    import urllib.request

    address = f"http://127.0.0.1:{port}"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({"http": address, "https": address}))
    for url in ("https://www.gstatic.com/generate_204", "https://www.cloudflare.com/cdn-cgi/trace"):
        try:
            with opener.open(url, timeout=6) as response:
                if response.status in {200, 204}:
                    return True
        except OSError:
            continue
    return False


def reload_core(api, rendered):
    api.request("/configs?force=true", "PUT", json.dumps({"payload": rendered}))


def apply_stock():
    policy = data()
    api = controller()
    if api.ready(policy["marker"]):
        report()
        return
    settings = api.get("/configs")
    original_mode = settings["mode"]
    if original_mode not in bridge_module.MODE_NAMES:
        raise ValueError("Cannot restore the current mode")
    baseline = selected_node(api)
    delay = api.get("/proxies/" + quote(baseline, safe="") + "/delay"
                    "?url=https%3A%2F%2Fwww.gstatic.com%2Fgenerate_204&timeout=6000")
    if type(delay.get("delay")) is not int:
        raise ValueError("The retained outgoing node did not pass its core delay test")
    installed = STATE / "bundle" / "Script.js"
    if checksum(PROFILE) != checksum(STATE / "original-script.js"):
        raise ValueError("The global extension changed after preparation")
    with TemporaryDirectory(prefix="verge-activate-") as folder:
        source = Path(folder) / "previous.yaml"
        previous = (CORE_HOME / "clash-verge.yaml").read_text(encoding="utf-8-sig")
        source.write_text(previous, encoding="utf-8")
        candidate = Path(folder) / "candidate.yaml"
        subprocess.run([
            "node", str(HERE / "render-stock.mjs"), str(installed),
            str(source), str(candidate), original_mode, str(STATE / "bundle" / "policy.json"),
        ], check=True)
        verify_candidate(candidate)
        if api.mode() != original_mode:
            raise ValueError("The mode changed during preflight")
        stage()
        try:
            reload_core(api, candidate.read_text(encoding="utf-8"))
            expiry = monotonic() + 5
            while not api.ready(policy["marker"]) and monotonic() < expiry:
                sleep(0.2)
            report()
            if not probe(policy["relay"]):
                raise ValueError("The new Chrome path did not pass the control network test")
        except Exception:
            restore_script()
            reload_core(api, previous)
            raise
    print("Stock Verge policy and Chrome bridge passed the production core probe.")


def report():
    policy = data()
    api = controller()
    mode = api.mode()
    ready = api.ready(policy["marker"])
    listeners = {}
    for name in ("relay", "protected", "direct"):
        try:
            with closing(socket.create_connection(("127.0.0.1", policy[name]), timeout=0.3)):
                listeners[name] = True
        except OSError:
            listeners[name] = False
    global_group = api.get("/proxies/GLOBAL")["all"] if ready else []
    valid = ready and global_group == ["Environment Proxy"] and all(listeners.values())
    print(json.dumps({"mode": mode, "stock_rules_active": ready, "verified_global_proxy": global_group == ["Environment Proxy"],
                      "listeners": listeners, "ready_for_chrome": valid}, ensure_ascii=True))
    if not valid:
        raise ValueError("The installed routing path has not been verified")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Stage and verify the local Verge environment.")
    parser.add_argument("action", choices=("prepare", "stage", "apply", "restore-script", "report"))
    action = parser.parse_args().action
    try:
        {"prepare": prepare, "stage": stage, "apply": apply_stock, "restore-script": restore_script, "report": report}[action]()
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        raise SystemExit(str(error)) from None
