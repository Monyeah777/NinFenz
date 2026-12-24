namespace NFStudio.App.Core.Domain.Diff;

/// <summary>A-02：DiffPage 读/展示路径的 typed view（只承载核心返回值，不复制对齐/Myers/回源规则）。
/// 文本字段保留旧 PageUi.S 的取值形态：缺键/null 为空串，字符串取原文，其它 JSON 值取紧凑文本。</summary>
public sealed record DiffSourceRef
{
    public string Kind { get; init; } = "";
    public string Ref { get; init; } = "";
    public string Path { get; init; } = "";
    public string Locator { get; init; } = "";
}

/// <summary>一条 before/after 侧文本与来源引用。</summary>
public sealed record DiffSide
{
    public string Digest { get; init; } = "";
    public string Key { get; init; } = "";
    public string Ordinal { get; init; } = "";
    public string Text { get; init; } = "";
    public IReadOnlyList<DiffSourceRef> SourceRefs { get; init; } = Array.Empty<DiffSourceRef>();

    /// <summary>旧 RefsBrief：仅 source_refs 为数组时列对象条目，用 " | " 连接。</summary>
    public string SourceRefsBrief
    {
        get
        {
            var parts = new List<string>();
            foreach (var r in SourceRefs) parts.Add(r.Kind + ":" + r.Ref + " @ " + r.Path + " " + r.Locator);
            return string.Join(" | ", parts);
        }
    }
}

public sealed record DiffLine
{
    public string Op { get; init; } = "";
    public string Text { get; init; } = "";
}

public sealed record DiffHunk
{
    public string AStart { get; init; } = "";
    public string ACount { get; init; } = "";
    public string BStart { get; init; } = "";
    public string BCount { get; init; } = "";
    public IReadOnlyList<DiffLine> Lines { get; init; } = Array.Empty<DiffLine>();
}

public sealed record DiffLineStats
{
    public string Added { get; init; } = "";
    public string Removed { get; init; } = "";
}

/// <summary>line_diff：Stats 只在 stats 为对象时存在（列表行读取 added/removed）；StatsText 是旧 S(stats) 的文本。</summary>
public sealed record DiffLineDiff
{
    public string Algorithm { get; init; } = "";
    public string Exact { get; init; } = "";
    public string Context { get; init; } = "";
    public string StatsText { get; init; } = "";
    public DiffLineStats? Stats { get; init; }
    public IReadOnlyList<DiffHunk> Hunks { get; init; } = Array.Empty<DiffHunk>();
}

public sealed record DiffChange
{
    public string Id { get; init; } = "";
    public string Kind { get; init; } = "";
    public string Path { get; init; } = "";
    public string State { get; init; } = "";
    public DiffSide? Before { get; init; }
    public DiffSide? After { get; init; }
    public DiffLineDiff? LineDiff { get; init; }

    public string StatsAdded => LineDiff?.Stats?.Added ?? "";
    public string StatsRemoved => LineDiff?.Stats?.Removed ?? "";
}

public sealed record DiffSummary
{
    public string Changed { get; init; } = "";
    public string Added { get; init; } = "";
    public string Removed { get; init; } = "";
    public string Identical { get; init; } = "";
    public string TotalChanges { get; init; } = "";
    public string LineStatsAdded { get; init; } = "";
    public string LineStatsRemoved { get; init; } = "";
    public string LineStatsEqual { get; init; } = "";
    public string UnitsFrom { get; init; } = "";
    public string UnitsTo { get; init; } = "";
    public string FirstChange { get; init; } = "";
}

public sealed record DiffInputSide
{
    public string Kind { get; init; } = "";
    public string Ref { get; init; } = "";
    public string Form { get; init; } = "";
    public string Units { get; init; } = "";
    public string Digest { get; init; } = "";
}

public sealed record DiffInputs
{
    public DiffInputSide? From { get; init; }
    public DiffInputSide? To { get; init; }
}

public sealed record DiffAlign
{
    public string Strategy { get; init; } = "";
    public string Key { get; init; } = "";
    public string Note { get; init; } = "";
}

/// <summary>nf-assembly-diff/1 报告。RawJson 保留核心返回原文，diff-save 用它原样回传（不丢未展示字段）。</summary>
public sealed record DiffReport
{
    public string Id { get; init; } = "";
    public string ReportDigest { get; init; } = "";
    public string CreatedAt { get; init; } = "";
    public DiffSummary? Summary { get; init; }
    public DiffInputs? Inputs { get; init; }
    public DiffAlign? Align { get; init; }
    public IReadOnlyList<DiffChange> Changes { get; init; } = Array.Empty<DiffChange>();

    /// <summary>旧判断：changes 是数组且元素数 &gt; 0 才走逐条/相同分支（非对象元素也计入）。</summary>
    public bool HasChangeEntries { get; init; }

    /// <summary>旧 source 缺省 change：仅 changes[0] 为对象时取其 id，否则空。</summary>
    public string FirstChangeId { get; init; } = "";

    internal string RawJson { get; init; } = "";
}

public sealed record DiffInvalidFile
{
    public string Path { get; init; } = "";
    public string Code { get; init; } = "";
    public string Message { get; init; } = "";
}

