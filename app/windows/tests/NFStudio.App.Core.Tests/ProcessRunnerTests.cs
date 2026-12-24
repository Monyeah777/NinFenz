using System.Diagnostics;
using NFStudio.App.Core;

namespace NFStudio.App.Core.Tests;

/// <summary>A-06：ProcessRunner 超时杀树/取消杀树/正常退出清理 + ProcessRegistry 计数。</summary>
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
        }
        catch (Exception ex)
        {
            check(false, "ProcessRunner tests crashed: " + ex.Message);
        }
    }
}
