"""观测数据存储（SQLite，标准库）。

分两条流，互不混淆：
  external_samples —— 外部视角：从互联网看我们是谁（出口 IP / DNS 解析器归属）
  internal_samples —— 内部观测：从本机看自己（客户端状态 / TUN / 吞吐 / 连接）
另有 verdicts（判定结果）、events（告警）、actions（变更留痕）、overrides（人工覆盖）。
"""
from __future__ import annotations

import sqlite3
import json
import threading
import time
from pathlib import Path

from ..config import DB_FILE, _ensure_dirs

_SCHEMA = """
CREATE TABLE IF NOT EXISTS monitor_live (
  id INTEGER PRIMARY KEY CHECK(id=1),
  snapshot TEXT, refresh INTEGER NOT NULL DEFAULT 0
);
INSERT OR IGNORE INTO monitor_live(id) VALUES (1);
CREATE TABLE IF NOT EXISTS external_samples (
  ts          REAL PRIMARY KEY,
  ip          TEXT,
  country     TEXT,
  cc          TEXT,
  city        TEXT,
  isp         TEXT,
  asn         TEXT,
  latency_ms  INTEGER,
  probe_ok    INTEGER,
  probe_error TEXT,
  dns_ip      TEXT,
  dns_country TEXT,
  dns_cc      TEXT,
  dns_isp     TEXT,
  consistent  INTEGER
);
CREATE TABLE IF NOT EXISTS internal_samples (
  ts           REAL PRIMARY KEY,
  client       TEXT,
  client_ok    INTEGER,
  mode         TEXT,
  tun          INTEGER,
  group_name   TEXT,
  node         TEXT,
  nodes        INTEGER,
  rules        INTEGER,
  conns        INTEGER,
  up_bps       INTEGER,
  down_bps     INTEGER,
  up_total     INTEGER,
  down_total   INTEGER,
  tun_adapters TEXT,
  route_if     TEXT,
  dns_servers  TEXT,
  ipv6_global  INTEGER
);
CREATE TABLE IF NOT EXISTS verdicts (
  ts     REAL,
  level  TEXT,
  code   TEXT,
  msg    TEXT,
  detail TEXT
);
CREATE TABLE IF NOT EXISTS events (
  ts       REAL,
  level    TEXT,
  code     TEXT,
  msg      TEXT,
  notified INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS actions (
  ts       REAL,
  actor    TEXT,
  action   TEXT,
  target   TEXT,
  before   TEXT,
  after    TEXT,
  approved INTEGER
);
CREATE TABLE IF NOT EXISTS overrides (
  key    TEXT PRIMARY KEY,
  value  TEXT,
  note   TEXT,
  set_at REAL
);
CREATE INDEX IF NOT EXISTS idx_ext_ts ON external_samples(ts);
CREATE INDEX IF NOT EXISTS idx_int_ts ON internal_samples(ts);
CREATE INDEX IF NOT EXISTS idx_evt_ts ON events(ts);
CREATE INDEX IF NOT EXISTS idx_vd_ts  ON verdicts(ts);
"""


