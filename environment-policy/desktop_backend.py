"""Local Verge status and opt-in model requests. No shell or model-driven system changes."""
from contextlib import closing
from importlib.util import module_from_spec, spec_from_file_location
import ipaddress
import http.client
import ssl
from base64 import b64encode
from urllib.parse import urlsplit
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
from time import monotonic, sleep, time

from desktop_models import configured_models
import global_whitelist


HERE = Path(__file__).resolve().parent
USER_DATA = Path(os.environ["LOCALAPPDATA"]) / "ClashEnvironment"
VERGE = Path(os.environ["APPDATA"]) / "io.github.clash-verge-rev.clash-verge-rev"
VERGE_EXE = Path(r"D:\VPN\ClashVerge\clash-verge.exe")
BRIDGE_SPEC = spec_from_file_location("chrome_bridge", HERE / "chrome-bridge.py")
bridge_module = module_from_spec(BRIDGE_SPEC)
BRIDGE_SPEC.loader.exec_module(bridge_module)


def installed_policy():
    return json.loads((USER_DATA / "bundle" / "policy.json").read_text(encoding="utf-8"))


def whitelist():
    merge_path = VERGE / "profiles" / "Merge.yaml"
    marker = installed_policy()["marker"]
    return {"entries": global_whitelist.read_list(merge_path.read_text(encoding="utf-8-sig"), marker)}


def save_whitelist(entries, base):
    policy = installed_policy()
    api = bridge_module.Controller(VERGE / "config.yaml")
    applied = global_whitelist.save(
        api, policy["marker"], VERGE / "profiles" / "Merge.yaml", VERGE / "clash-verge.yaml", entries, base,
    )
    return {"entries": applied, "message": f"本机共用白名单已生效，共 {len(applied)} 条。"}


def available_port(port):
    try:
        with closing(socket.create_connection(("127.0.0.1", port), timeout=0.35)):
            return True
    except OSError:
        return False


def snapshot():
    summary = {"mode": None, "ready": False, "tun": False, "relay": False, "protected": False, "chrome_policy": False}
    summary["policy_expected"] = (USER_DATA / "chrome-policy-original.json").is_file()
    try:
        policy = installed_policy()
        summary["relay"] = available_port(policy["relay"])
        summary["protected"] = available_port(policy["protected"])
        if os.name == "nt":
            import winreg
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Policies\Google\Chrome") as key:
                    chrome = json.loads(winreg.QueryValueEx(key, "ProxySettings")[0])
                    summary["chrome_policy"] = (
                        isinstance(chrome, dict) and
                        winreg.QueryValueEx(key, "QuicAllowed")[0] == 0 and
                        winreg.QueryValueEx(key, "WebRtcIPHandling")[0] == "disable_non_proxied_udp" and
                        chrome.get("ProxyMode") == "fixed_servers" and
                        chrome.get("ProxyServer") == f"http://127.0.0.1:{policy['relay']}"
                    )
            except (OSError, ValueError, TypeError):
                pass
        api = bridge_module.Controller(VERGE / "config.yaml")
        config = api.get("/configs")
        summary["mode"] = config.get("mode")
        summary["tun"] = (config.get("tun") or {}).get("enable") is True
        summary["ready"] = api.ready(policy["marker"])
    except (OSError, ValueError, KeyError, TypeError, bridge_module.http.client.HTTPException):
        pass
    return summary


def https_proxy(port, host, target_port=443, credentials=None, timeout=9):
    headers = {}
    if credentials:
        token = (credentials["username"] + ":" + credentials["password"]).encode()
        headers["Proxy-Authorization"] = "Basic " + b64encode(token).decode()
    conn = http.client.HTTPSConnection(
        "127.0.0.1", port, timeout=timeout, context=ssl.create_default_context(),
    )
    conn.set_tunnel(host, target_port, headers)
    return conn


