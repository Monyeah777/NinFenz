namespace NFStudio.App.Core.Domain.Diff;

/// <summary>A-02：DiffPage 的 typed 状态。页面持有本 VM：CurrentReport / Changes 是唯一读面；
/// 报告 id 与回源缺省 change id 的旧判定规则在这里。网络调用由页面经 DiffService 发起、DiffViewParser 在边界转 typed。</summary>
public sealed class DiffPageViewModel
{
    public DiffReport? CurrentReport { get; private set; }
    public IReadOnlyList<DiffChange> Changes { get; private set; } = Array.Empty<DiffChange>();

    /// <summary>ShowReport 的状态切换：当前报告与其对象型 changes 项；与旧 _currentReport/_changes 等价。</summary>
    public void ApplyReport(DiffReport report)
    {
        ArgumentNullException.ThrowIfNull(report);
        CurrentReport = report;
        Changes = report.Changes;
    }

    /// <summary>ClearDisplay：忘掉当前报告与逐条项。</summary>
    public void Reset()
    {
        CurrentReport = null;
        Changes = Array.Empty<DiffChange>();
    }

    /// <summary>旧 CurrentReportId：输入框 trim 后非空优先，否则当前报告 id。</summary>
    public string CurrentReportId(string? typedReportId)
    {
        var trimmed = (typedReportId ?? "").Trim();
        return trimmed.Length > 0 ? trimmed : CurrentReport?.Id ?? "";
    }

    /// <summary>旧 OnSource 的缺省 change：输入框 trim 后非空优先，否则仅取 changes[0] 为对象时的 id。</summary>
    public string ResolveChangeId(string? typedChangeId)
    {
        var trimmed = (typedChangeId ?? "").Trim();
        return trimmed.Length > 0 ? trimmed : CurrentReport?.FirstChangeId ?? "";
    }
}
