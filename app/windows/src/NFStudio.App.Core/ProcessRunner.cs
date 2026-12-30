using System.Diagnostics;

namespace NFStudio.App.Core;

/// <summary>A-06：RunAsync 的返回。TimedOut 表示达到超时后已杀进程树；调用方据情况报 NF-E-005。</summary>
public sealed record ProcessRunResult(int ExitCode, string StdOut, string StdErr, bool TimedOut);

/// <summary>A-06：按窗口/任务范围登记子进程。关闭一个范围只杀该范围的在飞进程树，不影响其它窗口；
/// Close 后拒绝新进程（迟到启动被立即杀掉，不泄漏）。</summary>
public sealed class ProcessScope
{
    private readonly object _gate = new();
    private readonly HashSet<Process> _live = new();
    private bool _closed;

    public ProcessScope(string name) { Name = name; ProcessRegistry.Track(this); }

    public string Name { get; }
    public int Count { get { lock (_gate) return _live.Count; } }
    public bool IsClosed { get { lock (_gate) return _closed; } }

    internal bool TryAdd(Process process)
    {
        lock (_gate)
        {
            if (_closed) return false;
            _live.Add(process);
            return true;
        }
    }

    internal void Remove(Process process) { lock (_gate) _live.Remove(process); }

    /// <summary>关闭这个范围：标记关闭并杀掉它拥有的在飞进程（不影响其它范围）。</summary>
    public int Close()
    {
        lock (_gate) _closed = true;
        var n = KillLive();
        ProcessRegistry.Untrack(this);
        return n;
    }

    /// <summary>杀本范围在飞进程但不关闭范围（KillAll 兜底/测试用）。</summary>
    public int KillLive()
    {
        Process[] snapshot;
        lock (_gate)
        {
            snapshot = new Process[_live.Count];
            _live.CopyTo(snapshot);
            _live.Clear();
        }
        return KillSnapshot(snapshot);
    }

    private static int KillSnapshot(Process[] snapshot)
    {
        var n = 0;
        foreach (var p in snapshot)
        {
            try { if (!p.HasExited) { p.Kill(entireProcessTree: true); n++; } }
            catch (Exception ex) { Debug.WriteLine("ProcessScope kill: " + ex.Message); }
        }
        return n;
    }
}

/// <summary>A-06：进程级兜底登记。每个窗口有自己的 ProcessScope；未指定 owner 的调用落在全局范围。
/// KillAll 只在最后一个窗口关闭（进程退出兜底）时调用，并关闭所有已登记范围。</summary>
public static class ProcessRegistry
{
    private static readonly object Gate = new();
    private static readonly List<ProcessScope> Scopes = new();
    internal static readonly ProcessScope Global = new("global");

    internal static void Track(ProcessScope scope) { lock (Gate) Scopes.Add(scope); }
    internal static void Untrack(ProcessScope scope) { lock (Gate) Scopes.Remove(scope); }

    public static int Count => Global.Count;
    internal static bool Add(Process p) => Global.TryAdd(p);
    internal static void Remove(Process p) => Global.Remove(p);

    public static int KillAll()
    {
        ProcessScope[] scopes;
        lock (Gate) scopes = Scopes.ToArray();
        var n = Global.KillLive();
        foreach (var scope in scopes) n += scope.Close();
        return n;
    }
}

/// <summary>A-06：带超时+取消的子进程 Runner；超时/取消都会 Kill(entireProcessTree:true)。</summary>
public static class ProcessRunner
{
    public static async Task<ProcessRunResult> RunAsync(ProcessStartInfo psi, CancellationToken ct = default, TimeSpan? timeout = null, ProcessScope? owner = null)
    {
        ArgumentNullException.ThrowIfNull(psi);
        ct.ThrowIfCancellationRequested();
        if (psi.UseShellExecute || !psi.RedirectStandardOutput || !psi.RedirectStandardError)
            throw new ArgumentException("ProcessRunner requires redirected stdout/stderr and UseShellExecute=false.", nameof(psi));
        // Validate the timeout before starting a child that may write files or invoke external tools.
        using var linked = CancellationTokenSource.CreateLinkedTokenSource(ct);
        linked.CancelAfter(timeout ?? TimeSpan.FromSeconds(180));
        linked.Token.ThrowIfCancellationRequested();
        var scope = owner ?? ProcessRegistry.Global;
        if (scope.IsClosed) throw new OperationCanceledException("process scope closed: " + scope.Name);
        using var proc = new Process { StartInfo = psi };
        if (!proc.Start()) throw new InvalidOperationException(CoreUxText.Get("UxCode_CoreB_ProcessRunner_001") + psi.FileName);
        if (!scope.TryAdd(proc))
        {
            KillTree(proc);
            throw new OperationCanceledException("process scope closed: " + scope.Name);
        }
        try
        {
            var stdoutTask = proc.StandardOutput.ReadToEndAsync(linked.Token);
            var stderrTask = proc.StandardError.ReadToEndAsync(linked.Token);
            try
            {
                await proc.WaitForExitAsync(linked.Token).ConfigureAwait(false);
                return new ProcessRunResult(proc.ExitCode, await stdoutTask.ConfigureAwait(false), await stderrTask.ConfigureAwait(false), false);
            }
            catch (OperationCanceledException) when (!ct.IsCancellationRequested)
            {
                KillTree(proc);
                await ObserveOutputAsync(stdoutTask, stderrTask).ConfigureAwait(false);
                return new ProcessRunResult(-1, "", "", true);
            }
            catch (OperationCanceledException)
            {
                KillTree(proc);
                await ObserveOutputAsync(stdoutTask, stderrTask).ConfigureAwait(false);
                throw;
            }
        }
        catch
        {
            // Configuration/stream failures after Start must not orphan a live child.
            KillTree(proc);
            throw;
        }
        finally { scope.Remove(proc); }
    }

    /// <summary>同步服务桥接用；实现与 RunAsync 相同。</summary>
    public static ProcessRunResult Run(ProcessStartInfo psi, CancellationToken ct = default, TimeSpan? timeout = null, ProcessScope? owner = null) =>
        RunAsync(psi, ct, timeout, owner).GetAwaiter().GetResult();

    private static async Task ObserveOutputAsync(Task<string> stdout, Task<string> stderr)
    {
        try { await Task.WhenAll(stdout, stderr).ConfigureAwait(false); }
        catch (Exception ex) when (ex is OperationCanceledException or IOException or ObjectDisposedException)
        { Debug.WriteLine("ProcessRunner output cancelled: " + ex.Message); }
    }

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
