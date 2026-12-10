# 原生双端骨架（2026-12-09）

## 已落地

- `app/version.properties`：`0.4.0` / `preview.2` / versionCode 13。
- Android/Desktop 读同一版本源；MSI 产物已变 `NFStudio-0.4.0.msi`。
- `app/schema/nf-app-platforms.schema.json` + `app/fixtures/app/platforms.json` + `app/scripts/app_platforms.py`。
- 基线矩阵：38 模块，Android `133.0`，Windows/macOS `0.0`；目标 Win/Mac `full`。
- `app/windows`：C#/.NET 8 CoreClient + WinUI 3 空壳 + xUnit 工程。
- `app/macos`：Swift Package + CoreClient + SwiftUI 空壳 + XCTest。
- `ADR-APP-022`：原生双端与多语言分层。
- `.github/workflows/app-native.yml`：手动 scaffold workflow（未接入 push/PR）。

## 启动验证

- 安装 VS Community + Universal 后，`MSBuild` 构建成功。
- 改为 **framework-dependent**（移除 `WindowsAppSDKSelfContained`）并使用本机已装的 Windows App Runtime 1.7：
  - `NFStudio.App.exe` 进程存活；
  - `MainWindowTitle=NF Studio`，`Responding=True`；
  - 启动 smoke 通过。
- 之前 self-contained 崩溃 `0xc000027b` 的路径未再复现；当前按 framework-dependent 验证。
- UI Automation smoke：窗口 `NF Studio`；示例导入 → 装配 → 导出 md 全链路通过；状态文本分别为 `已导入 sample.md（20 字符）`、`装配完成：Markdown 27 字符`、`已导出 md 到 ...`。

## 本机验证

| 项 | 结果 |
|---|---|
| `dotnet build app/windows/src/NFStudio.CoreClient` | **通过**（0 warning/0 error） |
| `dotnet build app/windows/tests/...` | **通过** |
| `dotnet run CoreClientSmoke` + `nf_app_core.dll` | **通过**：`core-client-ffi: nf-app-core/1 capability-list=ok` |
| `dotnet run App.Core.Smoke` + `nf_app_core.dll` | **通过**：`studio-p0-smoke: import→assemble→export ok` |
| `dotnet test ...` | **未通过**：testhost x86 在当前 sandbox 报 Win32 Access Denied；测试程序集本身构建成功，独立 smoke 已通过 |
| `dotnet build app/windows/src/NFStudio.App` | **XAML/程序集编译通过**，随后 Appx 打包目标失败：缺 `Microsoft.Build.Packaging.Pri.Tasks.dll`/`Microsoft.Build.AppxPackage.dll`（需 VS AppxPackage 目标）；已产出 `NFStudio.App.dll`/`.exe` 与 Import/Editor/Export 页面 XBF，不能称可运行 |
| `swift test/build` | **未执行**：Windows 无 Swift/Xcode |
| Desktop Compose reference | 60 tests / 0 failed |
| Android | 2037 tests / 0 failed / 4 skipped |
| pytest | 1718 passed |

## VS 工作负载（2026-12-09 已安装）

- 已安装 Visual Studio Community 2022 + `Microsoft.VisualStudio.Workload.Universal`；
- AppxPackage/PRI tasks 就位；
- `MSBuild.exe app/windows/src/NFStudio.App/NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -restore`：**成功**，产出 `NFStudio.App.dll`/`.exe`。
- 启动 smoke 尝试未得到稳定窗口/进程证据；不写成“已运行”。

## 旧 BuildTools 尝试

- 按用户授权尝试 `setup.exe modify --add Microsoft.VisualStudio.Workload.Universal --passive`。
- BuildTools 产品图不含该 workload：日志 `Cannot find package: Microsoft.VisualStudio.Workload.Universal in product graph`。
- 需要 Visual Studio Community/Professional（含 UWP/WinUI 工作负载）或等价 AppxPackage 目标；当前 BuildTools 不够。

## 原生 CI

- `app-native.yml` 已接 push/PR；
- GitHub Actions run `48246268485`（head `0be32a26`）：
  - `windows-native` success；
  - `macos-native` success（`swift test`/`swift build`）。
- 首次 run 暴露 Swift `CoreClient.swift` 被截断、Windows 解决方平台配置错误；已修。

## SwiftUI P0