public sealed record DiffReportRow
{
    public string Id { get; init; } = "";
    public string Valid { get; init; } = "";
    public string IssuesCount { get; init; } = "";
    public DiffInputSide? From { get; init; }
    public DiffInputSide? To { get; init; }
    public DiffSummary? Summary { get; init; }
    public string ReportDigest { get; init; } = "";
    public string CreatedAt { get; init; } = "";
    public string Path { get; init; } = "";
}

public sealed record DiffReportListView
{
    public string Count { get; init; } = "";
    public int InvalidCount { get; init; }
    public IReadOnlyList<DiffReportRow> Reports { get; init; } = Array.Empty<DiffReportRow>();
    public IReadOnlyList<DiffInvalidFile> Invalid { get; init; } = Array.Empty<DiffInvalidFile>();
}

public sealed record DiffIssue
{
    public string Path { get; init; } = "";
    public string Code { get; init; } = "";
    public string Message { get; init; } = "";
    public string Fix { get; init; } = "";
}

public sealed record DiffVerifyInput
{
    public string Side { get; init; } = "";
    public string Resolved { get; init; } = "";
    public string Match { get; init; } = "";
    public string Recorded { get; init; } = "";
    public string Current { get; init; } = "";
    public string Error { get; init; } = "";
}

public sealed record DiffVerifyView
{
    public string ReportId { get; init; } = "";
    public string Valid { get; init; } = "";
    public string Current { get; init; } = "";
    public string Stale { get; init; } = "";
    public string ReportDigest { get; init; } = "";
    public string RecomputedDigest { get; init; } = "";
    public string VerifyDigest { get; init; } = "";
    public IReadOnlyList<DiffVerifyInput> InputsChecked { get; init; } = Array.Empty<DiffVerifyInput>();
    public IReadOnlyList<DiffIssue> Issues { get; init; } = Array.Empty<DiffIssue>();
}

public sealed record DiffSaveView
{
    public string Path { get; init; } = "";
    public string ReportId { get; init; } = "";
    public string Already { get; init; } = "";
    public string ReportDigest { get; init; } = "";
}

public sealed record DiffChosen
{
    public string Kind { get; init; } = "";
    public string Ref { get; init; } = "";
}

public sealed record DiffAcceptView
{
    public string Id { get; init; } = "";
    public string ReportId { get; init; } = "";
    public string ReportDigest { get; init; } = "";
    public string Side { get; init; } = "";
    public DiffChosen? Chosen { get; init; }
    public string AcceptedBy { get; init; } = "";
    public string At { get; init; } = "";
    public string AcceptDigest { get; init; } = "";
}

public sealed record DiffAcceptPointer
{
    public string AcceptanceId { get; init; } = "";
    public string Side { get; init; } = "";
    public string ReportId { get; init; } = "";
    public DiffChosen? Chosen { get; init; }
    public string At { get; init; } = "";
    public string AcceptedBy { get; init; } = "";
}

public sealed record DiffAcceptCurrent
{
    public string Valid { get; init; } = "";
    public DiffAcceptPointer? Pointer { get; init; }
}

public sealed record DiffAcceptRow
{
    public string Id { get; init; } = "";
    public string Valid { get; init; } = "";
    public string IssuesCount { get; init; } = "";
    public string ReportId { get; init; } = "";
    public string Side { get; init; } = "";
    public string AcceptedBy { get; init; } = "";
    public string At { get; init; } = "";
    public string Path { get; init; } = "";
}

public sealed record DiffAcceptanceListView
{
    public string Count { get; init; } = "";
    public int InvalidCount { get; init; }
    public DiffAcceptCurrent? Current { get; init; }
    public IReadOnlyList<DiffAcceptRow> Acceptances { get; init; } = Array.Empty<DiffAcceptRow>();
    public IReadOnlyList<DiffInvalidFile> Invalid { get; init; } = Array.Empty<DiffInvalidFile>();
}

public sealed record DiffSourceSummary
{
    public string Total { get; init; } = "";
    public string Fresh { get; init; } = "";
    public string Stale { get; init; } = "";
    public string Missing { get; init; } = "";
}

public sealed record DiffSourceItem
{
    public string State { get; init; } = "";
    public string Side { get; init; } = "";
    public string Kind { get; init; } = "";
    public string Ref { get; init; } = "";
    public string Path { get; init; } = "";
    public string Locator { get; init; } = "";
    public string Digest { get; init; } = "";
    public string Actual { get; init; } = "";
    public string Excerpt { get; init; } = "";
}

public sealed record DiffSourceView
{
    public string ChangeId { get; init; } = "";
    public string Kind { get; init; } = "";
    public string Path { get; init; } = "";
    public string State { get; init; } = "";
    public string SourceDigest { get; init; } = "";
    public DiffSourceSummary? Summary { get; init; }
    public IReadOnlyList<DiffSourceItem> Sources { get; init; } = Array.Empty<DiffSourceItem>();
    public IReadOnlyList<DiffIssue> Issues { get; init; } = Array.Empty<DiffIssue>();
}
