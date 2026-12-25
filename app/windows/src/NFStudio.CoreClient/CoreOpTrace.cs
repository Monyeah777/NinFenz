using System.Diagnostics;

namespace NFStudio.CoreClient;

/// <summary>I-01：core op 结构化观测接收器；由 App.Core 的诊断层注册，CoreClient 不反向依赖 App.Core。</summary>
public interface ICoreOpObserver
{
    void OnOpStart(string opId, string op, string opName);
    void OnOpEnd(string opId, string op, string opName, double durationMs, bool ok, string errorCode, int exit);
}

/// <summary>I-01：CoreClient 统一出口的 op 观测钩子（op_id / duration / ok / error_code）。</summary>
public static class CoreOpTrace
{
    private static readonly string ProcessTag = Guid.NewGuid().ToString("N")[..8];
    private static long _sequence;
    private static ICoreOpObserver? _observer;

    /// <summary>诊断层注册的观测器；未注册时 CoreClient 只返回响应，不产生额外依赖。</summary>
    public static ICoreOpObserver? Observer
    {
        get => Volatile.Read(ref _observer);
        set => Volatile.Write(ref _observer, value);
    }

    /// <summary>每次调用唯一的 op_id（跨进程/线程不重复）。</summary>
    public static string NextOpId() => "op-" + ProcessTag + "-" + Interlocked.Increment(ref _sequence).ToString("x8");

    public static void NotifyStart(string opId, string op)
    {
        var observer = Observer;
        if (observer is null) return;
        try { observer.OnOpStart(opId, op, op); }
        catch (Exception ex) { Debug.WriteLine("CoreOpTrace.Start: " + ex.Message); }
    }

    public static void NotifyEnd(string opId, string op, double durationMs, bool ok, string errorCode, int exit)
    {
        var observer = Observer;
        if (observer is null) return;
        try { observer.OnOpEnd(opId, op, op, durationMs, ok, errorCode, exit); }
        catch (Exception ex) { Debug.WriteLine("CoreOpTrace.End: " + ex.Message); }
    }
}
