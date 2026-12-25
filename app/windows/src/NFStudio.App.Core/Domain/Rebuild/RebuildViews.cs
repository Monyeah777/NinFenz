namespace NFStudio.App.Core.Domain.Rebuild;

/// <summary>A-02：RebuildPage 读/展示路径的 typed view（只承载核心返回值，不复算 digest/摘要/结论）。
/// 文本字段保留旧 PageUi.S 的取值形态：缺键/null 为空串，字符串取原文，其它 JSON 值取紧凑文本。</summary>
public sealed record RebuildPairView
{
    /// <summary>旧 Pair 只接受对象条目；非对象条目渲染成 ∅。</summary>
    public bool IsObject { get; init; }
    public string Digest { get; init; } = "";
    public string Bytes { get; init; } = "";
}

public sealed record RebuildFirstDiffView
{
    public string Offset { get; init; } = "";
    public string Line { get; init; } = "";
    public string Encoding { get; init; } = "";
    public string Truncated { get; init; } = "";
    public string Old { get; init; } = "";
    public string New { get; init; } = "";
}

public sealed record RebuildEntryView
{
    public string State { get; init; } = "";
    public string Kind { get; init; } = "";
    public string Key { get; init; } = "";
    public string Slot { get; init; } = "";
    public string Path { get; init; } = "";
    public string RelativePath { get; init; } = "";
    public RebuildPairView Old { get; init; } = new();
    public RebuildPairView New { get; init; } = new();
    /// <summary>null 表示旧代码的 first_diff 对象判断不成立（缺键/null/非对象）。</summary>
    public RebuildFirstDiffView? FirstDiff { get; init; }
}

public sealed record RebuildBlockerView
{
    public string Code { get; init; } = "";
    public string Path { get; init; } = "";
    public string Slot { get; init; } = "";
    public string Message { get; init; } = "";
    public string Fix { get; init; } = "";
}

public sealed record RebuildReportSummaryView
{
    public string Total { get; init; } = "";
    public string Equal { get; init; } = "";
    public string Different { get; init; } = "";
    public string Missing { get; init; } = "";
    public string Extra { get; init; } = "";
    public string Slot { get; init; } = "";
    public string File { get; init; } = "";
    public string Output { get; init; } = "";
}

public sealed record RebuildIsolationView
{
    public string Temp { get; init; } = "";
    public string TempRootCleaned { get; init; } = "";
    public string OriginalUnchanged { get; init; } = "";
}

public sealed record RebuildRunRefView
{
    public string RunId { get; init; } = "";
    public string Revision { get; init; } = "";
    public string RunDir { get; init; } = "";
}

public sealed record RebuildReportView
{
    public string Id { get; init; } = "";
    public string Verdict { get; init; } = "";
    public string ReportDigest { get; init; } = "";
    public string OrderId { get; init; } = "";
    public string BaselineManifestDigest { get; init; } = "";
    public string RebuildManifestDigest { get; init; } = "";
    public RebuildReportSummaryView Summary { get; init; } = new();
    public RebuildIsolationView Isolation { get; init; } = new();
    public RebuildRunRefView RunRef { get; init; } = new();
    public IReadOnlyList<RebuildEntryView> Entries { get; init; } = Array.Empty<RebuildEntryView>();
    public IReadOnlyList<RebuildBlockerView> Blockers { get; init; } = Array.Empty<RebuildBlockerView>();
    /// <summary>原样回传核心报告对象的写回边界（RebuildService.Save 既有签名需要 JSON 对象）。</summary>
    public RebuildReportPayload Payload { get; init; } = RebuildReportPayload.FromRaw("{}");
}

public sealed record RebuildReportRowView
{
    public string Id { get; init; } = "";
    public string Verdict { get; init; } = "";
    public string Valid { get; init; } = "";
    public string IssuesCount { get; init; } = "";
    public string OrderId { get; init; } = "";
    public string RunId { get; init; } = "";
    public string ReportDigest { get; init; } = "";
    public string Path { get; init; } = "";
}

public sealed record RebuildInvalidReportRowView
{
    public string Id { get; init; } = "";
    public string Code { get; init; } = "";
    public string Message { get; init; } = "";
}

public sealed record RebuildReportListView
{
    public string Count { get; init; } = "";
    public string Root { get; init; } = "";
    public IReadOnlyList<RebuildReportRowView> Reports { get; init; } = Array.Empty<RebuildReportRowView>();
    public IReadOnlyList<RebuildInvalidReportRowView> Invalid { get; init; } = Array.Empty<RebuildInvalidReportRowView>();
}

public sealed record RebuildVerifyIssueView
{
    public string Code { get; init; } = "";
    public string Path { get; init; } = "";
    public string Message { get; init; } = "";
    public string Fix { get; init; } = "";
}

public sealed record RebuildVerifyView
{
    public string Ok { get; init; } = "";
    /// <summary>旧 Truth(v["ok"]) 的严格布尔语义（JSON true 或字符串 true，大小写不敏感）。</summary>
    public bool IsOk { get; init; }
    public string Valid { get; init; } = "";
    public string ReportId { get; init; } = "";
    public string ReportVerdict { get; init; } = "";
    public string DigestMatch { get; init; } = "";
    public string IdMatch { get; init; } = "";
    public string SchemaOk { get; init; } = "";
    public string SummaryOk { get; init; } = "";
    public string VerdictOk { get; init; } = "";
    public string EntriesChecked { get; init; } = "";
    public string EvidenceChecked { get; init; } = "";
    public string ReportDigest { get; init; } = "";
    public string ComputedDigest { get; init; } = "";
    public string VerifyDigest { get; init; } = "";
    public IReadOnlyList<RebuildVerifyIssueView> Issues { get; init; } = Array.Empty<RebuildVerifyIssueView>();
}

public sealed record RebuildSaveView
{
    public string Path { get; init; } = "";
    public string Already { get; init; } = "";
    public string ReportDigest { get; init; } = "";
}
