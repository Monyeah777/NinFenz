# NF Studio Windows（C# / WinUI 3）

状态：原生工程骨架。**本机当前未安装 .NET SDK，WinUI 3 / Windows App SDK 未验证**；不要声称已可运行。

## 目标

- Windows 端壳：C# / .NET 8 / WinUI 3。
- 语义只经 `nf_app_core.dll` 的 C ABI（JSON 信封）；不复制 Rust 业务。
- 平台适配：文件对话框、Shell、打印、Keychain、文件关联。

## 目录

```
src/NFStudio.CoreClient/   # P/Invoke + JSON envelope
src/NFStudio.App/          # WinUI shell（待补）
tests/NFStudio.CoreClient.Tests/
```

## 工具链

- .NET 8 SDK
- Windows App SDK（WinUI 3）
- 构建原生核心：`cargo build --release --manifest-path app/core/Cargo.toml`

## 验证

```powershell
dotnet test app/windows/tests/NFStudio.CoreClient.Tests
dotnet build app/windows/src/NFStudio.App
```

## 边界

- 未签名 MSIX 只能标 unsigned RC。
- 不把 Compose 桌面当 Windows 端壳；旧 `app/desktop` 仅 reference。
