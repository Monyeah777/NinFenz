using System.Diagnostics;
using NFStudio.App.Core;

namespace NFStudio.App.Core.Tests;

/// <summary>A-06：ProcessRunner 超时杀树/取消杀树/正常退出清理 + ProcessRegistry 计数 + 双窗口所有权。</summary>
internal static class ProcessRunnerTests
{
    private static ProcessStartInfo Py(string code)
    {
        var env = Environment.GetEnvironmentVariable("NF_PYTHON");
        var psi = new ProcessStartInfo(string.IsNullOrWhiteSpace(env) ? "python" : env)
        {
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            UseShellExecute = false,
            CreateNoWindow = true,
        };
        psi.ArgumentList.Add("-c");
        psi.ArgumentList.Add(code);
        return psi;
    }

    public static void Run(Action<bool, string> check)
    {
        try
        {
            StartBoundaries(check);
            var ok = ProcessRunner.Run(Py("print('ok')"), default, TimeSpan.FromSeconds(30));
            check(ok.ExitCode == 0 && ok.StdOut.Trim() == "ok" && !ok.TimedOut, "ProcessRunner normal exit");
            check(ProcessRegistry.Count == 0, "ProcessRegistry cleans after normal exit");

            var sw = Stopwatch.StartNew();
            var timed = ProcessRunner.Run(Py("import time; time.sleep(30)"), default, TimeSpan.FromMilliseconds(500));
            sw.Stop();
            check(timed.TimedOut, "ProcessRunner timeout flag");
            check(sw.ElapsedMilliseconds < 10000, "ProcessRunner timeout kills promptly");
            check(ProcessRegistry.Count == 0, "ProcessRegistry cleans after timeout");

            using var cts = new CancellationTokenSource(500);
            var cancelled = false;
            sw.Restart();
            try { ProcessRunner.Run(Py("import time; time.sleep(30)"), cts.Token, TimeSpan.FromSeconds(30)); }
            catch (OperationCanceledException) { cancelled = true; }
            sw.Stop();
            check(cancelled, "ProcessRunner cancellation throws");
            check(sw.ElapsedMilliseconds < 10000, "ProcessRunner cancellation kills promptly");
            check(ProcessRegistry.Count == 0, "ProcessRegistry cleans after cancel");

            Ownership(check);
        }
        catch (Exception ex)
        {
            check(false, "ProcessRunner tests crashed: " + ex.Message);
        }
    }

    private static void StartBoundaries(Action<bool, string> check)
    {
        var psi = Py("print('must not start')");
        psi.FileName = "nf-nonexistent-test-process-" + Guid.NewGuid().ToString("N");
        using var cts = new CancellationTokenSource();
        cts.Cancel();
        var cancelled = false;
        try { ProcessRunner.Run(psi, cts.Token); }
        catch (OperationCanceledException) { cancelled = true; }
        check(cancelled, "pre-cancelled runner must not attempt process launch");
        var rejectedTimeout = false;
        try { ProcessRunner.Run(psi, timeout: TimeSpan.FromMilliseconds(-2)); }
        catch (ArgumentOutOfRangeException) { rejectedTimeout = true; }
        check(rejectedTimeout, "invalid timeout is rejected before process launch");
        psi.RedirectStandardError = false;
        var rejectedStreams = false;
        try { ProcessRunner.Run(psi); }
        catch (ArgumentException) { rejectedStreams = true; }
        check(rejectedStreams, "invalid redirection is rejected before process launch");
    }

    private static bool WaitUntil(Func<bool> condition, int timeoutMs)
    {
        var deadline = Environment.TickCount64 + timeoutMs;
        while (Environment.TickCount64 < deadline)
        {
            if (condition()) return true;
            Thread.Sleep(20);
        }
        return condition();
    }

    private static bool WaitQuietly(Task task, int timeoutMs)
    {
        try { return task.Wait(timeoutMs); }
        catch (AggregateException) { return task.IsCompleted; }
    }

