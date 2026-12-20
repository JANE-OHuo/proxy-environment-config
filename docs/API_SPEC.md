# 接口定义

## v0.9.0 更新

MonitorReader.history(hours) 支持 1、6、24 小时，返回成功采样数、首次成功时间、出口变化次数、最近 6 次变化和告警记录计数。助手快捷键直接使用 local_history(1) 和 local_history(24)，仅本地模型自动获得最近 24 小时的汇总。confirm_baseline(previous, candidate) 在保存前重新检查基线和当前观测。

## v0.6.0 更新（历史）

MonitorReader.snapshot 读取后台快照，request_external 返回请求是否登记。chrome_policy 检查当前用户固定代理、QUIC 和 WebRTC 三项。模型 ID 失效时暂停发送。仅本地模型额外获得最近一小时的成功采样数、不同出口数和告警记录数。

## v0.5.0 基线

基线为 `v0.5.0`（`6ff6e7e`）。维护时先确认调用边界。浮窗内部动作使用 Python 函数，本机网络接口则由 mihomo、转发器、临时检测服务和可选的 Ollama 各自提供。

## 浮窗进程内动作

`hud_environment._request(action, body)` 把动作名和字典分派给本地 Python 函数，结果经队列回到 Tk 界面。以下斜杠名称是分派标识。`ValueError` 等可预期的异常转为 `{"error": "..."}`。同一个动作在已有请求执行期间会被略过。 [分派和错误处理](../environment-policy/hud_environment.py)

| 动作 | 输入 | 结果与副作用 |
|---|---|---|
| `/status` | 空 | `status`、`models`、`default`。读取内核和 Chrome 策略，并探测 Ollama 模型。 |
| `/egress` | 空 | `ip`、`location`、`ts`。经 Chrome 转发请求 Cloudflare Trace。路由或转发未就绪时返回错误。 |
| `/leaks` | 空 | `ts`、`dns`、`webrtc`。启动临时 Chrome，结果结构见下文。 |
| `/whitelist` | 空 | `entries`，每行为 `[规则类型, 目标]`。从 Verge 的全局覆写读取。 |
| `/whitelist/save` | `entries`、编辑前的 `base` | `entries`、`message`。写入 Merge 与运行配置，重新加载并核验，失败时尝试回滚本次写入。 |
| `/settings` | `name`，添加或编辑时可附 `model_id`、`key`、`base_url`、`make_default`、`clear_key`。移除或恢复时传布尔 `remove`。 | `message`、`selected`。新增用 `aggregate/new`。保存模型设置或移除、恢复列表项，移除时 `selected` 可为空。 |
| `/chat` | `model`、`prompt` | `answer`。对话每次发送一条去除首尾空白后 1–4000 字符的问题和当前状态摘要。选择云模型时会联网。 |
| `/repair` | 空 | `message`。端口未监听时尝试启动本机转发。 |
| `/open` | 空 | `message`。请求启动 Verge。 |

`status` 返回 `mode`、`ready`、`tun`、`relay`、`protected`、`chrome_policy`。其中 `ready` 核对内核规则首项的部署标记，`relay` 和 `protected` 只验证端口可连接，`chrome_policy` 核对当前用户的固定代理设置。验证真实浏览器路径需使用浏览器检测或已知测试站点。模型选项提供 `local`、`ready`、`model`、`base`、`hidden`，自定义模型还有 `aggregate`。输出省去 Key。 [状态和探测](../environment-policy/desktop_backend.py) · [模型选项](../environment-policy/desktop_models.py)

共用白名单接受 `DOMAIN`、`DOMAIN-SUFFIX` 和单个 IPv4/IPv6，保存时归一化成 `IP-CIDR` 的 `/32`、`IP-CIDR6` 的 `/128`。原始输入最多 500 条，校验后去重。 `base` 用来拒绝过期编辑。 [列表校验和保存](../environment-policy/global_whitelist.py)

### 浏览器诊断结果

