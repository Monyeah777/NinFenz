# ADR-APP-025：可选 AI Provider，默认离线

- 状态：Accepted
- 日期：2026-12-10
- 关联：ADR-APP-024、`app/windows/src/NFStudio.App.Core/AiProvider.cs`

## 背景

用户明确要求：可以接 API，但不接 API 也要能用；接不接由用户选择。
网络是可选项，不是默认；离线必须安全可用。

## 决策

1. 默认 `OfflineAiProvider`：不联网、不生成建议。
2. 用户到 Settings 显式填写：
   - Base URL；
   - Model；
   - API Key（仅内存，不落盘）；
   - 开启“允许联网”。
3. 只有点击 `Generate` 才发出请求；无后台轮询/遥测。
4. Provider 采用 OpenAI-compatible `POST /chat/completions`。
5. 失败 fail-closed：HTTP 非 2xx、超时、解析失败都返回错误，不伪造建议。
6. 不接 API 时编辑器/装配/导出/IADE/CCOS 仍可用。
7. ADE 的 agent 执行仍需另立 ADR；本 ADR 只覆盖 A5 内联建议。

## 验证

- `NFStudio.AiSmoke` 启动本机 loopback mock server；
- 验证请求/响应；
- 离线 provider 必须失败；
- 不访问外网。

## 后果

- A5 从 `none` 进入“可选联网”实现；
- 用户不配置时保持离线；
- Key 不持久化，重启需重填（后续可接系统凭据库，需另 ADR）。
