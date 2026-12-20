# Clash 代理环境套件 · Windows 部署

## v0.9.0 安装和更新

升级会重启监控和浮窗。首次使用先看「概览」，检测、白名单、模型等在「详情」。助手可直接查看近 1 小时或 24 小时的本机观测。「核对基线」仅在你确认后保存当前主机出口。Chrome 配置就绪不能证明所有浏览器流量都走了代理。

如需切换，运行同一解压目录的 Versions.cmd，按编号选另一个本机版本并确认。previous 表示首次纳入版本管理前的程序副本。首次全新安装可能只有一个版本。更新和切换都会检查程序摘要、监控新快照和浮窗启动情况，发现独立修改会中止，应用失败会尝试恢复程序文件。保留程序包以便日后切换。

切换范围为受管桌面组件，正在运行的 Chrome 转发器下次启动时才载入所选版本。订阅、白名单、浏览器策略、模型、历史记录、快捷方式和 Verge 本体均不随版本回退。

1. 将 ZIP 全部解压，双击 `Install.cmd`。用平常登录的 Windows 用户打开。
2. 首次安装时，在 Verge 导入并启用自己的订阅。向导会在需要操作时提示你。
3. 部署完成后，桌面上的 **Clash Environment** 快捷方式会打开浮窗。Chrome 保护由你在向导里选择是否启用。

以后升级时，解压新版，再双击新版的 `Install.cmd`。它会识别已安装的 Verge 和套件目录，并更新浮窗和观测程序。现有订阅、白名单、模型设置与观测数据继续从原位置读取。Windows 登录后会自动启动转发、浮窗和后台采样。

适用于 Windows 10/11 x64。包内包含官方 Verge 2.5.10 安装器、Python 3.13、Node.js 24 与 js-yaml。已有可用的 Verge 和 Python 时会复用。可以选择已有的 Verge 安装位置，Chrome 检测需要已安装 Chrome。

源码和第三方来源

- 代理环境套件 https://github.com/JANE-Mar-K/proxy-environment-config
- Clash Verge Rev 2.5.10 https://github.com/clash-verge-rev/clash-verge-rev/releases/tag/v2.5.10
- Python 3.13.17 https://www.python.org/downloads/release/python-31317/
- Node.js 24.23.0 https://nodejs.org/dist/v24.23.0/
- js-yaml 5.4.2 https://www.npmjs.com/package/js-yaml/v/5.4.2

维护者可运行 `python windows/package-windows.py <输出 ZIP 路径>` 重新打包。构建时会核验随包分发的依赖摘要。