class Store:
    def __init__(self, path: Path | str | None = None):
        _ensure_dirs()
        self.path = Path(path) if path else DB_FILE
        self._lock = threading.Lock()
        self._local = threading.local()
        self.init()

    def _conn(self) -> sqlite3.Connection:
        c = getattr(self._local, "conn", None)
        if c is None:
            # isolation_level=None → 自动提交，PRAGMA（如 wal_checkpoint）才能正常执行
            c = sqlite3.connect(str(self.path), timeout=10, check_same_thread=False,
                                isolation_level=None)
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA journal_mode=WAL")
            c.execute("PRAGMA synchronous=NORMAL")
            self._local.conn = c
        return c

    def init(self):
        with self._lock:
            c = self._conn()
            c.executescript(_SCHEMA)
            self._migrate(c)
            c.commit()

    def _migrate(self, c: sqlite3.Connection):
        """给老库补新增字段（SQLite 的 ALTER 只能加列，正好够用）。"""
        want = {
            "external_samples": {"web_ok": "INTEGER", "web_ms": "INTEGER",
                                 "web_status": "INTEGER"},
            "internal_samples": {"direct_conns": "INTEGER", "proxy_conns": "INTEGER"},
        }
        for table, cols in want.items():
            have = {r[1] for r in c.execute(f"PRAGMA table_info({table})")}
            for name, typ in cols.items():
                if name not in have:
                    try:
                        c.execute(f"ALTER TABLE {table} ADD COLUMN {name} {typ}")
                    except sqlite3.OperationalError:
                        if name not in {r[1] for r in c.execute(f"PRAGMA table_info({table})")}:
                            raise

    # ---------------------------------------------------------- 写入
    def publish(self, snapshot):
        # A single WAL row is separate from the throttled history.
        self._conn().execute("UPDATE monitor_live SET snapshot=? WHERE id=1",
                             (json.dumps(snapshot, ensure_ascii=False),))

    def consume_refresh(self):
        conn = self._conn()
        if conn.execute("SELECT refresh FROM monitor_live WHERE id=1").fetchone()[0]:
            return conn.execute("UPDATE monitor_live SET refresh=0 WHERE id=1 AND refresh=1").rowcount
        return False

    def add_external(self, d: dict):
        cols = ("ip country cc city isp asn latency_ms probe_ok probe_error "
                "dns_ip dns_country dns_cc dns_isp consistent "
                "web_ok web_ms web_status").split()
        row = [d.get(c) for c in cols]
        with self._lock:
            c = self._conn()
            c.execute(
                f"INSERT OR REPLACE INTO external_samples (ts,{','.join(cols)}) "
                f"VALUES (?{',?' * len(cols)})",
                [d.get("ts", time.time())] + row,
            )
            c.commit()

    def add_internal(self, d: dict):
        cols = ("client client_ok mode tun group_name node nodes rules conns "
                "up_bps down_bps up_total down_total tun_adapters route_if "
                "dns_servers ipv6_global direct_conns proxy_conns").split()
        row = [d.get(c) for c in cols]
        with self._lock:
            c = self._conn()
            c.execute(
                f"INSERT OR REPLACE INTO internal_samples (ts,{','.join(cols)}) "
                f"VALUES (?{',?' * len(cols)})",
                [d.get("ts", time.time())] + row,
            )
            c.commit()

    def add_verdict(self, level: str, code: str, msg: str, detail: str = ""):
        with self._lock:
            c = self._conn()
            c.execute("INSERT INTO verdicts (ts,level,code,msg,detail) VALUES (?,?,?,?,?)",
                      (time.time(), level, code, msg, detail))
            c.commit()

    def add_event(self, level: str, code: str, msg: str):
        with self._lock:
            c = self._conn()
            c.execute("INSERT INTO events (ts,level,code,msg) VALUES (?,?,?,?)",
                      (time.time(), level, code, msg))
            c.commit()

    def add_action(self, actor: str, action: str, target: str = "",
                   before: str = "", after: str = "", approved: int = 0):
        with self._lock:
            c = self._conn()
            c.execute("INSERT INTO actions (ts,actor,action,target,before,after,approved) "
                      "VALUES (?,?,?,?,?,?,?)",
                      (time.time(), actor, action, target, before, after, approved))
            c.commit()

    # ---------------------------------------------------------- 读取
    def latest_external(self) -> dict | None:
        c = self._conn()
        r = c.execute("SELECT * FROM external_samples ORDER BY ts DESC LIMIT 1").fetchone()
        return dict(r) if r else None

    def latest_ip_change(self, until: float) -> dict | None:
        c = self._conn()
        current = c.execute(
            "SELECT ip FROM external_samples WHERE ts <= ? AND probe_ok = 1 AND ip IS NOT NULL "
            "ORDER BY ts DESC LIMIT 1", (until,),
        ).fetchone()
        if current is None:
            return None
        previous = c.execute(
            "SELECT ip, ts FROM external_samples WHERE ts <= ? AND probe_ok = 1 AND ip != ? "
            "ORDER BY ts DESC LIMIT 1", (until, current["ip"]),
        ).fetchone()
        if previous is None:
            return None
        first = c.execute(
            "SELECT ts FROM external_samples WHERE ts > ? AND ts <= ? AND probe_ok = 1 AND ip = ? "
            "ORDER BY ts LIMIT 1", (previous["ts"], until, current["ip"]),
        ).fetchone()
        return {"before": previous["ip"], "after": current["ip"], "ts": first["ts"]} if first else None

    def latest_internal(self) -> dict | None:
        c = self._conn()
        r = c.execute("SELECT * FROM internal_samples ORDER BY ts DESC LIMIT 1").fetchone()
        return dict(r) if r else None

    def latest_verdict(self) -> dict | None:
        c = self._conn()
        r = c.execute("SELECT * FROM verdicts ORDER BY ts DESC LIMIT 1").fetchone()
        return dict(r) if r else None

    def recent(self, table: str, seconds: float = 300, limit: int = 5000) -> list[dict]:
        if table not in ("external_samples", "internal_samples", "verdicts", "events"):
            return []
        c = self._conn()
        rows = c.execute(
            f"SELECT * FROM {table} WHERE ts >= ? ORDER BY ts DESC LIMIT ?",
            (time.time() - seconds, limit),
        ).fetchall()
        return [dict(r) for r in rows]

    def latency_history(self, n: int = 12) -> list[int]:
        c = self._conn()
        rows = c.execute(
            "SELECT latency_ms FROM external_samples WHERE latency_ms IS NOT NULL "
            "ORDER BY ts DESC LIMIT ?", (n,),
        ).fetchall()
        return [r[0] for r in rows]

    def count(self, table: str) -> int:
        try:
            return self._conn().execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        except Exception:
            return 0

    # ---------------------------------------------------------- 维护
    def prune(self, keep_days: int = 7) -> dict:
        if keep_days < 1:
            raise ValueError("Invalid retention period")
        cut = time.time() - keep_days * 86400
        removed = {}
        with self._lock:
            c = self._conn()
            for t in ("external_samples", "internal_samples", "verdicts"):
                removed[t] = c.execute(f"DELETE FROM {t} WHERE ts < ?", (cut,)).rowcount
        return removed

    def checkpoint(self):
        self._conn().execute("PRAGMA wal_checkpoint(TRUNCATE)")

    def vacuum(self):
        with self._lock:
            self.checkpoint()
            self._conn().execute("VACUUM")
            self.checkpoint()

    def file_sizes(self) -> dict:
        out = {}
        for suffix, label in (("", "main"), ("-wal", "wal"), ("-shm", "shm")):
            p = Path(str(self.path) + suffix)
            out[label] = p.stat().st_size if p.exists() else 0
        out["total"] = sum(out.values())
        return out

    def stats(self) -> dict:
        tables = ("external_samples", "internal_samples", "verdicts", "events",
                  "actions", "overrides")
        counts = {}
        spans = {}
        for t in tables:
            try:
                counts[t] = self._conn().execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
            except Exception:
                counts[t] = 0
            try:
                r = self._conn().execute(f"SELECT MIN(ts), MAX(ts) FROM {t}").fetchone()
                if r and r[0]:
                    spans[t] = (r[1] - r[0]) / 3600.0
            except Exception:
                pass
        return {"counts": counts, "spans_h": spans, "sizes": self.file_sizes(),
                "path": str(self.path)}

    def prune_verdict_dupes(self) -> int:
        """清理历史遗留的重复判定行。

        早期版本每秒写一条判定，一天就是 8 万多条同样的结论。
        这里只保留「状态发生变化」的那些行。
        """
        try:
            with self._lock:
                c = self._conn()
                before = c.execute("SELECT COUNT(*) FROM verdicts").fetchone()[0]
                c.execute("""
                    DELETE FROM verdicts WHERE rowid IN (
                      SELECT rowid FROM (
                        SELECT rowid, level, code,
                               LAG(level) OVER (ORDER BY ts) AS pl,
                               LAG(code)  OVER (ORDER BY ts) AS pc
                        FROM verdicts
                      )
                      WHERE level = pl AND code = pc
                    )""")
                after = c.execute("SELECT COUNT(*) FROM verdicts").fetchone()[0]
                return before - after
        except Exception:
            return 0


