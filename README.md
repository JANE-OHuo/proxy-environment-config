# 代理环境配置

**v0.9.0 本机候选版** · 概览显示主机出口、节点和实时网速，详情集中放检测与设置，助手可以查阅本机观测记录。下方发布页版本以实际发布为准。

使用官方 Clash Verge Rev。本机浮窗提供共用直连白名单、网络监控和环境助手。模型可选 Ollama 或 OpenAI 兼容的 HTTPS API。切换订阅时仍使用本机的共用白名单。

Windows x64 用户可以从 [GitHub 发布页](https://github.com/JANE-Mar-K/proxy-environment-config/releases) 下载部署 ZIP，解压后双击 `Install.cmd`。首次部署和后续升级使用同一个入口。

- **浮窗** · 登录后自动启动，桌面「Clash Environment」也可打开。顶部切换概览、详情和助手。靠边收起后悬停或点击标签展开。
- **观测** · 「详情」→「DNS / RTC」用临时 Chrome 检测一次。「刷新」重新采样主机出口和 DNS。点击「…」→「主机出口基线」核对预期出口。
- **白名单** · 「详情」→「白名单」。添加完整域名、域名后缀或单个 IP 后，点「保存并应用」。
- **助手** · 可增删模型，支持 Ollama 和 OpenAI 兼容 HTTPS 接口。Key 由 Windows 为当前用户加密。近 1 小时和近 24 小时查询直接读取本机记录，无需调用模型。
- **版本切换** · 双击解压目录的 Versions.cmd，选择本机已归档的桌面组件版本。

仓库记录策略源码、可安装的 Windows 浮窗组件和 Docker 编译器。Windows 客户端和运行数据位于本机，Docker 用于离线生成代理配置。

[Windows 部署说明](windows/README.md) · [手动安装和 Docker 说明](environment-policy/README.md)

## 工程知识库

以 `v0.5.0` 为起点，记录现行实现和维护方式。

- [整体架构](docs/ARCHITECTURE.md) · [技术决策](docs/DECISIONS.md)
- [监控数据字典](docs/DATA_DICTIONARY.md) · [接口定义](docs/API_SPEC.md)
- [安全边界](docs/SECURITY.md) · [故障排查](docs/TROUBLESHOOTING.md)
