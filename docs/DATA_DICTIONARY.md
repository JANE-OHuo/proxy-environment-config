# 监控数据字典

## v0.9.0 更新

实时快照的 protection 记录最近一次独立配置检查，超过 15 秒视为未知。verdict 保留多项命中的 hits，按严重程度选主提示，同级依次优先保护配置、浏览器线索和主机观测。历史按窗口内相邻两次成功的有效 IP 比较，变化前 90 秒至后 15 秒的节点、模式变化和控制器离线仅作时间关联。告警计数为记录条数。

## v0.6.0 更新（历史）

新增 monitor_live 单行表，snapshot 为 JSON 快照，refresh 为手动刷新位。15 秒未更新视为监控离线。主机外部样本默认有效 120 秒。节点变化触发复测，最多等待 30 秒，基线不自动更新。默认连续三轮独立探测失败触发 R05，严重异常后两轮正常才通知恢复。吞吐量按十进制 B/s 展示。

## v0.5.0 基线

基线为 `v0.5.0`（`6ff6e7e`）。SQLite 库位于 Agent 目录的 `data/observe.db`，使用 WAL。采样表的 `ts` 是以秒为单位的 Unix 时间戳，可含小数。浮窗将时间转成 Windows 本地时间显示。历史行中 `NULL` 表示未取得、尚未采集或该字段在旧版本尚未写入。布尔列通常以 `1`、`0` 表示。

## 采样和显示时序

| 项目 | 默认节奏 | 说明 |
|---|---|---|
| 内核状态、连接数和速率 | 约 1 秒 | 请求较慢时以实际完成时间为准。内部样本默认每 5 秒入库，可通过 `[general].db_interval` 调整。 |
| 延迟、抖动和失败率 | 测完后约 5 秒再测 | 优先由内核测选中节点，失败时回退到 `1.1.1.1:443` 的 TCP 握手。环形窗口保留最近 15 次尝试。 |
| 网卡、默认路由候选、本机 DNS | 缓存约 20 秒 | Windows 系统采集需要启动 PowerShell。高频状态读取使用最近缓存。 |
| 主机出口、DNS 和网页可达性 | 约 60 秒发起一轮 | 三类请求并行，采样时间为一轮结束时。手动「刷新观测」可请求新一轮。启动时会先读最近一条历史外部样本。 |
| 浮窗重绘与 Chrome 状态 | 约 0.7 秒重绘，约 5 秒查本地组件状态 | 「采样时间」显示最近的外部观测。浮窗和后台监控各自有采样器，数据库里的行间距会受两者共同影响。 |

[采样调度](../environment-policy/monitor/src/agent/obs/sampler.py) · [浮窗刷新](../environment-policy/hud.py) · [组件状态刷新](../environment-policy/hud_environment.py)

## `external_samples` 主机外部观测

每轮正常完成后写入一行。这里的 IP 来自以主机网络路径发出的探测。

| 字段 | 类型或单位 | 含义 |
|---|---|---|
| `ts` | REAL，秒 | 并行外部探测汇合时的时间。 |
| `ip` | TEXT，IP | ip-api 所见出口，或 ip-api 失败时 Cloudflare Trace 所见出口。 |
| `country`、`cc`、`city` | TEXT | 出口国名、地区代码、城市。Cloudflare 降级结果可能只有 `cc`。 |
| `isp`、`asn` | TEXT | 外部服务返回的 ISP 和 ASN 标识。 |
| `latency_ms` | INTEGER，毫秒 | ip-api 请求耗时。浮窗延迟使用独立延迟探针。 |
| `probe_ok`、`probe_error` | INTEGER、TEXT | 是否获得出口，以及失败原因。DNS 与网页请求各自有结果。 |
| `dns_ip` | TEXT，IP | edns.ip-api 看到的递归解析器。网站看到的 HTTPS 来源另见 `ip`。 |
| `dns_country`、`dns_cc`、`dns_isp` | TEXT | 解析器归属，由 edns 的地区描述及 ip-api 的 IP 归属查询提供。 |
| `consistent` | INTEGER | 两个来源都返回 IP 且不同则为 `0`。其余为 `1`，包括只有一个来源成功或均未成功。解读时同时查看 `probe_ok`。 |
| `web_ok`、`web_ms`、`web_status` | INTEGER、毫秒、HTTP 状态 | Google gstatic 探测结果。可读取响应且状态为 200 或 204 时 `web_ok=1`。 |

[外部采集](../environment-policy/monitor/src/agent/obs/external.py) · [IP 与 DNS 探针](../environment-policy/monitor/src/agent/probe.py)

