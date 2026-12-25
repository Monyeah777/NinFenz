using System.Collections.Generic;

namespace NFStudio.App.Core.Domain.FormPreview;

/// <summary>A-02：preview 的 typed 读面。文本字段沿用旧 PageUi.S 语义（null/缺失为空，非字符串为紧凑 JSON 文本）。</summary>
public sealed class FormPreviewSourceLinkView
{
    public string Anchor { get; init; } = "";
    public string Kind { get; init; } = "";
    public string Ref { get; init; } = "";
    public string State { get; init; } = "";
    public string Citation { get; init; } = "";
    public string Label { get; init; } = "";
}

/// <summary>A-02：items[] 一条（blocks 形态与 list 形态共用同一数组）。</summary>
public sealed class FormPreviewItemView
{
    public string Ordinal { get; init; } = "";
    public string Role { get; init; } = "";
    public string Text { get; init; } = "";
    public string UnitId { get; init; } = "";
    public string Path { get; init; } = "";
    public string Status { get; init; } = "";
    public bool Resolved { get; init; }
    public bool Included { get; init; }
    public string Question { get; init; } = "";
    public string Answer { get; init; } = "";
    public IReadOnlyList<FormPreviewSourceLinkView> SourceLinks { get; init; } = Array.Empty<FormPreviewSourceLinkView>();
}

/// <summary>A-02：pages[].items[] 一张卡。</summary>
public sealed class FormPreviewCardView
{
    public string Role { get; init; } = "";
    public string Title { get; init; } = "";
    public string Text { get; init; } = "";
    public IReadOnlyList<FormPreviewSourceLinkView> SourceLinks { get; init; } = Array.Empty<FormPreviewSourceLinkView>();
}

/// <summary>A-02：cards 形态的一页。</summary>
public sealed class FormPreviewPageView
{
    public string PageIndex { get; init; } = "";
    public string PageNumber { get; init; } = "";
    public string PageCount { get; init; } = "";
    public string ItemCount { get; init; } = "";
    public string Title { get; init; } = "";
    public IReadOnlyList<FormPreviewCardView> Items { get; init; } = Array.Empty<FormPreviewCardView>();
}

/// <summary>A-02：export_parity.mismatch 对象（mismatch 非对象时为 null）。</summary>
public sealed class FormPreviewMismatchView
{
    public string AtChar { get; init; } = "";
    public string Expected { get; init; } = "";
    public string Actual { get; init; } = "";
}

/// <summary>A-02：export_parity 读面（aligned 只认严格 true）。</summary>
public sealed class FormPreviewParityView
{
    public bool Aligned { get; init; }
    public string Format { get; init; } = "";
    public string PreviewTextDigest { get; init; } = "";
    public string ExpectedTextDigest { get; init; } = "";
    public string ExportDigest { get; init; } = "";
    public FormPreviewMismatchView? Mismatch { get; init; }
}

/// <summary>A-02：preview.view 读面。</summary>
public sealed class FormPreviewKindView
{
    public string Kind { get; init; } = "";
    public string ItemCount { get; init; } = "";
    public string PageCapacity { get; init; } = "";
    public string PageCount { get; init; } = "";
    public bool Empty { get; init; }
}

/// <summary>A-02：preview-build/show 的 typed 结果。</summary>
public sealed class FormPreviewView
{
    public string Id { get; init; } = "";
    public string PreviewDigest { get; init; } = "";
    public string PreviewHtmlDigest { get; init; } = "";
    public string FormId { get; init; } = "";
    public string FormVersion { get; init; } = "";
    public string PreviewHtml { get; init; } = "";
    public FormPreviewKindView View { get; init; } = new();
    public FormPreviewParityView ExportParity { get; init; } = new();
    public int PagesArrayCount { get; init; }
    public IReadOnlyList<FormPreviewItemView> Items { get; init; } = Array.Empty<FormPreviewItemView>();
    public IReadOnlyList<FormPreviewPageView> Pages { get; init; } = Array.Empty<FormPreviewPageView>();
    public IReadOnlyList<FormPreviewSourceLinkView> SourceLinks { get; init; } = Array.Empty<FormPreviewSourceLinkView>();
}

/// <summary>A-02：verify/source 的 issues[] 一条。</summary>
public sealed class FormPreviewIssueView
{
    public string Severity { get; init; } = "";
    public string Code { get; init; } = "";
    public string Path { get; init; } = "";
    public string Message { get; init; } = "";
    public string Fix { get; init; } = "";
}

/// <summary>A-02：preview-source 的 links[] 一条。</summary>
public sealed class FormPreviewSourceLinkDetailView
{
    public string Anchor { get; init; } = "";
    public string Kind { get; init; } = "";
    public string Ref { get; init; } = "";
    public string Version { get; init; } = "";
    public string State { get; init; } = "";
    public string Path { get; init; } = "";
    public string Locator { get; init; } = "";
    public string Digest { get; init; } = "";
    public string CurrentDigest { get; init; } = "";
    public string Excerpt { get; init; } = "";
    public bool Resolved { get; init; }
}

/// <summary>A-02：preview-source 的 typed 结果。</summary>
public sealed class FormPreviewSourceResultView
{
    public string PreviewId { get; init; } = "";
    public string Anchor { get; init; } = "";
    public bool Resolved { get; init; }
    public IReadOnlyList<FormPreviewSourceLinkDetailView> Links { get; init; } = Array.Empty<FormPreviewSourceLinkDetailView>();
    public IReadOnlyList<FormPreviewIssueView> Issues { get; init; } = Array.Empty<FormPreviewIssueView>();
}

/// <summary>A-02：preview-verify 的 export_parity 读面（布尔只认严格 true）。</summary>
public sealed class FormPreviewVerifyParityView
{
    public bool Aligned { get; init; }
    public bool DigestsMatch { get; init; }
    public bool RecordedAligned { get; init; }
}

/// <summary>A-02：preview-verify 的 typed 结果。</summary>
public sealed class FormPreviewVerifyView
{
    public bool Valid { get; init; }
    public bool Stale { get; init; }
    public bool FreshnessChecked { get; init; }
    public bool PreviewDigestMatches { get; init; }
    public bool PreviewHtmlDigestMatches { get; init; }
    public bool IdMatches { get; init; }
    public string CurrentArtifactDigest { get; init; } = "";
    public string CurrentPreviewDigest { get; init; } = "";
    public string CurrentMatches { get; init; } = "";
    public FormPreviewVerifyParityView ExportParity { get; init; } = new();
    public IReadOnlyList<FormPreviewIssueView> Issues { get; init; } = Array.Empty<FormPreviewIssueView>();
}