    private static bool IsAliveQuietly(Task task)
    {
        try { return !task.Wait(150); }
        catch (AggregateException) { return false; }
    }

    /// <summary>A-06：双窗口（两个 ProcessScope）并发——关 A 只杀 A 的进程，B 的进程继续活；关闭后的范围拒绝新进程。</summary>
    private static void Ownership(Action<bool, string> check)
    {
        var scopeA = new ProcessScope("window-A-" + Guid.NewGuid().ToString("N"));
        var scopeB = new ProcessScope("window-B-" + Guid.NewGuid().ToString("N"));
        try
        {
            var aTask = ProcessRunner.RunAsync(Py("import time; time.sleep(30)"), default, TimeSpan.FromSeconds(60), scopeA);
            var bTask = ProcessRunner.RunAsync(Py("import time; time.sleep(30)"), default, TimeSpan.FromSeconds(60), scopeB);
            check(WaitUntil(() => scopeA.Count == 1 && scopeB.Count == 1, 10000), "dual-window scopes each own one live child");
            check(!aTask.IsCompleted && !bTask.IsCompleted, "dual-window children are running");
            check(ProcessRegistry.Count == 0, "owned children are not double-counted in the global registry");

            var closedA = scopeA.Close();
            check(closedA == 1, "closing window A kills exactly its one owned process");
            check(WaitQuietly(aTask, 10000), "window A child exits after its scope closes");
            check(aTask.Status == TaskStatus.RanToCompletion && aTask.Result.ExitCode != 0, "window A child is reported as killed (non-zero exit)");
            check(scopeA.Count == 0 && scopeA.IsClosed, "window A scope is empty and closed");
            check(scopeB.Count == 1, "window B scope still owns its child after window A closed");
            check(IsAliveQuietly(bTask), "window B child is still running after window A closed");

            var rejected = false;
            try { ProcessRunner.Run(Py("print('never')"), default, TimeSpan.FromSeconds(5), scopeA); }
            catch (OperationCanceledException) { rejected = true; }
            check(rejected, "a closed window scope rejects new processes");
            check(scopeA.Count == 0, "rejected late start leaves no registration in the closed scope");

            var closedB = scopeB.Close();
            check(closedB == 1, "closing window B kills its own process");
            check(WaitQuietly(bTask, 10000), "window B child exits after its scope closes");
            check(scopeB.Count == 0, "window B scope is empty after close");
        }
        finally
        {
            try { if (!scopeA.IsClosed) scopeA.Close(); } catch { }
            try { if (!scopeB.IsClosed) scopeB.Close(); } catch { }
        }

        // 并发竞态：多个起步与 Close 同时发生也不得留下属于已关范围的活进程。
        var scopeC = new ProcessScope("window-C-" + Guid.NewGuid().ToString("N"));
        try
        {
            var tasks = new List<Task<ProcessRunResult>>();
            for (var i = 0; i < 6; i++) tasks.Add(ProcessRunner.RunAsync(Py("import time; time.sleep(30)"), default, TimeSpan.FromSeconds(60), scopeC));
            scopeC.Close();
            var settled = false;
            try { settled = Task.WaitAll(tasks.Cast<Task>().ToArray(), 15000); }
            catch (AggregateException) { settled = tasks.All(t => t.IsCompleted); }
            check(settled && tasks.All(t => t.IsCompleted), "racing starts all settle after their scope closes");
            var empty = WaitUntil(() => scopeC.Count == 0, 3000);
            check(empty && scopeC.IsClosed, "start/close race leaves no live child in the closed scope");
            check(tasks.All(t => t.IsCanceled || t.IsFaulted || (t.IsCompletedSuccessfully && t.Result.ExitCode != 0)), "the race yields killed or rejected children, never a live success");
        }
        finally
        {
            try { scopeC.Close(); } catch { }
        }
    }
}
