"""判定引擎：纯确定性规则，不用 LLM。

为什么不用 LLM：
  1. 判定条件是可枚举的，规则能 100% 复现，模型会漂移
  2. 巡检是高频的（每 30 秒），调 LLM 既慢又贵
  3. 出问题时能明确告诉你"命中了第几条规则"，而不是"模型觉得有问题"

LLM 只在用户主动问「帮我分析一下最近情况」时才上场，且拿到的是这里产出的结构化事实。
"""
from __future__ import annotations

from dataclasses import dataclass, field
import time

LEVELS = {"leak": 3, "bad": 2, "warn": 1, "ok": 0, "info": 0}


@dataclass
class Verdict:
    level: str = "ok"
    code: str = "ok"
    msg: str = "正常"
    hits: list[dict] = field(default_factory=list)

    @property
    def severity(self) -> int:
        return LEVELS.get(self.level, 0)

    def to_dict(self) -> dict:
        return {"level": self.level, "code": self.code, "msg": self.msg, "hits": self.hits}


RULES_DOC = [
    ("R01", "出口国家不在白名单", "leak"),
    ("R02", "DNS 解析器归属不在白名单（疑似 DNS 泄漏）", "leak"),
    ("R03", "存在 IPv6 候选地址且未识别 TUN 网卡", "warn"),
    ("R04", "多个代理虚拟网卡并存", "bad"),
    ("R05", "外部探测连续失败（代理可能已失效）", "bad"),
    ("R06", "内核已启用 TUN 但未发现对应网卡", "bad"),
    ("R07", "出口 IP 与基线不符（客户端未切换节点）", "warn"),
    ("R08", "两个探测源看到不同出口 IP", "warn"),
    ("R09", "物理网卡仍配置真实 DNS（潜在泄漏路径）", "warn"),
]

# 浮窗等窄界面用的中文短标签 —— 编号单独看不懂，必须带人话
RULES_SHORT = {
    "ok": "正常",
    "off": "TUN 已关闭",
    "recovering": "恢复观察", "unknown": "状态未知", "waiting": "等待检测", "stale": "观测过期",
    "switch": "切换后复测", "retry": "探测重试中", "offline": "监控离线",
    "storage": "存储异常", "partial": "检测不完整", "bridge": "转发离线", "route": "路由异常",
    "policy": "策略未接入", "unverified": "等待核验",
    "config": "配置异常", "direct": "主机直连模式", "browser": "浏览器检测异常",
    "R01": "出口国家异常",
    "R02": "疑似 DNS 泄漏",
    "R03": "IPv6 接管待核实",
    "R04": "多个网卡冲突",
    "R05": "外部探测失败",
    "R06": "未发现 TUN 网卡",
    "R07": "出口 IP 有变化",
    "R08": "探测出口不一致",
    "R09": "网卡 DNS 残留",
}


def short_label(code: str | None, level: str = "ok") -> str:
    if level == "ok":
        return RULES_SHORT["ok"]
    return RULES_SHORT.get(code or "", "存在问题")


