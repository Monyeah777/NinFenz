# ADR-0003：子进程生命周期统一由 ProcessRunner/ProcessRegistry 管理

- 状态：accepted（2026-12-24）
- 背景：ComboWorkbenchService / DomainPackWizardService 手写 Process.Start + WaitForExit(180000) + so/se.GetAwaiter().GetResult()，取消/超时不完整，窗口关闭后可能留下孤儿进程。
- 决策：ProcessRunner.RunAsync(psi, ct, timeout) 在超时/取消时 Kill(entireProcessTree:true)；ProcessRegistry 跟踪在飞进程，MainWindow.Closed 调 KillAll() 清树；同步桥接用 ProcessRunner.Run。
- 后果：4 处 GetAwaiter().GetResult() 被换掉（5→2），cancellation_token 7→9；超时/取消/正常退出都有 ProcessRunnerTests。
- 证据：app/windows/src/NFStudio.App.Core/ProcessRunner.cs；NFStudio.App.Core.Tests/ProcessRunnerTests.cs。