- `ProductionWorkbench.swift` 实现 import→build→export 状态；
- `NFStudioApp.swift` 提供 Import/Editor/Export/Settings 四页；
- macOS CI run `48246770753`（head `fbb6364a`）：`macos-native` success，含 SwiftUI app 构建；
- 未在 macOS 实机启动窗口，只证明编译/测试。

## MSIX

- `app/scripts/package_winui_msix.py` 用 MakeAppx 打未签名包；
- 实测 `NFStudio-0.4.0-clean.msix`，10,947,927 bytes（排除 UIA 生成的 sample.md）；
- 未签名、未安装验证；只证明可打包。

## Swift IADE

- `IadeReceipt.swift`：本机 Ed25519 签名/验签、payload digest、本地回执；
- `IadeReceiptTests` 覆盖创建/验签/篡改拒绝；
- macOS CI run `48250770753`（head `116d5b607`）success；
- 仍是本机密钥，不是第三方身份。

## IADE 跨端

- C#/Kotlin/Swift 统一 canonical 签名字节（固定字段顺序）；
- 共享 fixture `app/fixtures/iade/cross`（测试密钥 + 回执）；
- C#、Kotlin、Swift 均验证同一 fixture；
- macOS CI run `48258472661`（head `994712b43`）success；
- 仍本机密钥，不是第三方信任根。

## macOS 进程 smoke

- `app-native` run `48273084468`（head `46d8fdf4e`）macos-native success；
- 包含 `swift run NFStudioApp` 进程存活检查（5 秒），随后 kill；
- 只证明进程可启动，不证明窗口可交互。

## CI 安装包

- `app-native` Windows job 现构建未签名 MSIX；
- run `48305629224`（head `db2bd5fd8`）success；
- artifact `nfstudio-windows-unsigned-msix`：15,392,561 bytes；
- macOS artifact `nfstudio-macos-unsigned`：236,592 bytes；
- 都未签名/未公证/未安装。

## MSIX 开发模式注册

- CI artifact 含 `nf_app_core.dll`：17,835,724 bytes；
- Developer Mode 下 `Add-AppxPackage -Register AppxManifest.xml` 成功；
- 安装目录直接启动 `NFStudio.App.exe`：进程存活，`MainWindowTitle=NF Studio`，`Responding=True`；
- 随后卸载，`Get-AppxPackage NinFenz.NFStudio` 为 0；
- 这是开发模式 loose register，不是受信任签名分发；正常 `Add-AppxPackage` 仍因发布者签名失败。

## MSIX 签名尝试

- 本机自签名 `CN=NinFenz`，`signtool sign` 成功；
- `Get-AuthenticodeSignature` 仍 `UnknownError`；
- `Add-AppxPackage` 失败：`0x800B0109`，证书链不受信任；
- 需要 LocalMachine TrustedPeople（管理员）或受信任证书；
- 测试证书已清理，未安装。
- 不把自签名包写成可分发。

## DMG 启动 smoke

- run `48312559913`（head `f4497b150`）macos-native success；
- 挂载 DMG、`open` 其中 `.app`、5 秒后 `pgrep NFStudioApp` 成功（PID 3404）；
- ad-hoc 签名；未公证、未窗口交互验证。

## MSIX 未签名安装

- 本机已开 Developer Mode（`AllowDevelopmentWithoutDevLicense=1`）；
- `Add-AppxPackage -AllowUnsigned` 仍失败：
  - `0x80073D2C`，发布者未签名；
- 因此 dev mode 不足以安装该未签名 MSIX；需要受信任证书/签名。

## macOS 产物

- `app/macos/package_app.sh` 生成未签名 `.app` + `.dmg`；
- CI run `48304349783`（head `1754257d6`）success；
- CI run `48311740605` 产物：`nfstudio-macos-unsigned`，248,410 bytes；
- 打包脚本把 `libnf_app_core.dylib` 复制进 `Contents/MacOS`；
- ad-hoc `codesign -s -` 并 `codesign --verify` 通过；
- 未 Developer ID 签名、未公证、未在 macOS 实机启动该 .app，不能称可分发安装包。

## 2× 规则

- ADR-APP-023 冻结分母：0.4.0 Android 基线 133，桌面要求 266；
- `app_platforms.py --gate` 当前失败（45.5/45.5）；
- 不把 2× 写成达成。

## 结论

Phase 0 的版本/矩阵/ADR/骨架已落地；**原生空壳尚未在本机完成可运行验证**。下一步先补 VS Build Tools/MSIX 目标与 macOS Xcode 环境，再接 P0 竖切。不得把“骨架可编译”写成“原生端可用”。
