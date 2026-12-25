namespace NFStudio.App.Core.Domain.EvidenceGap;

/// <summary>A-02：EvidenceGapPage 的 typed 状态：最近展示的报告（供缺口列表选中后取 fix_target）、
/// 最近一次清单与补源结果。旧页只有 `_lastReport` 需要跨回调保持；其余 typed 视图按展示节奏替换。
/// 不接触 JSON 或 XAML、不发服务调用、不保留原始响应。</summary>
public sealed class EvidenceGapPageViewModel
{
    public EvidenceGapReportView? CurrentReport { get; private set; }
    public EvidenceGapListView? Listing { get; private set; }
    public EvidenceGapLinkResultView? LinkResult { get; private set; }

    /// <summary>旧 RenderReport：记录最近展示的报告（null 结果也覆盖，与旧 `_lastReport` 赋值一致）。</summary>
    public void AcceptReport(EvidenceGapReportView? report) => CurrentReport = report;

    public void AcceptListing(EvidenceGapListView? listing) => Listing = listing;

    public void AcceptLink(EvidenceGapLinkResultView? link) => LinkResult = link;

    /// <summary>旧 OnGapSelected：取最近报告 gaps 的越界/无报告都返回 null（调用方直接 return）。</summary>
    public EvidenceGapGapView? GapAt(int index)
    {
        var gaps = CurrentReport?.Gaps;
        if (gaps is null || index < 0 || index >= gaps.Count) return null;
        return gaps[index];
    }

    public void Clear()
    {
        CurrentReport = null;
        Listing = null;
        LinkResult = null;
    }
}