| 字段 | 定义 |
|---|---|
| `ts` | Unix 秒，后端整理完成的时间。 |
| `dns.resolvers` | 按地址去重后的列表，每项为 `ip`、`geo`、`country`，无法识别的地区代码为空。 |
| `dns.expected` | `settings.toml` 中 `[expect].countries` 的大写地区代码列表。 |
| `dns.completed` | 三次查询中返回 DNS 数据的次数。多个响应可以观测到同一个解析器。 |
| `dns.unexpected`、`dns.matched` | 存在已知地区不符合允许列表时 `unexpected=true`。允许列表与解析器列表均有数据，且全部识别并匹配时 `matched=true`。 |
| `webrtc.public_udp` | UDP ICE 的地址与关联地址中发现的、经全局地址和非组播判断过滤后的去重列表。 |
| `webrtc.complete`、`webrtc.errors` | ICE 收集是否完成及收集到的错误码。列表为空须结合完成状态判断。 |

临时 Chrome 服务在 `127.0.0.1` 的随机端口上接受一次检测。它通过随机路径提供页面，回调携带 JSON，接收大小上限为 16 KiB。结果用于本次浮窗显示。 [临时检测服务](../environment-policy/browser_probe.py)

## mihomo 控制器与本机转发

套件的写配置客户端从 Verge 的 `config.yaml` 读取 `external-controller` 和 `secret`，要求 IPv4 回环地址 `127.0.0.1`。文档示例用端口 `9097`。配置了密钥时发送 `Authorization: Bearer <控制器密钥>`。监控侧也有单独的只读探测路径，存在可选的 `[clash]` 配置。 [部署控制器](../environment-policy/chrome-bridge.py) · [观测客户端](../environment-policy/monitor/src/agent/clashapi.py)

| HTTP 请求 | 套件用途 |
|---|---|
| `GET /version`、`GET /configs` | 判断控制器、模式和 TUN 状态。 |
| `GET /rules` | 查看生效规则、部署标记及可直连目标。 |
| `GET /proxies`、`GET /proxies/{name}` | 观测节点和策略组，预检保留现用节点，检查 `GLOBAL` 的候选。 |
| `GET /proxies/{name}/delay?url=…&timeout=…` | 由内核测节点连通性和延迟。 |
| `GET /connections` | 连接条数、链和累计流量。 |
| `PUT /configs?force=true` | 安装、白名单保存或回滚时，传 `{"payload": "<配置 YAML>"}`，使内核重载配置。此请求改变运行状态。 |

观测客户端还封装 `PATCH /configs` 和 `PUT /proxies/{group}`。日常采样使用读取路径。Chrome HTTP 转发及内核两个专用入口均监听回环地址，分别默认为 `17897`、`17898`、`17899`。端口用途和凭据见 [安全边界](SECURITY.md)。

## 外部依赖与模型接口

| 接口 | 使用路径 |
|---|---|
| ip-api HTTP JSON、Cloudflare HTTPS Trace | 主机出口与归属、交叉检查。手动 Chrome 出口专门通过转发请求 Cloudflare。 |
| edns.ip-api JSON、ip-api IP 归属查询 | 主机路径的 DNS 解析器。临时 Chrome 使用 HTTPS 发出三次 DNS 观测。 |
| Google gstatic `generate_204` | 网页可达性。部署预检或内核节点测延迟也可使用 gstatic。 |
| Google 与 Cloudflare STUN | 临时 Chrome 的 WebRTC UDP ICE 候选收集。 |
| 本机 Ollama `GET /api/tags`、`POST /api/chat` | 在 `127.0.0.1:11434` 查找本机模型和执行当前问答。 |
| OpenAI 兼容 `POST /chat/completions` | 用户选择云端模型时使用。HTTPS 经内核专用代理入口。向所选服务商发送 Bearer Key、问题和状态摘要。 |

[外部探针](../environment-policy/monitor/src/agent/probe.py) · [后端调用](../environment-policy/desktop_backend.py) · [浏览器探针](../environment-policy/browser_probe.py)
