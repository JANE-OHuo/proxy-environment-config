# 技术决策

## v0.9.0 更新

ADR-010 · 概览、详情、助手分开，避免日常查看时同时展示诊断表和聊天区。浏览器保护检查和主机探测独立计时，保护告警恢复需要连续两次正常。

ADR-011 · 本机 versions 文件夹保存受管程序副本和摘要，current.json 在程序核验和启动检查通过后更新。切换不回退用户数据。运行中的转发器保持连接，下次启动再加载磁盘版本。

## v0.6.0 更新（历史）

ADR-009 · 采用 SQLite WAL 单行快照复用已有数据库。浮窗保留交互、贴边和手动刷新。新版后台入口负责异常和恢复通知，替代 ADR-006 中的旧启动方式。旧 Agent 的其他命令和驱动继续保留。

## v0.5.0 基线

现行结论按 `v0.5.0`（`6ff6e7e`）复核。ADR 编号沿用早期交付资料。历史方案保留当时的约束与取舍，实施和排障以现行结论、源码和测试为依据。

| 决策 | 状态 | 选择与依据 | 现行影响 |
|---|---|---|---|
| ADR-001 使用官方 Clash Verge Rev | 沿用 | 复用原生订阅、节点、模式、TUN 和 Windows 服务，减少自行维护代理客户端的工作。 | Windows 部署以官方 Verge 2.5.10 为基线。套件源码集中在 `environment-policy/` 和 `windows/`。 [部署说明](../windows/README.md) |
| ADR-002 将订阅和模式交给 Verge | 沿用 | 早期由 Agent 生成并替换 profile。使用 Verge 自己的订阅和模式可继续用原生界面更新订阅、切换节点和模式。 | 套件使用全局扩展生成策略。白名单编辑通过明确的保存动作写入并核验生效。 [预检与应用](../environment-policy/host-setup.py) |
| ADR-003 通过官方全局扩展生成策略 | 主体沿用，白名单实现已更新 | 全局扩展适合在 Verge 重新组装规则时统一应用。早期使用脚本内数组和 `na sync` 同步。 | 现行共用白名单存于全局 `Merge.yaml`。脚本从输入配置中读取该字段，Chrome 转发读取内核实际生效规则。 [策略生成](../environment-policy/stock.mjs) · [白名单实现](../environment-policy/global_whitelist.py) |
| ADR-004 分开观测和控制 | 沿用 | 把内核状态、系统网络和外部结果分别采集，避免慢探测卡住浮窗，也便于核对不同数据的来源。 | 采样和判定在后台运行。保存规则、修复转发和发起浏览器检测均有明确的入口。 [采样器](../environment-policy/monitor/src/agent/obs/sampler.py) |
| ADR-005 用确定性规则做环境判定 | 沿用 | 固定输入配固定规则，结果能复现，告警能追到命中的条件。LLM 用在用户发起的诊断问答。 | 判定由 `judge()` 生成。模型收到单轮问题和状态摘要，返回建议。 [判定规则](../environment-policy/monitor/src/agent/obs/rules.py) · [模型调用](../environment-policy/desktop_backend.py) |
| ADR-006 旧守护的桌面通知采用自绘卡片 | 历史方案 | 早期守护使用自绘卡片处理通知展示。 | v0.5.0 新装的后台入口负责持续采样与入库，启动 `Sampler` 时未注册系统通知回调。升级可能继续使用已有的旧守护。 [后台入口](../environment-policy/na-monitor.pyw) · [升级识别](../windows/windows_setup.py) |
| ADR-007 托管 Chrome 使用本机转发 | 现行 | 把 Chrome 的出站选择交给本机转发，规则模式才按生效白名单放行。Windows Chrome 托管策略提供固定 HTTP 代理，并限制 QUIC 与非代理 WebRTC UDP。 | 直连模式中的受管 Chrome 仍走代理路径。保护范围取决于浏览器实际采用的策略和路由。 [转发器](../environment-policy/chrome-bridge.py) · [安全边界](SECURITY.md) |
| ADR-008 Windows 部署包与 Docker 分开交付 | 现行 | Windows 需要本机路径、启动项和 Chrome 策略。Docker 适合离线编译规则。 | 双击 `Install.cmd` 进入 Windows 安装或升级向导。Docker 的入口输出 YAML。 [Windows 部署](../windows/README.md) · [Docker 用法](../environment-policy/README.md#docker) |

## 验证范围

v0.5.0 的发布验收覆盖 ZIP 和第三方依赖摘要、Windows 启动入口、隔离 mihomo 的规则启用、模式切换、白名单撤回、内核退出后的受管转发阻断、重复部署保留配置与数据库，以及桌面和登录快捷方式。首次在另一台实体电脑上完成整套安装仍待验证。外部探测与浏览器检测结论以当次环境、端点和时间为范围。 [发布记录](https://github.com/JANE-Mar-K/proxy-environment-config/releases/tag/v0.5.0) · [隔离路由测试](../environment-policy/stock-test.py)

## 怎样维护这份记录

新增决策时写明背景、选择、替代方案、影响和验证依据。原决策失效时标记由哪一条取代，保留原因。改动规则、字段、接口或部署流程时，在同一次提交更新对应文档。
