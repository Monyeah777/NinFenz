namespace NFStudio.App.Core.Domain.Regression;

/// <summary>A-02：RegressionPage 的 typed 状态。页面经 RegressionService 直接发起核心调用、RegressionViewParser 在边界转 typed；当前报告由本 VM 持有。</summary>
public sealed class RegressionPageViewModel
{
    public RegressionReportSnapshot? CurrentReport { get; private set; }

    /// <summary>ShowReport 的状态切换：当前报告快照（含保存时原样回传的原始对象）。</summary>
    public void ApplyReport(RegressionReportSnapshot report)
    {
        ArgumentNullException.ThrowIfNull(report);
        CurrentReport = report;
    }

    /// <summary>ClearDisplay：忘掉当前报告。</summary>
    public void Reset() => CurrentReport = null;
}
