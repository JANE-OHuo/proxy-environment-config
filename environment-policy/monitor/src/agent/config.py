"""配置加载与状态持久化。

配置文件用 TOML（标准库 tomllib 解析，Python 3.11+）。
动态状态（基线 IP、白名单、解锁令牌）存 state.json。
"""
from __future__ import annotations

import json
import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]   # src/agent/config.py → 项目根
CONFIG_DIR = ROOT / "config"
DATA_DIR = ROOT / "data"                     # 所有运行数据集中在这里
LOG_DIR = DATA_DIR / "logs"
SNAP_DIR = DATA_DIR / "snapshots"
EXPORT_DIR = DATA_DIR / "exports"
DB_FILE = DATA_DIR / "observe.db"
STATE_FILE = CONFIG_DIR / "state.json"
MODELS_FILE = CONFIG_DIR / "models.toml"
POLICY_FILE = CONFIG_DIR / "policy.toml"
SETTINGS_FILE = CONFIG_DIR / "settings.toml"


def _ensure_dirs():
    for d in (CONFIG_DIR, DATA_DIR, LOG_DIR, SNAP_DIR, EXPORT_DIR):
        d.mkdir(parents=True, exist_ok=True)


# ---------------------------------------------------------------- 默认配置

DEFAULT_SETTINGS = {
    "general": {
        "probe_interval": 30,       # watch 采样间隔（秒）
        "probe_timeout": 10,        # 单次探测超时
        "fail_threshold": 3,        # 连续失败多少次判定为异常
        "db_interval": 5,           # 内部观测写库间隔（秒）；内存采样仍是 1 秒
        "history_days": 7,          # 观测数据保留天数，超期自动清理
        "history_keep": 2000,       # 保留多少条采样（旧字段，兼容用）
    },
    "expect": {
        # 出口国家白名单（ISO 两字母）。空表示不限制。
        "countries": ["US", "JP", "SG", "HK", "TW"],
        # 出口 ASN / 组织关键词白名单。空表示不限制。
        "asn_org": [],
        # 是否允许出口 IP 变化。false 时 IP 一变就告警。
        "allow_ip_change": False,
    },
    "clash": {
        # 留空则自动探测常见端口
        "api": "",
        "secret": "",
    },
    "subscription": {
        # 留空则自动从宝可梦/Clash Verge 本地配置中读取
        "url": "",
    },
    "firewall": {
        "rule_group": "NetworkAgent-KillSwitch",
        "allow_lan": True,
        "allow_exe": [],            # 额外放行的程序路径
        "auto_lock": False,         # 体检发现泄漏时是否自动上锁
    },
}

DEFAULT_MODELS = {
    "default": "ds-chat",
    "fallback": ["qwen-plus", "local-qwen3"],
}

DEFAULT_POLICY = {
    "levels": {
        "L0": {"approve": False},
        "L1": {"approve": True},
        "L2": {"approve": True, "double_confirm": True},
    }
}


def _deep_merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def load_toml(path: Path, default: dict) -> dict:
    if not path.exists():
        _ensure_dirs()
        path.write_text(_dump_toml(default), encoding="utf-8")
        return default
    try:
        with path.open("rb") as f:
            return _deep_merge(default, tomllib.load(f))
    except (OSError, ValueError) as exc:
        raise ValueError(f"Cannot load {path.name}: {type(exc).__name__}") from exc


def _dump_toml(data: dict, prefix: str = "") -> str:
    """极其精简的 TOML 序列化，只为生成初始模板/回写。"""
    lines: list[str] = []
    scalars = {k: v for k, v in data.items() if not isinstance(v, dict)}
    tables = {k: v for k, v in data.items() if isinstance(v, dict)}

    for k, v in scalars.items():
        lines.append(f"{k} = {_toml_val(v)}")
    for k, v in tables.items():
        if lines:
            lines.append("")
        lines.append(f"[{prefix}{k}]")
        for kk, vv in v.items():
            if isinstance(vv, dict):
                continue
            lines.append(f"{kk} = {_toml_val(vv)}")
        for kk, vv in v.items():
            if isinstance(vv, dict):
                lines.append("")
                lines.append(f"[{prefix}{k}.{kk}]")
                for k3, v3 in vv.items():
                    lines.append(f"{k3} = {_toml_val(v3)}")
    return "\n".join(lines) + "\n"


def _toml_val(v: Any) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, str):
        return json.dumps(v, ensure_ascii=False)
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(_toml_val(x) for x in v) + "]"
    if v is None:
        return '""'
    return json.dumps(str(v), ensure_ascii=False)


# ---------------------------------------------------------------- 状态

def load_state(*, strict=False) -> dict:
    _ensure_dirs()
    if not STATE_FILE.exists():
        return {}
    try:
        state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        if not isinstance(state, dict):
            raise ValueError("Invalid state")
        return state
    except (OSError, ValueError):
        if strict:
            raise
        return {}


def save_state(state: dict):
    _ensure_dirs()
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, STATE_FILE)


# ---------------------------------------------------------------- 对外入口

@dataclass
class Settings:
    general: dict = field(default_factory=dict)
    expect: dict = field(default_factory=dict)
    clash: dict = field(default_factory=dict)
    subscription: dict = field(default_factory=dict)
    firewall: dict = field(default_factory=dict)

    @property
    def interval(self) -> int:
        return int(self.general.get("probe_interval", 30))

    @property
    def timeout(self) -> int:
        return int(self.general.get("probe_timeout", 10))

    @property
    def fail_threshold(self) -> int:
        return int(self.general.get("fail_threshold", 3))


def load_settings() -> Settings:
    raw = load_toml(SETTINGS_FILE, DEFAULT_SETTINGS)
    return Settings(
        general=raw.get("general", {}),
        expect=raw.get("expect", {}),
        clash=raw.get("clash", {}),
        subscription=raw.get("subscription", {}),
        firewall=raw.get("firewall", {}),
    )


def save_settings(s: Settings):
    _ensure_dirs()
    data = {
        "general": s.general,
        "expect": s.expect,
        "clash": s.clash,
        "subscription": s.subscription,
        "firewall": s.firewall,
    }
    SETTINGS_FILE.write_text(_dump_toml(data), encoding="utf-8")


def load_models() -> dict:
    return load_toml(MODELS_FILE, DEFAULT_MODELS)


def load_policy() -> dict:
    return load_toml(POLICY_FILE, DEFAULT_POLICY)