def local_history(hours):
    import sqlite3
    from agent.obs.store import MonitorReader
    from agent.obs.rules import RULES_SHORT
    try:
        reader = MonitorReader()
        with closing(reader._conn()):
            history = reader.history(hours)
    except sqlite3.Error:
        raise ValueError("观测库暂不可读") from None
    if not history["samples"]:
        return {"answer": "这段时间没有成功的主机出口采样。"}
    from time import strftime, localtime
    since = strftime("%m-%d %H:%M", localtime(history["observed_from"]))
    lines = [f"近 {hours} 小时  ·  首条有效记录 {since}",
             f"成功采样 {history['samples']} 次，观察到出口变化 {history['changes']} 次。"]
    if history["recent"]:
        lines.append("最近变化及附近的观测（时间接近不能证明因果）")
        for item in history["recent"]:
            lines.append(item["time"] + "   " + ("、".join(item["nearby"]) or "未见节点或模式切换记录"))
    for code, n in history["warnings"].items():
        lines.append(f"{RULES_SHORT.get(code, code)}  ·  进入该状态 {n} 次")
    return {"answer": "\n".join(lines)}


def observation_summary():
    """Only return coarse diagnostics. Never export raw samples, IPs, nodes or error strings."""
    import sqlite3
    try:
        from agent.obs.store import MonitorReader
        reader = MonitorReader()
        snap = reader.snapshot()
        code = snap.get("host", snap["verdict"])["code"]
        since = time() - 3600
        with closing(reader._conn()) as conn:
            if code in {"storage", "offline"}:
                return {"available": False}
            history = reader.history(24)
            samples, exits = conn.execute(
                "SELECT count(*), count(DISTINCT ip) FROM external_samples WHERE ts>=? AND probe_ok=1",
                (since,)).fetchone()
            changes = conn.execute(
                "SELECT count(*) FROM verdicts WHERE ts>=? AND level IN ('bad','leak','warn')",
                (since,)).fetchone()[0]
        return {"available": True, "last_24h": history, "host_verdict": code, "host_age_s": snap.get("ext_age"),
                "hour_successes": samples, "hour_distinct_exits": exits, "hour_warning_entries": changes}
    except (ImportError, OSError, KeyError, TypeError, ValueError, sqlite3.Error):
        return {"available": False}


def chat(body):
    models, _ = configured_models()
    model = models.get(body.get("model"))
    prompt = body.get("prompt")
    if not model or not model["ready"] or not isinstance(prompt, str) or not 1 <= len(prompt.strip()) <= 4000:
        raise ValueError("请选择可用模型，并输入 1 至 4000 个字符。")
    status = snapshot()
    if model["local"]:
        status["observations"] = observation_summary()
    message = (
        "你是 Windows 代理环境助手。用清晰中文，区分实测与推测，只提供诊断建议。"
        "你没有工具执行权限，外部 IP 未探测时不能声称无泄漏。"
        "出口变化与附近节点或模式变化仅代表时间相关。按实际采样范围回答，缺失历史时不要推断。"
        "以下是当前本机状态，不含凭据："
        + json.dumps(status, ensure_ascii=False)
    )
    payload = {
        "model": model["model"],
        "messages": [{"role": "system", "content": message}, {"role": "user", "content": prompt}],
        "stream": False,
    }
    if model["local"]:
        payload.update(think=False, options={"temperature": 0.2, "num_predict": 400})
    else:
        payload.update(temperature=0.2, max_tokens=600)
    headers = {"Content-Type": "application/json"}
    if model["key"]:
        headers["Authorization"] = "Bearer " + model["key"]
    try:
        endpoint = urlsplit(model["endpoint"])
        if model["local"]:
            conn = http.client.HTTPConnection("127.0.0.1", 11434, timeout=45)
        else:
            policy = installed_policy()
            if not snapshot()["ready"]:
                raise ValueError("模型调用需要已就绪的 Clash Verge 代理。")
            conn = https_proxy(
                policy["protected"], endpoint.hostname, endpoint.port or 443, policy["credentials"], timeout=45,
            )
        with closing(conn):
            conn.request("POST", endpoint.path or "/", json.dumps(payload, ensure_ascii=False).encode(), headers)
            response = conn.getresponse()
            if response.status != 200:
                raise ValueError(f"模型接口返回 HTTP {response.status}。")
            result = json.loads(response.read(2 * 1024 * 1024))
        message = result["message"] if model["local"] else result["choices"][0]["message"]
        content = message.get("content")
        if not content:
            raise ValueError("模型已响应，但没有可显示的回答。")
        return {"answer": content}
    except (OSError, KeyError, IndexError, ValueError, TypeError, http.client.HTTPException) as error:
        if isinstance(error, ValueError) and str(error).startswith("模型"):
            raise
        raise ValueError("模型调用失败。请检查所选模型的网络、凭据或本地服务。") from None


