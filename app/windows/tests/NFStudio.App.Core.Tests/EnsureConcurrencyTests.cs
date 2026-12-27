using System.Diagnostics;
using NFStudio.App;

namespace NFStudio.App.Core.Tests;

/// <summary>SR-20：启动/重试 Ensure 的并发行为——同步 Ensure 不等 Gate，超时取消后的重试不新起等锁线程。</summary>
internal static class EnsureConcurrencyTests
{
    public static void Run(Action<bool, string> check)
    {
        var initial = ServiceGraph.Snapshot();
        var previousHome = Environment.GetEnvironmentVariable("NFSTUDIO_HOME");
        var previousDll = Environment.GetEnvironmentVariable("NF_CORE_DLL");
        var previousSlow = Environment.GetEnvironmentVariable("NFSTUDIO_FAULT_SLOW_CORE_MS");
        var previousBlock = Environment.GetEnvironmentVariable("NFSTUDIO_FAULT_BLOCKING_CORE_MS");
        var previousFail = Environment.GetEnvironmentVariable("NFSTUDIO_FAULT_FAIL_ONCE");
        var tempHome = Path.Combine(AppContext.BaseDirectory, "nf-ensure-race-" + Guid.NewGuid().ToString("N"));
        try
        {
            Directory.CreateDirectory(tempHome);
            Environment.SetEnvironmentVariable("NFSTUDIO_HOME", tempHome);
            Environment.SetEnvironmentVariable("NF_CORE_DLL", Path.Combine(tempHome, "missing-" + Guid.NewGuid().ToString("N") + ".dll"));
            Environment.SetEnvironmentVariable("NFSTUDIO_FAULT_SLOW_CORE_MS", null);
            Environment.SetEnvironmentVariable("NFSTUDIO_FAULT_FAIL_ONCE", null);
            Environment.SetEnvironmentVariable("NFSTUDIO_FAULT_BLOCKING_CORE_MS", "1500");
            ServiceGraph.Publish(new ServiceCatalog());

            var attemptsBefore = AppServices.EnsureAttemptsForTest;
            var first = AppServices.EnsureAsync();
            var started = SpinWait.SpinUntil(() => AppServices.EnsureAttemptsForTest == attemptsBefore + 1, 5000);
            check(started, "SR-20: background ensure attempt started");
            Thread.Sleep(200);

            var sw = Stopwatch.StartNew();
            var syncResult = AppServices.Ensure();
            sw.Stop();
            check(!syncResult, "SR-20: sync Ensure returns false while a background load holds the gate");
            check(sw.ElapsedMilliseconds < 500, "SR-20: sync Ensure does not block on Gate (ms=" + sw.ElapsedMilliseconds + ")");
            check(ServiceGraph.Snapshot().ErrorStage == "loading", "SR-20: sync Ensure publishes an explicit loading state while busy");

            AppServices.CancelEnsure();
            var retry1 = AppServices.EnsureAsync();
            var retry2 = AppServices.EnsureAsync();
            check(ReferenceEquals(retry1, retry2), "SR-20: retries while the cancelled load drains coalesce to one queued attempt");
            check(AppServices.EnsureAttemptsForTest == attemptsBefore + 1, "SR-20: retry during drain does not start a new load/blocked thread yet");
            Environment.SetEnvironmentVariable("NFSTUDIO_FAULT_BLOCKING_CORE_MS", null);

            check(SpinWait.SpinUntil(() => retry1.IsCompleted, 10000), "SR-20: queued retry completes after the cancelled load drains");
            check(AppServices.EnsureAttemptsForTest == attemptsBefore + 2, "SR-20: exactly one new attempt starts after the cancelled load drains");
            check(first.IsCompleted && retry1.IsCompleted && !retry1.IsCanceled && retry1.Status == TaskStatus.RanToCompletion, "SR-20: first cancelled attempt and chained retry both finish as completed tasks");
            check(retry1.Result == false && ServiceGraph.Snapshot().ErrorStage == "missing", "SR-20: chained retry reports the real missing-core failure");

            var attemptsAfterFailure = AppServices.EnsureAttemptsForTest;
            sw.Restart();
            var afterFailure = AppServices.Ensure();
            sw.Stop();
            check(!afterFailure && sw.ElapsedMilliseconds < 500, "SR-20: sync Ensure after a failed background attempt returns promptly");
            check(AppServices.EnsureAttemptsForTest == attemptsAfterFailure, "SR-20: sync Ensure does not start a duplicate load after a background attempt exists");
        }
        catch (Exception ex)
        {
            check(false, "SR-20 Ensure concurrency test threw: " + ex.GetType().Name + ": " + ex.Message);
        }
        finally
        {
            ServiceGraph.Publish(initial);
            Environment.SetEnvironmentVariable("NFSTUDIO_HOME", previousHome);
            Environment.SetEnvironmentVariable("NF_CORE_DLL", previousDll);
            Environment.SetEnvironmentVariable("NFSTUDIO_FAULT_SLOW_CORE_MS", previousSlow);
            Environment.SetEnvironmentVariable("NFSTUDIO_FAULT_BLOCKING_CORE_MS", previousBlock);
            Environment.SetEnvironmentVariable("NFSTUDIO_FAULT_FAIL_ONCE", previousFail);
            try { if (Directory.Exists(tempHome)) Directory.Delete(tempHome, true); } catch { }
        }
    }
}
