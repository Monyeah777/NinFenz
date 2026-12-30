# NF Studio Windows（C# / WinUI 3）

状态（2026-12-23）：**可构建、可启动、可点验**。VS 2022 MSBuild 出 Debug/Release；`publish.ps1` 出框架依赖绿色目录；托管冒烟（App.Core.Tests / App.Core.Smoke / CoreClientSmoke / AiSmoke）本机全绿。**未签名、未在干净目标机验证**，不写成「可分发」。

## 目标

- Windows 端壳：C# / .NET 8 / WinUI 3，IADE 的宿主。
- 语义只经 `nf_app_core.dll` 的 C ABI（JSON 信封）；壳层不复制 Rust 业务。
- 平台适配：文件/文件夹选择器、Shell、打印（仅尺寸换算）、文件关联。

## 目录

```
src/NFStudio.CoreClient/   # P/Invoke + JSON 信封（零依赖）
src/NFStudio.App.Core/     # 服务与纯函数：生产链、IADE 数据面、布局、策略、导出历史…
src/NFStudio.App/          # WinUI 壳：MainWindow + 83 页（IADE 主工作台 WorkbenchPage 等）
tests/                     # 8 个测试项目（App.Core.Tests / CoreClient.Tests + 6 个可执行冒烟；部分进 app-native CI）
src/*/bin、obj             # 构建产物（不入仓）
dist/                      # 本地发布目录（.gitignore 覆盖面，不入仓）
```

## 工具链

- .NET 8 SDK（本机 9.0.321 也能构建 net8.0 目标）
- Visual Studio 2022（MSBuild + Windows App SDK 1.7）
- 原生核心：先 `cd app/core`，再 `cargo build --release --offline`（`.cargo/config` 只在 app/core；从仓库根用 --manifest-path 会绕过它、卡在 crates.io 网络）。产物 `app/core/target/release/nf_app_core.dll`。当前此构建有 113 个 Rust warnings（待清）。

## 验证（可复跑）

```powershell
# 托管：布局/策略/导出校验/数据根/SetMarkdown
dotnet run --project app/windows/tests/NFStudio.App.Core.Tests
# 托管 + 核心集成（需先构建 core release）
$env:NF_CORE_DLL="$PWD/app/core/target/release/nf_app_core.dll"
dotnet run --project app/windows/tests/NFStudio.App.Core.Smoke
# 信封/ABI
$env:NF_CORE_DLL="$PWD/app/core/target/release/nf_app_core.dll"
dotnet run --project app/windows/tests/CoreClientSmoke
# UI 冒烟（需真实桌面；Release 用 NF_UI_CONFIG=Release）
$env:NF_CORE_DLL="$PWD/app/core/target/release/nf_app_core.dll"
$env:NF_UI_CONFIG="Release"
dotnet run --project app/windows/tests/NFStudio.UiSmoke/NFStudio.UiSmoke.csproj -c Release --nologo
# Windows 静态门（含内部质量基线棘轮）
python -m pytest app/tests/test_windows_xaml_wellformed.py app/tests/test_windows_quality_ratchet.py app/tests/test_windows_v6_pages.py app/tests/test_windows_i18n_resources.py app/tests/test_windows_internal_quality_ratchet.py app/tests/test_windows_ops_registered.py app/tests/test_windows_doc_numbers.py app/tests/test_windows_docs_stats.py app/tests/test_windows_risk_ledger.py app/tests/test_windows_csharp_coverage.py app/tests/test_windows_gates_freshness.py app/tests/test_windows_nuget_governance.py -q
```

## 构建与发布

```powershell
# 构建（必须用 VS 的 MSBuild：dotnet build 会缺 Appx/PRI 目标）
& "C:/Program Files/Microsoft Visual Studio/2022/Community/MSBuild/Current/Bin/MSBuild.exe" `
  app/windows/src/NFStudio.App/NFStudio.App.csproj -restore -p:Configuration=Release -p:Platform=x64 -nologo
# 绿色目录（框架依赖；目标机需 Windows App Runtime 1.7）
powershell -File app/windows/publish.ps1
# 未签名 MSIX（CI 同款；需要 makeappx）
python app/scripts/package_winui_msix.py --app-dir <bin/x64/Release/net8.0-windows10.0.19041.0> --out app/windows/build/NFStudio-0.4.0.msix --version 0.4.0.0 --core app/core/target/release/nf_app_core.dll
```

注意：`dist/` 是本地产物，不入仓；仓库里没有「已发布的原生安装包」。自包含形态启动即崩（0xC000027B），当前只发框架依赖。

发布目录会带 `ocr/nf-ocr.exe`（Windows.Media.Ocr 适配器）并由 App 自动设 `NF_APP_OCR_CMD`；IADE 页可直接导入 png/jpg 或扫描版 PDF（无文本时回退 OCR）。

## 边界

- 未签名 MSIX 只能标 unsigned RC；`sign_windows.ps1` 无证书/无 signtool 时 exit 4，不生成假签名。
- 不把 Compose 桌面（`app/desktop`）当 Windows 端壳；它的 MSI 不是原生发布证据。
- PDF 只做文本抽取（无 OCR）；核心不产 PDF；打印未实现。