## `internal_samples` 本机观测

| 字段 | 类型或单位 | 含义 |
|---|---|---|
| `ts` | REAL，秒 | 本轮内核状态获取时间。网卡资料可能来自较早的系统缓存。 |
| `client`、`client_ok` | TEXT、INTEGER | 驱动名称和探测状态。内核版本查询成功即可置 `client_ok=1`。 |
| `mode`、`tun` | TEXT、INTEGER | 内核原生模式 `rule`、`global` 或 `direct`，以及内核报告的 TUN 开关。 |
| `group_name`、`node` | TEXT | 驱动选出的代表性策略组及其当前节点。单条连接的实际路径应查看连接链。 |
| `nodes`、`rules` | INTEGER，条 | 非策略组的代理条目数和生效规则数。 |
| `conns`、`direct_conns`、`proxy_conns` | INTEGER，条 | 内核连接快照。连接链含 `DIRECT` 的计入直连，剩余计入代理侧。 |
| `up_total`、`down_total` | INTEGER，字节 | 内核报告的上行、下行累计流量。 |
| `up_bps`、`down_bps` | INTEGER，字节/秒 | 累计字节差除以采样时间差，首次采样默认 `0`。现版浮窗用 `bps` 字样显示该值，计算未乘以 8。 |
| `tun_adapters`、`route_if` | TEXT | 识别出的 TUN 网卡名称列表，以及采集器按网关与链路速度挑选的物理网卡候选。 |
| `dns_servers` | TEXT | 本机网卡 DNS 列表，保留去重后的 IPv4 地址，以逗号分隔。与外部观测的递归解析器属于不同视角。 |
| `ipv6_global` | INTEGER，个 | 非 TUN 网卡上排除 `fe80` 开头地址和 `::1` 后的计数。作为风险线索使用，公网可达性须另测。 |

[驱动状态](../environment-policy/monitor/src/agent/drivers/clash_verge.py) · [内外部字段组装](../environment-policy/monitor/src/agent/obs/internal.py) · [HUD 速率格式](../environment-policy/monitor/src/agent/obs/sampler.py)

## 判定、事件和保留

| 表 | 列 | 写入和保留 |
|---|---|---|
| `verdicts` | `ts`、`level`、`code`、`msg`、`detail` | 同一采样器的 `(level, code)` 变化时写入。明细为截断后的规则命中描述。 |
| `events` | `ts`、`level`、`code`、`msg`、`notified` | 命中规则的状态变化可生成事件，同一采样器对同一代码有 600 秒间隔。`notified` 的默认值为 `0`。 |
| `actions` | `ts`、`actor`、`action`、`target`、`before`、`after`、`approved` | 数据层提供变更记录结构。出现表本身仅说明已初始化。 |
| `overrides` | `key`、`value`、`note`、`set_at` | 人工覆盖的预留结构，`key` 为主键。 |

`[general].history_days` 默认 7 天。采样器启动时和运行期间约每天清理过期的 `external_samples`、`internal_samples` 和 `verdicts`。其余表独立保留。SQLite 会复用释放的页，磁盘文件可能维持原体积。观察容量时把 `observe.db`、`-wal` 和 `-shm` 一起计入。 [数据库结构与迁移](../environment-policy/monitor/src/agent/obs/store.py)

判定等级按严重程度为 `leak`、`bad`、`warn`、`ok/info`。客户端或 TUN 未就绪时显示 `off`，作为状态信息。R02 是地区匹配产生的疑似 DNS 泄露。R07 对照保存的出口基线，浮窗悬停的最近变化则来自历史成功样本。R08 说明两个来源看到了不同 IP。 [规则条件](../environment-policy/monitor/src/agent/obs/rules.py) · [出口变化查询](../environment-policy/monitor/src/agent/obs/store.py)

## HUD 内存结果

- `latency` 取近 15 次尝试中最近的成功毫秒值，`jitter` 是相邻成功样本的平均绝对差，`loss` 是探针失败的比例（0 到 1）。暂无成功结果时延迟和抖动为 `None`。这组值代表应用层测量。
- 「Chrome 出口」是手动经转发请求 Cloudflare Trace 的结果，包括 IP、地区代码、时间。手动 Chrome DNS/WebRTC 检测也只保留在当前浮窗内存。 [结果结构](API_SPEC.md#浏览器诊断结果)
- 「待检测」表示此次浮窗会话还未得到检测结果。「检测失败」「未取得解析器」「收集未完成」分别对应执行失败、DNS 地址缺失、ICE 收集未结束。「未见公网 UDP」表示这轮已结束且结果里无公网 UDP 候选。
