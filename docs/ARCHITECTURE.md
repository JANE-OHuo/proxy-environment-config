# 整体架构

## v0.9.0 更新

单实例监控父进程拉起一个采样子进程，子进程另开线程约每 5 秒检查 Chrome 转发、受管入口和浏览器策略，检查不等待 SQLite、模型或主机外部探测。控制器请求统一使用 core_http，仅连接 IPv4 回环地址，按接口限制超时与返回体大小。

子进程超过 90 秒未能发布快照时退出。父进程遇到异常退出后依次等待 2、5、15 秒，10 分钟内第 4 次失败时通知并停止重试。父进程退出后子进程自行结束。

## v0.6.0 更新（历史）

登录启动 na-monitor.pyw，唯一后台采样器负责判定、通知、SQLite 历史和最新快照。浮窗读取快照并发出刷新请求，后台离线时提示用户。Chrome 转发器独立运行。下文的双采样器描述仅适用于旧版。

## v0.5.0 基线

本文以 Windows 部署包 `v0.5.0` 及其源码提交 `6ff6e7e` 为基线。文中的「Verge」指官方 Clash Verge Rev 2.5.10，「内核」指它启动的 mihomo。Windows 套件使用 Verge 的原生订阅、模式和全局扩展机制。

```mermaid
flowchart LR
    U["用户与安装向导"] --> V["官方 Clash Verge"]
    V --> P["全局 Merge.yaml 和 Script.js"]
    P --> M["mihomo 运行配置"]
    C["受管 Chrome"] --> B["本机 Chrome HTTP 转发"]
    B --> M
    M --> I["代理节点或规则准许的直连"]
    H["浮窗 HUD"] --> L["本地 Python 后端"]
    L -->|读取状态、保存白名单| M
    L -->|保存共用白名单| P
    L -->|用户发起问答时经专用入口| O["模型服务"]
    S["浮窗采样器或后台采样器"] -->|状态和连接| M
    S -->|Windows 网络与外部探测| N["网络观测"]
    S --> D["本机 SQLite"]
    S --> H
```

## 组件与所有权

| 组件 | 管理范围 | 源码入口 |
|---|---|---|
| 官方 Verge 与 mihomo | Verge 持有订阅、原生模式、节点选择和用户配置。mihomo 执行路由并报告当前生效状态。 | [接入说明](../environment-policy/README.md) |
| 全局覆写与策略编译 | `profiles/Merge.yaml` 存放当前 Windows 用户共用的直连白名单。全局 `profiles/Script.js` 在 Verge 组装订阅时生成策略组、规则和本机监听器。 | [策略生成](../environment-policy/stock.mjs) · [白名单保存](../environment-policy/global_whitelist.py) |
| Chrome 转发 | 侦听本机端口，查询内核当前生效规则，将受管浏览器流量交给内核的代理或白名单专用入口。 | [转发器](../environment-policy/chrome-bridge.py) · [Chrome 策略](../environment-policy/chrome-policy.py) |
| 浮窗和监控 | 浮窗展示采样和判定，提供检测、白名单和模型设置。独立后台进程让关闭浮窗后的采样继续运行。两者各有采样器，可以写入同一个 SQLite 库。 | [浮窗](../environment-policy/hud.py) · [后台入口](../environment-policy/na-monitor.pyw) · [采样器](../environment-policy/monitor/src/agent/obs/sampler.py) |
| 本地助手 | 用户点击提问后，后端读取当时的模式及就绪状态，调用本机 Ollama 或选中的云端模型。模型返回建议。 | [本地后端](../environment-policy/desktop_backend.py) · [模型设置](../environment-policy/desktop_models.py) |
| 部署与恢复 | Windows ZIP 安装或更新本机组件、注册登录入口。Linux Docker 镜像可离线生成代理 YAML。两种交付共用策略编译逻辑。 | [Windows 部署](../windows/README.md) · [Docker 与手动安装](../environment-policy/README.md) |

## 流量怎样走

| Verge 原生模式 | 普通应用经内核的默认路径 | 已接入托管转发的 Chrome |
|---|---|---|
| 规则 | 已识别 AI 目标优先走代理。符合白名单的其他目标可以直连，其余走代理或被拒绝。 | 符合白名单且请求满足转发校验时可以直连。其余请求交给专用代理入口。 |
| 全局 | 由套件设置的 `GLOBAL` 组指向校验后的代理组。 | 使用专用代理入口。 |
| 直连 | 跟随 Verge 原生直连行为。 | 仍使用专用代理入口。 |

上表以受管理规则生效且流量进入相应路径为前提。端口、身份校验和测试覆盖见 [安全边界](SECURITY.md)。

1. 安装预检取现用订阅的运行配置，保留可用的当前出口，生成候选配置并调用内核校验。应用时保存原始扩展，写入受管理的脚本与覆写，要求内核重新加载并验证路由。后续启动由 Verge 依其原生流程重新组装配置。
2. 浮窗保存白名单时核对编辑前的列表、磁盘文件与内核生效状态。写入后重新加载并核验生效规则，出错时尝试恢复本次写入。
3. Windows 登录入口启动转发、HUD 和后台监控。旧安装已经为同一目录注册后台守护时，部署器可沿用它。启动恢复只在符合特定条件时重试一次 Verge。 [安装预检](../environment-policy/host-setup.py) · [登录恢复](../environment-policy/startup_recovery.py)

## 数据放在哪里

| 位置 | 内容 |
|---|---|
| `%APPDATA%\io.github.clash-verge-rev.clash-verge-rev` | Verge 订阅和配置、全局脚本及覆写、内核运行配置、Verge 自身日志。 |
| `%LOCALAPPDATA%\ClashEnvironment` | 本机策略包与原始扩展备份、安装路径记录、模型偏好、Chrome 策略备份和启动诊断日志。 |
| Agent 目录的 `config/` 和 `data/` | `settings.toml`、`models.toml`、`state.json`、观测 SQLite 与浮窗日志。新部署默认使用 `%LOCALAPPDATA%\ClashEnvironment\agent`，升级按路径记录或现有浮窗入口复用目录。 |

字段和采样时序见 [监控数据字典](DATA_DICTIONARY.md)。进程内动作、本机 HTTP 与外部服务见 [接口定义](API_SPEC.md)。
