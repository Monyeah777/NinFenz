using NFStudio.CoreClient;

namespace NFStudio.App.Core;

/// <summary>I-01：把 CoreClient 统一出口的 op 观测转成 StartupDiag 事件；同一操作内经 Mark 写的事件继承 op_id。</summary>
internal sealed class CoreOpDiagnostics : ICoreOpObserver
{
    public static readonly CoreOpDiagnostics Instance = new();
    private static readonly AsyncLocal<OpScope?> Ambient = new();

    private sealed class OpScope
    {
        public string OpId { get; set; } = "";
        public OpScope? Parent { get; set; }
    }

    /// <summary>当前异步上下文里正在执行的 core op id；不在 op 内时为 null。</summary>
    public static string? CurrentOpId
    {
        get
        {
            var scope = Ambient.Value;
            return scope is null ? null : scope.OpId;
        }
    }

    public void OnOpStart(string opId, string op, string opName)
    {
        var previous = Ambient.Value;
        Ambient.Value = new OpScope { OpId = opId, Parent = previous };
        StartupDiag.CoreOpStarted(opId, op, opName);
    }

    public void OnOpEnd(string opId, string op, string opName, double durationMs, bool ok, string errorCode, int exit)
    {
        try { StartupDiag.CoreOpCompleted(opId, op, opName, durationMs, ok, errorCode, exit); }
        finally
        {
            var scope = Ambient.Value;
            if (scope is not null && scope.OpId == opId) Ambient.Value = scope.Parent;
        }
    }
}
