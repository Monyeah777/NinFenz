using System.Diagnostics;

namespace NFStudio.App.Core;

/// <summary>A-06：RunAsync 的返回。TimedOut 表示达到超时后已杀进程树；调用方据情况报 NF-E-005。</summary>
public sealed record ProcessRunResult(int ExitCode, string StdOut, string StdErr, bool TimedOut);

/// <summary>A-06：全局子进程登记。最后一个主窗口关闭时 KillAll 杀整棵进程树，避免孤儿 python/core 进程。</summary>
public static class ProcessRegistry
{
    private static readonly object Gate = new();
    private static readonly HashSet<Process> Live = new();

    public static int Count { get { lock (Gate) return Live.Count; } }

    internal static void Add(Process p) { lock (Gate) Live.Add(p); }
    internal static void Remove(Process p) { lock (Gate) Live.Remove(p); }

    public static int KillAll()
    {
        Process[] snapshot;
        lock (Gate) { snapshot = Live.ToArray(); Live.Clear(); }
        var n = 0;
        foreach (var p in snapshot)
        {
            try { if (!p.HasExited) { p.Kill(entireProcessTree: true); n++; } }
            catch (Exception ex) { Debug.WriteLine("ProcessRegistry.KillAll: " + ex.Message); }
            finally { p.Dispose(); }
        }
        return n;
    }
}

/// <summary>A-06：带超时+取消的子进程 Runner；超时/取消都会 Kill(entireProcessTree:true)。</summary>
public static class ProcessRunner
{
    public static async Task<ProcessRunResult> RunAsync(ProcessStartInfo psi, CancellationToken ct = default, TimeSpan? timeout = null)
    {
        using var proc = new Process { StartInfo = psi };
        if (!proc.Start()) throw new InvalidOperationException("无法启动子进程：" + psi.FileName);
        ProcessRegistry.Add(proc);
        try
        {
            var stdoutTask = proc.StandardOutput.ReadToEndAsync();
            var stderrTask = proc.StandardError.ReadToEndAsync();
            using var linked = CancellationTokenSource.CreateLinkedTokenSource(ct);
            linked.CancelAfter(timeout ?? TimeSpan.FromSeconds(180));
            try { await proc.WaitForExitAsync(linked.Token).ConfigureAwait(false); }
            catch (OperationCanceledException) when (!ct.IsCancellationRequested)
            {
                KillTree(proc);
                return new ProcessRunResult(-1, "", "", true);
            }
            catch (OperationCanceledException)
            {
                KillTree(proc);
                throw;
            }
            return new ProcessRunResult(proc.ExitCode, await stdoutTask.ConfigureAwait(false), await stderrTask.ConfigureAwait(false), false);
        }
        finally { ProcessRegistry.Remove(proc); }
    }

    /// <summary>同步服务桥接用；实现与 RunAsync 相同。</summary>
    public static ProcessRunResult Run(ProcessStartInfo psi, CancellationToken ct = default, TimeSpan? timeout = null) =>
        RunAsync(psi, ct, timeout).GetAwaiter().GetResult();

    private static void KillTree(Process proc)
    {
        try
        {
            if (!proc.HasExited)
            {
                proc.Kill(entireProcessTree: true);
                proc.WaitForExit(5000);
            }
        }
        catch (Exception ex) { Debug.WriteLine("ProcessRunner kill: " + ex.Message); }
    }
}
