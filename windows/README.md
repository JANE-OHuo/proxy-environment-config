# Clash 代理环境套件 · Windows 部署

## v0.6.0 更新

更新时重启浮窗和监控，标准旧守护登录项改用新版监控。Chrome 转发器不强制断开，下次启动采用新版。订阅、白名单、模型和历史记录原位保留。

程序复制或新版监控启动失败时尝试恢复所改程序文件。手工回退前先退出浮窗并停止对应监控，用包内 install-desktop.py 的 --agent 指定原 Agent 目录，--rollback 指定当前用户本机应用数据 ClashEnvironment/rollback 下对应清单所在目录。多次更新按从新到旧回退。若文件已独立变化，先核对差异。该操作不回退数据库、订阅、浏览器策略或 Windows 快捷方式。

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
