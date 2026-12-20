"""mihomo (Clash.Meta) 本地 REST API 客户端。

Clash Verge Rev / 裸 mihomo / 宝可梦内核 都提供同一套接口。
只要能连上，就能读运行态、切节点、切模式、热重载配置。
"""
from __future__ import annotations

import json
import os
import socket
import http.client
try:
    from . import core_http
except ImportError:  # source tree, before desktop installation
    import core_http
from pathlib import Path

CANDIDATE_PORTS = [9090, 9097, 9091, 9092, 9093, 6170, 63333]

VERGE_DIRS = [
    Path(os.environ.get("APPDATA", "")) / "io.github.clash-verge-rev.clash-verge-rev",
    Path(os.environ.get("APPDATA", "")) / "clash-verge",
    Path(os.environ.get("APPDATA", "")) / "clash-verge-rev",
]


def _port_open(port: int, host: str = "127.0.0.1", timeout: float = 0.4) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except Exception:
        return False


def _read_verge_controller() -> tuple[int | None, str]:
    """从 Clash Verge 的运行时 config.yaml 读取 external-controller 与 secret。"""
    for directory in VERGE_DIRS:
        for name in ("config.yaml", "clash-config.yaml"):
            try:
                return core_http.endpoint(directory / name)
            except FileNotFoundError:
                continue
            except (OSError, ValueError):
                return None, ""
    return None, ""


class ClashAPI:
    def __init__(self, port: int = 9090, secret: str = "", host: str = "127.0.0.1"):
        self.port = port
        self.secret = secret or ""
        self.host = host
        self.base = f"http://{host}:{port}"

    # ------------------------------------------------------------ 基础请求
    def _req(self, path: str, method: str = "GET", body: dict | None = None,
             timeout: float = 6.0) -> tuple[bool, dict | list | str]:
        if self.host != "127.0.0.1":
            return False, "Only IPv4 loopback controllers are supported"
        try:
            data = json.dumps(body) if body is not None else None
            value = core_http.request(self.port, self.secret, path, method, data, timeout, 16 * 1024 * 1024)
            return True, value if value is not None else {}
        except (OSError, ValueError, http.client.HTTPException) as exc:
            return False, type(exc).__name__

    # ------------------------------------------------------------ 端点
    def version(self) -> tuple[bool, dict | str]:
        return self._req("/version", timeout=2.5)

    def configs(self) -> tuple[bool, dict | str]:
        return self._req("/configs")

    def proxies(self) -> tuple[bool, dict | str]:
        return self._req("/proxies")

    def rules(self) -> tuple[bool, dict | str]:
        return self._req("/rules")

    def traffic(self) -> tuple[bool, dict | str]:
        return self._req("/traffic", timeout=2.0)

    def select(self, group: str, name: str) -> tuple[bool, dict | str]:
        import urllib.parse
        g = urllib.parse.quote(group, safe="")
        return self._req(f"/proxies/{g}", method="PUT", body={"name": name})

    def set_mode(self, mode: str) -> tuple[bool, dict | str]:
        return self._req("/configs", method="PATCH", body={"mode": mode})

    def patch_config(self, body: dict, timeout: float = 20) -> tuple[bool, dict | str]:
        """运行时热改配置（如 tun.enable），无需重启内核。"""
        return self._req("/configs", method="PATCH", body=body, timeout=timeout)

    def delay(self, name: str, url: str = "http://www.gstatic.com/generate_204",
              timeout_ms: int = 3000) -> int | None:
        """测量某个节点/策略组的真实往返延迟（毫秒）。

        TUN 模式下直接 TCP 连 1.1.1.1 会在本地被内核接住，测出来永远是 0ms，
        所以延迟必须问内核：它真的跑一趟代理再回来。
        """
        import urllib.parse
        n = urllib.parse.quote(name, safe="")
        u = urllib.parse.quote(url, safe="")
        ok, r = self._req(f"/proxies/{n}/delay?url={u}&timeout={timeout_ms}",
                          timeout=(timeout_ms / 1000.0) + 3)
        if ok and isinstance(r, dict):
            d = r.get("delay")
            return int(d) if isinstance(d, (int, float)) and d > 0 else None
        return None

    def set_tun(self, enable: bool) -> tuple[bool, dict | str]:
        # 超时给短一点：开启 TUN 有时会卡死，早点失败好走重启兜底
        return self.patch_config({"tun": {"enable": bool(enable)}}, timeout=8)

    def reload_config(self, path: str) -> tuple[bool, dict | str]:
        import urllib.parse
        return self._req(f"/configs?force=true", method="PUT",
                         body={"path": path, "payload": ""}, timeout=15)

    # ------------------------------------------------------------ 便捷汇总
    def snapshot(self) -> dict:
        out: dict = {"ok": False}
        ok, ver = self.version()
        if not ok:
            out["error"] = ver
            return out
        out["version"] = (ver or {}).get("version") if isinstance(ver, dict) else ver

        ok, cfg = self.configs()
        if ok and isinstance(cfg, dict):
            out["mode"] = cfg.get("mode")
            out["port"] = cfg.get("mixed-port") or cfg.get("port")
            out["allow_lan"] = cfg.get("allow-lan")
            out["tun"] = cfg.get("tun") if isinstance(cfg.get("tun"), dict) else {}

        ok, pr = self.proxies()
        if ok and isinstance(pr, dict):
            groups, nodes = [], 0
            proxies = pr.get("proxies") or {}
            for name, p in proxies.items():
                if p.get("type") in ("Selector", "URLTest", "Fallback", "LoadBalance", "Relay"):
                    groups.append({
                        "name": name,
                        "type": p.get("type"),
                        "now": p.get("now"),
                        "count": len(p.get("all") or []),
                    })
                else:
                    nodes += 1
            out["groups"] = groups
            out["node_count"] = nodes

        ok, ru = self.rules()
        if ok and isinstance(ru, dict):
            rs = ru.get("rules") or []
            out["rule_count"] = len(rs)

        out["ok"] = True
        return out


def detect(settings) -> tuple[ClashAPI | None, str]:
    """自动寻找可用的 mihomo 控制接口。返回 (api, 说明)。"""
    configured = (settings.clash or {}).get("api") or ""
    secret_cfg = (settings.clash or {}).get("secret") or ""

    # 1) 用户显式配置
    if configured.strip():
        addr = configured.strip()
        port = 9090
        if ":" in addr:
            try:
                port = int(addr.rsplit(":", 1)[1])
            except Exception:
                port = 9090
        api = ClashAPI(port=port, secret=secret_cfg)
        ok, _ = api.version()
        if ok:
            return api, f"配置指定 127.0.0.1:{port}"

    # 2) Clash Verge 运行时配置
    port, secret = _read_verge_controller()
    if port and _port_open(port):
        api = ClashAPI(port=port, secret=secret_cfg or secret)
        ok, _ = api.version()
        if ok:
            return api, f"Clash Verge Rev · 127.0.0.1:{port}"

    # 3) 常见端口轮询（无 secret）
    for p in CANDIDATE_PORTS:
        if not _port_open(p):
            continue
        api = ClashAPI(port=p)
        ok, _ = api.version()
        if ok:
            return api, f"自动探测 · 127.0.0.1:{p}"

    # 4) 有端口但需要 secret
    for p in CANDIDATE_PORTS:
        if _port_open(p):
            return None, f"127.0.0.1:{p} 有服务在监听，但鉴权失败（可能缺少 secret）"

    return None, "未发现 mihomo 控制接口"
