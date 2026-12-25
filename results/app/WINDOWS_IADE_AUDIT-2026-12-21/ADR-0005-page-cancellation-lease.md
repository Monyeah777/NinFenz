# ADR-0005：页面取消用 PageOperationScope + CancellablePage（epoch 租约）

- 状态：accepted（2026-12-25）
- 背景：A-05 前页面没有 CTS、`OnNavigatedFrom` 几乎不清工作；离开页面后迟到的后台结果仍可能写 UI，长操作也拿不到取消信号。
- 决策：`PageOperationScope` 持有每个页面实例的 CTS 与单调 epoch；`Begin()` 发 `PageOperationLease(epoch, token)`，`Cancel()` 取消 CTS 并递增 epoch 使旧租约失效，`EnsureActive()` 在重新进入缓存页时换新 CTS；`RunAsync(lease, work, apply)` 在 await 前后都查 `IsCurrent`，捕获的 `OperationCanceledException` 仅当该租约 token 已取消时吞掉且不 apply。`CancellablePage : Page` 在 `OnNavigatedTo` 调 EnsureActive、`OnNavigatedFrom` 调 Cancel；82 个页面代码与 XAML 根类型改为 CancellablePage。长操作经 BackgroundWork.Run / ProcessRunner / BackupService / PortableService 等已接线处传 token。
- 后果：离开/重进后的陈旧 continuation 不会应用（App.Core.Tests 覆盖）；取消只覆盖已接线的长操作，`cancellation_token` 26 远低于 200 目标，并非每个 long op 可取消；页面生命周期测试是纯逻辑 + 静态门，不是 WinUI 运行时导航测试。服务取消语义以 `OperationCanceledException` 透传，不再被 catch 成普通错误。
- 证据：app/windows/src/NFStudio.App.Core/PageOperationScope.cs；app/windows/src/NFStudio.App/Pages/CancellablePage.cs；app/windows/tests/NFStudio.App.Core.Tests/PageOperationScopeTests.cs（Program.cs:333 调用）；app/tests/test_windows_a05_cancellation.py；SUBAGENT-A05-REPORT.md。