def egress():
    policy = installed_policy()
    status = snapshot()
    if not status["ready"] or not status["relay"]:
        raise ValueError("当前路由尚未激活，已跳过外部探测。")
    try:
        with closing(https_proxy(policy["relay"], "www.cloudflare.com")) as conn:
            conn.request("GET", "/cdn-cgi/trace")
            response = conn.getresponse()
            if response.status != 200:
                raise OSError("Probe failed")
            result = dict(line.split("=", 1) for line in response.read(8192).decode().splitlines() if "=" in line)
        return {"ip": str(ipaddress.ip_address(result["ip"])), "location": result.get("loc", "?"), "ts": time()}
    except (OSError, ValueError, KeyError, http.client.HTTPException):
        raise ValueError("出口请求失败，当前出口无法验证。") from None


def browser_diagnostics():
    from agent.config import load_settings
    from agent.probe import _geo_to_country
    import browser_probe

    try:
        results = browser_probe.collect()
    except (OSError, subprocess.TimeoutExpired):
        raise ValueError("无法完成临时 Chrome 检测。") from None
    resolvers = {}
    for dns in results.get("dns", []):
        try:
            resolver = str(ipaddress.ip_address(dns.get("ip")))
        except ValueError:
            continue
        geo = (dns.get("geo") or "")[:120]
        _, country = _geo_to_country(geo)
        resolvers[resolver] = {"ip": resolver, "geo": geo, "country": country}
    expected = [code.upper() for code in ((load_settings().expect or {}).get("countries") or [])]
    countries = [row["country"] for row in resolvers.values()]
    dns_result = {
        "resolvers": list(resolvers.values()), "expected": expected, "completed": len(results.get("dns", [])),
        "unexpected": bool(expected and any(country and country not in expected for country in countries)),
        "matched": bool(expected and countries and all(country in expected for country in countries)),
    }

    rtc = results.get("webrtc") or {}
    udp = set()
    for candidate in rtc.get("candidates", []):
        for value in (candidate.get("address"), candidate.get("related")):
            try:
                address = ipaddress.ip_address(value)
                if address.is_global and not address.is_multicast:
                    udp.add(str(address))
            except ValueError:
                pass
    return {
        "ts": time(), "dns": dns_result,
        "webrtc": {"public_udp": sorted(udp), "complete": rtc.get("complete", False),
                   "errors": rtc.get("errors", [])},
    }


def repair_relay():
    policy = installed_policy()
    started = not available_port(policy["relay"])
    if started:
        runner = Path(sys.executable).with_name("pythonw.exe")
        subprocess.Popen(
            [str(runner), "-B", str(HERE / "chrome-bridge.py"), str(USER_DATA / "bundle" / "policy.json"),
             str(VERGE / "config.yaml")],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
            close_fds=True,
        )
        deadline = monotonic() + 3
        while monotonic() < deadline and not available_port(policy["relay"]):
            sleep(0.15)
    status = snapshot()
    if not status["relay"]:
        raise ValueError("未能启动本机 Chrome 转发。")
    if not status["ready"] or not status["protected"]:
        return {"message": "本机转发在运行，Verge 路由尚未就绪。请打开 Verge 后刷新。"}
    if not status["chrome_policy"]:
        return {"message": "本机转发可连接，Chrome 的代理设置尚未接入。"}
    return {"message": "已启动本机 Chrome 转发。" if started else "本机 Chrome 转发已经在运行。"}


def open_verge():
    try:
        path = Path((USER_DATA / "verge-exe.txt").read_text(encoding="utf-8").strip())
    except FileNotFoundError:
        path = VERGE_EXE
    subprocess.Popen([str(path)], cwd=path.parent, close_fds=True)
    return {"message": "已请求打开 Clash Verge。"}