def judge(ext: dict | None, intl: dict | None, settings, state: dict | None = None) -> Verdict:
    """按规则表判定。返回最高等级 + 全部命中项。"""
    ext = ext or {}
    intl = intl or {}
    state = state or {}
    allowed = [c.upper() for c in ((settings.expect or {}).get("countries") or [])]
    hits: list[dict] = []

    if not intl.get("client_ok") or intl.get("tun") not in (0, 1):
        return Verdict("info", "unknown", "无法确认控制器或 TUN 状态")
    if intl["tun"] == 0:
        return Verdict("info", "off", "TUN 已关闭。系统代理和 Chrome 转发需单独检查。")

    def add(code: str, msg: str, level: str, fix: str = ""):
        hits.append({"code": code, "msg": msg, "level": level, "fix": fix})

    # ---- 外部视角规则 ----
    cc = (ext.get("cc") or "").upper()
    dcc = (ext.get("dns_cc") or "").upper()
    probe_ok = bool(ext.get("probe_ok"))

    age = time.time() - (ext.get("ts") or 0)
    if not ext.get("ts"):
        add("waiting", "等待本轮主机探测", "info")
    elif not 0 <= age <= intl.get("_ttl", 120):
        add("stale", "外部结果已过期，请刷新观测", "warn")
        ext, probe_ok = {}, False
    elif not probe_ok:
        failed = ext.get("_failures", 1)
        if failed >= max(1, getattr(settings, "fail_threshold", 3)):
            add("R05", f"外部探测连续失败 {failed} 次", "bad")
        else:
            add("retry", f"本轮探测失败，已连续失败 {failed} 次", "warn")
    elif not ext.get("ip") or not ext.get("dns_ip") or (allowed and (not cc or not dcc)) or ext.get("web_ok") != 1:
        add("partial", "出口、DNS 归属或网页探测不完整", "warn")

    if probe_ok and allowed and cc and cc not in allowed:
        add("R01", f"出口国家 {cc} 不在允许列表 {allowed}", "leak", "切回允许地区的节点")
    if probe_ok and allowed and dcc and dcc not in allowed:
        add("R02", f"DNS 解析器归属 {dcc} 不在允许列表，疑似 DNS 泄漏", "leak",
            "检查 mihomo 的 dns.nameserver 是否仍含国内 DNS")
    if intl.get("ipv6_global") and intl.get("tun_count") == 0:
        add("R03", f"存在 {intl['ipv6_global']} 个 IPv6 候选地址，未识别到 TUN 网卡", "warn",
            "复核 IPv6 路由与 TUN 接管")
    if ext.get("consistent") in (0, False):
        add("R08", "两个探测源看到不同出口 IP（分流可能把探测域名分到了不同节点）", "warn")

    baseline = state.get("baseline_ip")
    node_changed = bool(intl.get("_node_changed"))
    if (probe_ok and baseline and ext.get("ip") and ext["ip"] != baseline
            and not node_changed and not (settings.expect or {}).get("allow_ip_change")):
        add("R07", f"出口 IP 从基线 {baseline} 变为 {ext.get('ip')}", "warn",
            "若为主动切节点，执行 na baseline 更新")

    # ---- 内部观测规则 ----
    tun_count = intl.get("tun_count") or 0
    if tun_count > 1:
        add("R04", f"检测到 {tun_count} 块代理虚拟网卡，会争抢默认路由", "bad",
            "只保留一个客户端运行")
    if intl.get("tun_count") == 0:
        add("R06", "内核已开启 TUN，但系统未识别到对应网卡，请复核", "warn")
    elif intl.get("tun_count") is None:
        add("partial", "无法读取网卡信息", "warn")
    if node_changed:
        add("switch", "节点变化，等待本次切换后的出口样本", "info")
    if intl.get("mode") == "direct":
        add("direct", "主机为直连模式，Chrome 单独判定", "info")
    elif intl.get("mode") not in ("rule", "global"):
        add("unknown", "未取得代理模式", "info")
    if intl.get("route_if") and intl.get("dns_servers"):
        if intl.get("ipv6_global") == 0 and not tun_count:
            add("R09", "物理网卡仍配置真实 DNS", "warn", "清空物理网卡 DNS")

    if hits:
        top = sorted(hits, key=lambda x: -LEVELS.get(x["level"], 0))[0]
        return Verdict(level=top["level"], code=top["code"], msg=top["msg"], hits=hits)
    return Verdict(level="ok", code="ok", msg="本轮主机观测未发现异常", hits=[])


def protection_issue(status):
    if not status:
        return Verdict("warn", "unverified", "尚未取得 Chrome 保护状态")
    if not status.get("relay"):
        return Verdict("bad", "bridge", "Chrome 转发离线，请修复转发")
    if not status.get("protected") or not status.get("ready"):
        return Verdict("bad", "route", "受管代理入口不可用，请检查 Verge")
    if not status.get("chrome_policy"):
        return Verdict("bad" if status.get("policy_expected") else "warn",
                       "policy", "Chrome 策略未接入或未完整生效")
    return None


def prioritize(host, status, browser=None, now=None):
    """Combine independent evidence without losing lower-priority reasons."""
    choices = [protection_issue(status)]
    if browser and 0 <= (time.time() if now is None else now) - browser.get("ts", 0) < 120:
        if browser.get("webrtc", {}).get("public_udp") or browser.get("dns", {}).get("unexpected"):
            choices.append(Verdict("warn", "browser", "浏览器检测有异常线索，请查看详情"))
    choices.append(Verdict(**host))
    choices = [v for v in choices if v is not None]
    top = max(choices, key=lambda v: v.severity)
    hits = []
    for item in choices:
        if item.hits:
            hits.extend(item.hits)
        elif item.level != "ok":
            hits.append(dict(code=item.code, level=item.level, msg=item.msg))
    return Verdict(top.level, top.code, top.msg, hits)
