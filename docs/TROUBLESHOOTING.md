# 故障排查手册

## v0.9.0 更新

正常运行时有一个 na-monitor.pyw 父进程和一个带 --worker 参数的子进程。反复退出时先看监控日志，修复原因后从浮窗尝试启动。Chrome 异常先查转发和 Verge，再查策略。R07 表示主机出口与基线不同，先复测，确认是预期变化后再点「核对基线」。

切换程序请运行 Versions.cmd。提示文件独立修改时先核对本机差异，避免直接覆盖或手改 current.json。旧版单文件回退命令仅适用于未纳入版本管理的安装。

## v0.6.0 更新（历史）

监控离线时先确认 na-monitor.pyw 进程和 data/logs/monitor.log，再检查数据库。出口变化请先核对节点和出口检测。选中模型不可用时恢复服务或手动改选。离线回归执行 Python 3.11+ 的 monitor-test.py 和 hud-test.py。

## v0.5.0 基线

基线为 `v0.5.0`（`6ff6e7e`）。先看浮窗的「Chrome 转发」「Chrome 策略」「采样时间」和操作反馈。记录 Windows、Verge 和套件版本，以及故障发生前的操作。分享记录前按 [安全边界](SECURITY.md#数据和凭据) 脱敏。

## 安装向导打不开，或总提示重新导入订阅

1. 将 ZIP 全部解压到普通文件夹，用平常登录 Windows 的账户双击 `Install.cmd`。通过压缩软件预览文件时，先解压完整目录。
2. 若向导停在 Verge 就绪检查，先确认已经启用订阅、选中能连通的节点。在 Verge 启用本机外部控制器，通常使用 `127.0.0.1:9097`，再返回向导点「重试」。
3. 若提示没有可用节点，检查订阅是否提供受支持的静态代理节点。仅含 provider 的配置暂不在编译器支持范围内。预检失败后可修正订阅再重跑安装包。安装过一半时保留本机策略目录，让向导识别已有阶段。
4. 修复后再次运行部署入口，确认进入完成提示且桌面快捷方式可打开浮窗。 [安装向导](../windows/README.md) · [预检实现](../environment-policy/host-setup.py)

## Chrome 转发未就绪，或者 Chrome 打不开网页

1. 先看 Verge 是否打开、订阅是否亮起，浮窗是否显示「转发未运行」或「路由待就绪」。端口可连接与内核规则生效是两项检查。
2. 转发未运行时，在浮窗右键选择「修复 Chrome 转发」。若仍失败，查看 `%LOCALAPPDATA%\ClashEnvironment\bridge-startup.log` 和 `startup-recovery.log`。
3. 转发在线而路由待就绪时，重新激活当前订阅。若 Verge 更新把全局脚本恢复为默认模板，重新启动转发可补回已安装的脚本，然后让 Verge 重新组装配置。保留有独立编辑的脚本，先和安装时的备份比对。
4. 「Chrome 策略」未写入时，重跑 `Install.cmd`，在向导中选择启用普通 Chrome 保护。已有组织策略冲突时，先和设备维护者确认规则归属。
5. 验收时先看到「Chrome 转发」就绪和「Chrome 策略」已写入，再点「检测出口」获取 Chrome 转发实际返回的 HTTPS 出口。 [转发恢复](../environment-policy/chrome-bridge.py) · [安装与策略验证](../environment-policy/chrome-policy.py)

维护者可以在对应版本源码根目录下运行下面两项检查。第一条读部署状态，第二条只检查登录恢复的就绪条件，不启动或重启 Verge。如果命令行找不到 `python`，可用桌面快捷方式所指向的 `pythonw.exe` 同目录下的 `python.exe` 执行。

```powershell
python -B .\environment-policy\host-setup.py report
python -B .\environment-policy\startup_recovery.py "C:\path\to\clash-verge.exe" --verify-only
```

`report` 的预期结果是 `ready_for_chrome: true`，它检查规则标记、`GLOBAL` 组和三个监听端口。外部连通性用浮窗的「检测出口」另测。 [就绪检查](../environment-policy/host-setup.py) · [登录恢复入口](../environment-policy/startup_recovery.py)

## 开机后浮窗或守护进程没有起来

1. 在当前 Windows 用户下打开 `shell:startup`，确认存在 `Clash-Environment-Bridge.lnk`。检查它指向实际存在的 `pythonw.exe`、`startup_recovery.py` 和 Verge 路径。已有旧后台守护的升级可能继续使用原登录入口。
2. 手动双击桌面「Clash Environment」。若窗口曾贴边，先悬停或点击屏幕边缘标签。窗口启动日志在 Agent 目录的 `data/logs/hud.log`。
3. 若是内核未启动，查看 `startup-recovery.log` 和 Verge 自身日志。自动重试只在 Verge 已开启 TUN 与开机自启、服务运行、当前没有内核进程且本次启动命中指定配置错误时执行一次。
4. 路径已移动或快捷方式缺失时，运行同版部署包重新登记。重新登录后确认浮窗可以打开，转发就绪，采样时间持续更新。 [快捷方式生成](../windows/windows_setup.py) · [启动错误识别](../environment-policy/startup_recovery.py)

## 出口有变化，DNS 取不到，或者 UDP 检测未完成

- **出口突然变了**　悬停「出口」看前后地址与时间，再对照节点选择和主机采样。R07 是相对保存基线的提醒，R08 是两个外部服务看见不同出口。规则分流可能让测试站走不同路径。
- **外部数据陈旧**　查看「采样时间」，点一次「刷新观测」等待新一轮。重绘间隔与外部采样周期分别计时。浮窗刚打开时可能显示数据库里的最近一次旧样本。
- **DNS IP 与 Chrome 出口不同**　DNS IP 是递归解析器地址，Chrome 出口是 Cloudflare 所见的 HTTPS 来源。要定位 DNS 路径，点「检测 DNS 与 WebRTC UDP」，悬停看解析器、地区和完成次数。
- **DNS 缺值或 WebRTC 失败**　确认 Chrome 已安装、当前路由能够访问探测端点，再重测一次。保留 DNS 成功次数、ICE 是否完成和错误码。使用「本次未见公网 UDP」描述已完成的空结果，单独记录未完成或失败。

相同网络环境下重测后，记录时间、结论、结果完整度和节点。 [观测字段与解释](DATA_DICTIONARY.md) · [外部接口](API_SPEC.md#外部依赖与模型接口)

## 模型下拉框没看到选项，或提问失败

1. 打开「模型设置」查看该条目是否隐藏或待配置。Ollama 选项需要本机服务运行且已经安装模型。云端模型需要 OpenAI 兼容 HTTPS 地址、模型 ID 和 Key。
2. 使用云端模型时，先确认套件路由已就绪。根据界面报错检查 Key、模型 ID 和服务商状态。同一 API 地址下的多个模型可以共用 Key。
3. 换电脑时重新输入 Key。验收时发送一条简单问题，确认收到正文。 [模型发现和保存](../environment-policy/desktop_models.py) · [模型请求](../environment-policy/desktop_backend.py)

## 白名单保存冲突，或者重开后规则不符

1. 使用浮窗详细模式的「直连白名单」，输入完整域名、后缀或单个 IP。遇到「白名单已在别处更新」时，关闭编辑器再打开，从最新列表重新编辑。
2. 若提示生效规则正在变动，先在 Verge 重新激活当前订阅，再保存。当前列表以全局 `Merge.yaml` 为持久化来源，以 mihomo 的生效规则判断实际路由。
3. 成功后重新打开列表核对，切到规则模式时用普通白名单目标测试。AI 目标优先走代理，且 Verge 模式影响白名单实际是否放行。 [冲突校验与失败回滚](../environment-policy/global_whitelist.py)

## 观测库变大

将 `observe.db`、`observe.db-wal` 和 `observe.db-shm` 一起计入磁盘占用，然后检查样本最早时间与 `[general].history_days`。过期样本清理后 SQLite 通常复用页，文件不一定立即变小。维护期间需要备份或压缩时优先用 SQLite 正常维护方式，避免手动删除正在用的 WAL 文件。验证时比较历史窗口与记录增长趋势。 [保留和维护逻辑](../environment-policy/monitor/src/agent/obs/store.py)

## 回滚安装或 Chrome 策略

先备份本机配置，确定要恢复哪一层。Chrome 的 `restore` 仅恢复仍等于套件写入值的策略项，需在同一用户的授权环境执行。Verge 的 `restore-script` 会核对备份与现有脚本，拒绝覆盖独立改动，并仅在符合原始内容校验时恢复覆写。恢复后让 Verge 重新组装配置，重开 Chrome 再检查其策略和连通性。

```powershell
python -B .\environment-policy\chrome-policy.py restore
python -B .\environment-policy\host-setup.py restore-script
```

[Chrome 恢复](../environment-policy/chrome-policy.py) · [Verge 扩展恢复](../environment-policy/host-setup.py)
