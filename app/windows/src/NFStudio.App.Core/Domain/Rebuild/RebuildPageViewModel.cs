namespace NFStudio.App.Core.Domain.Rebuild;

/// <summary>A-02：RebuildPage 的 typed 状态。Report 是页面唯一读面（旧 _report）；
/// EntryRows 与旧 _entryRows 一样按 entries 中对象条目的顺序对齐 EntriesList 的行（旧 _entryRows）。
/// VM 不发服务调用、不碰 UI、不保留原始 JSON 节点；Payload 由 typed report 自带。</summary>
public sealed class RebuildPageViewModel
{
    public RebuildReportView? Report { get; private set; }
    public IReadOnlyList<RebuildEntryView> EntryRows { get; private set; } = Array.Empty<RebuildEntryView>();

    /// <summary>旧 ClearDisplay 里 _report = null; _entryRows.Clear()。</summary>
    public void Clear()
    {
        Report = null;
        EntryRows = Array.Empty<RebuildEntryView>();
    }

    /// <summary>旧 ShowReport 里 _report = o; _entryRows 收 entries 对象条目。</summary>
    public void AcceptReport(RebuildReportView report)
    {
        ArgumentNullException.ThrowIfNull(report);
        Report = report;
        EntryRows = new List<RebuildEntryView>(report.Entries);
    }
}