class MonitorReader:
    """HUD client. No sampler, schema migration, pruning or long waits on the Tk thread."""
    def __init__(self, path=DB_FILE):
        self.path = Path(path)
        self.conn = None

    def _conn(self):
        if self.conn is None:
            self.conn = sqlite3.connect(self.path.resolve().as_uri() + "?mode=rw", uri=True,
                                        timeout=0.05, isolation_level=None)
            self.conn.row_factory = sqlite3.Row
        return self.conn

    def snapshot(self):
        try:
            row = self._conn().execute("SELECT snapshot FROM monitor_live WHERE id=1").fetchone()
            snap = json.loads(row[0]) if row and row[0] else {}
            if (isinstance(snap, dict) and isinstance(snap.get("verdict"), dict)
                    and snap["verdict"].get("code") and 0 <= time.time() - float(snap.get("ts", 0)) <= 15):
                return snap
            code = "offline"
        except (sqlite3.Error, ValueError, TypeError):
            code = "storage" if self.path.exists() else "offline"
        return {"verdict": {"level": "warn", "code": code,
                "msg": "后台超过 15 秒未更新" if code == "offline" else "暂时无法读取观测数据库"}}

    def request_external(self):
        if self.snapshot()["verdict"]["code"] in {"offline", "storage"}:
            return False
        try:
            return bool(self._conn().execute("UPDATE monitor_live SET refresh=1 WHERE id=1").rowcount)
        except sqlite3.Error:
            return False

    def latest_ip_change(self, until):
        try:
            return Store.latest_ip_change(self, until)
        except sqlite3.Error:
            return None


    def history(self, hours=24):
        """A bounded local timeline, linking each exit change to nearby observations."""
        if hours not in (1, 6, 24):
            raise ValueError("Unsupported window")
        start = time.time() - hours * 3600
        conn = self._conn()
        changes = conn.execute("""
            SELECT ts FROM (SELECT ts, ip, LAG(ip) OVER (ORDER BY ts) AS prior
            FROM external_samples WHERE ts>=? AND probe_ok=1 AND ip IS NOT NULL)
            WHERE ip!=prior ORDER BY ts DESC""", (start,)).fetchall()
        timeline = []
        for row in changes[:6]:
            ts = row["ts"]
            nodes, modes, offline = conn.execute("""
                SELECT COUNT(DISTINCT node),COUNT(DISTINCT mode),MIN(client_ok)
                FROM internal_samples WHERE ts BETWEEN ? AND ?""", (ts-90, ts+15)).fetchone()
            related = []
            if nodes > 1:
                related.append("节点变化")
            if modes > 1:
                related.append("模式变化")
            if offline == 0:
                related.append("控制器曾离线")
            timeline.append({"time": time.strftime("%H:%M", time.localtime(ts)),
                             "nearby": related})
        codes = conn.execute("""SELECT code, COUNT(*) AS n FROM verdicts
            WHERE ts>=? AND level IN ('bad','leak','warn') GROUP BY code ORDER BY n DESC LIMIT 5""",
            (start,)).fetchall()
        first, total = conn.execute("SELECT MIN(ts),COUNT(*) FROM external_samples WHERE ts>=? AND probe_ok=1",
                                    (start,)).fetchone()
        return {"hours": hours, "samples": total, "observed_from": first,
                "changes": len(changes), "recent": timeline,
                "warnings": {row["code"]: row["n"] for row in codes}}

    def baseline_candidate(self):
        import ipaddress
        snap = self.snapshot()
        ext = snap.get("ext", {})
        if (not ext.get("probe_ok") or not 0 <= time.time() - ext.get("ts", 0) <= 120
                or snap.get("issues") or snap.get("intl", {}).get("_node_changed") or ext.get("consistent") == 0
                or snap["verdict"]["code"] not in ("ok", "R07")
                or any(hit.get("code") != "R07" for hit in snap["verdict"].get("hits", []))):
            raise ValueError("请在主机探测成功、结果一致且无其他异常时确认")
        return str(ipaddress.ip_address(ext.get("ip")))

    def confirm_baseline(self, previous, candidate):
        from ..config import load_state, save_state
        state = load_state(strict=True)
        if state.get("baseline_ip") != previous or self.baseline_candidate() != candidate:
            raise ValueError("观测或基线已变化，请重新打开核对")
        state["baseline_ip"] = candidate
        save_state(state)
