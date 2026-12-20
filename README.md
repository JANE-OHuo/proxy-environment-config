# 代理环境配置

**v0.6.0 本机候选版** · 后台统一采样，浮窗按需读数。右上角切换精简和详情，悬停状态查看原因。模型离线时暂停发送。下方发布页版本以实际发布为准。

使用官方 Clash Verge Rev。本机浮窗提供共用直连白名单、网络监控和环境助手。模型可选 Ollama 或 OpenAI 兼容的 HTTPS API。切换订阅时仍使用本机的共用白名单。

Windows x64 用户可以从 [GitHub 发布页](https://github.com/JANE-Mar-K/proxy-environment-config/releases) 下载部署 ZIP，解压后双击 `Install.cmd`。首次部署和后续升级使用同一个入口。

- **白名单** · 浮窗详细模式 → 直连白名单。添加完整域名、域名后缀或单个 IP 后，点「保存并应用」。
- **浮窗** · Windows 部署后，登录入口会启动浮窗，也可双击桌面「Clash Environment」打开。双击标题栏可切换精简和详细。工具按钮和操作反馈条在两种模式都可用，详细模式额外显示 Agent 回答。拖到屏幕边缘并移开鼠标后，悬停或点击边缘标签即可展开。
- **模型** · 在「模型设置」新增自定义模型、移除模型或恢复预置和 Ollama 模型。云端模型填写 OpenAI 兼容 HTTPS 地址和模型 ID。Key 由 Windows 为当前用户加密。
- **观测** · 悬停「出口」查看最近一次主机出口 IP 变化。「检测 DNS 与 WebRTC UDP」用临时 Chrome 发起一次检测。「刷新观测」请求重新采样主机出口和 DNS。

仓库记录策略源码、可安装的 Windows 浮窗组件和 Docker 编译器。Windows 客户端和运行数据位于本机，Docker 用于离线生成代理配置。

[Windows 部署说明](windows/README.md) · [手动安装和 Docker 说明](environment-policy/README.md)

## 工程知识库

以 `v0.5.0` 为起点，记录现行实现和维护方式。

- [整体架构](docs/ARCHITECTURE.md) · [技术决策](docs/DECISIONS.md)
- [监控数据字典](docs/DATA_DICTIONARY.md) · [接口定义](docs/API_SPEC.md)
- [安全边界](docs/SECURITY.md) · [故障排查](docs/TROUBLESHOOTING.md)
