using System.Collections.Generic;
using System.Text;

namespace NFStudio.App.Core.Domain.FormPreview;

/// <summary>A-02：FormPreviewPage 旧展示文案的逐字搬运；只拼 typed view，不接触 JSON。</summary>
public static class FormPreviewText
{
    public static string StatusLabel(string st) => st switch
    {
        "confirmed" => CoreUxText.Get("UxCode_FormPreview_StatusConfirmed"),
        "needs_review" => CoreUxText.Get("UxCode_FormPreview_StatusNeedsReview"),
        "deleted" => CoreUxText.Get("UxCode_FormPreview_StatusDeleted"),
        _ => CoreUxText.Get("UxCode_FormPreview_StatusPending"),
    };

    public static string Anchors(IReadOnlyList<FormPreviewSourceLinkView> links)
    {
        var list = new List<string>();
        foreach (var l in links)
            list.Add(l.Anchor + (l.Citation.Length > 0 ? "[" + l.Citation + "]" : ""));
        return list.Count == 0 ? CoreUxText.Get("UxCode_FormPreview_NoSourceAnchors") : string.Join(",", list);
    }

    public static string DigestLine(FormPreviewView p, FormPreviewKindView v, string kind) =>
        "preview id=" + p.Id + " · preview_digest=" + p.PreviewDigest + " · preview_html_digest=" + p.PreviewHtmlDigest +
        " · form=" + p.FormId + "@" + p.FormVersion + " · view=" + kind + " · items=" + v.ItemCount +
        " · pages=" + p.PagesArrayCount + (kind == "pages" ? " · page_capacity=" + v.PageCapacity + " · page_count=" + v.PageCount : "") +
        " · empty=" + (v.Empty ? "true" : "false");

    public static string ParityLine(FormPreviewParityView ep, bool aligned)
    {
        var parity = "export_parity: aligned=" + (aligned ? "true" : "false") + " · format=" + ep.Format +
            " · preview_text_digest=" + ep.PreviewTextDigest + " · expected_text_digest=" + ep.ExpectedTextDigest +
            " · export_digest=" + ep.ExportDigest;
        if (!aligned && ep.Mismatch is { } mm)
        {
            parity += CoreUxText.Format("UxCode_FormPreview_ParityMismatchFormat", mm.AtChar, mm.Expected, mm.Actual);
        }
        else if (aligned)
        {
            parity += CoreUxText.Get("UxCode_FormPreview_ParityAlignedSuffix");
        }
        return parity;
    }

    public static string HtmlSummaryLine(FormPreviewView p)
    {
        var html = p.PreviewHtml;
        return CoreUxText.Format("UxCode_FormPreview_HtmlSummaryFormat",
            html.Length, !html.Contains("<script"), html.Contains("id=\"page-nav\""),
            html.Contains("class=\"qa-list\""), html.Contains("id=\"source-"));
    }

    public static string BlockLine(FormPreviewItemView it) =>
        CoreUxText.Format("UxCode_FormPreview_BlockLineFormat",
            it.Ordinal, it.Role, it.Text, it.UnitId, it.Path, Anchors(it.SourceLinks));

    public static string PageButtonContent(FormPreviewPageView pg) =>
        CoreUxText.Format("UxCode_FormPreview_PageButtonContentFormat", pg.PageNumber);

    public static string PageButtonTag(FormPreviewPageView pg) => "page-" + pg.PageIndex;

    public static string PageButtonAutomationName(FormPreviewPageView pg) =>
        CoreUxText.Format("UxCode_FormPreview_PageButtonAutomationNameFormat", pg.PageNumber, pg.PageCount);

    public static string PageBody(FormPreviewPageView pg)
    {
        var sb = new StringBuilder();
        sb.Append(pg.Title).Append(" · page_index=").Append(pg.PageIndex).Append(" · item_count=").Append(pg.ItemCount);
        foreach (var c in pg.Items)
            sb.Append(CoreUxText.Format("UxCode_FormPreview_PageBodyItemFormat", c.Role, c.Title, c.Text, Anchors(c.SourceLinks)));
        return sb.ToString();
    }

    public static string CardsStatus(FormPreviewKindView v) =>
        CoreUxText.Format("UxCode_FormPreview_CardsStatusFormat", v.PageCapacity, v.PageCount);

    public static string QaLine(FormPreviewItemView it) =>
        CoreUxText.Format("UxCode_FormPreview_QaLineFormat",
            StatusLabel(it.Status), it.Resolved ? "true" : "false", it.Included ? "true" : "false",
            it.Question, it.Answer, Anchors(it.SourceLinks));

    public static string QaStatus() => CoreUxText.Get("UxCode_FormPreview_QaStatus");

    public static string UnknownStatus(string kind) => CoreUxText.Format("UxCode_FormPreview_UnknownStatusFormat", kind);

    public static string BlocksStatus() => CoreUxText.Get("UxCode_FormPreview_BlocksStatus");

    public static string NotAlignedSuffix() => CoreUxText.Get("UxCode_FormPreview_NotAlignedSuffix");

    public static string SourceItemContent(FormPreviewSourceLinkView l) =>
        "[" + l.Anchor + "] " + l.Kind + "/" + l.Ref + " · state=" + l.State + " · citation=" + l.Citation + " · " + l.Label;

    public static string SourceItemAutomationName(FormPreviewSourceLinkView l) =>
        CoreUxText.Format("UxCode_FormPreview_SourceItemAutomationNameFormat", l.Anchor, l.Kind, l.Ref, l.State);

    public static string SourceResult(FormPreviewSourceResultView o)
    {
        var sb = new StringBuilder();
        sb.Append(CoreUxText.Format("UxCode_FormPreview_SourceResultHeaderFormat", o.PreviewId, o.Anchor, o.Resolved ? "true" : "false"));
        foreach (var l in o.Links)
        {
            sb.Append("\n  [").Append(l.Anchor).Append("] kind=").Append(l.Kind).Append(" ref=").Append(l.Ref).Append(" v").Append(l.Version)
              .Append(" state=").Append(l.State).Append("\n      path=").Append(l.Path).Append(" · locator=").Append(l.Locator)
              .Append("\n      digest=").Append(l.Digest).Append(" · current_digest=").Append(l.CurrentDigest)
              .Append("\n      excerpt=").Append(l.Excerpt);
            if (!l.Resolved) sb.Append(CoreUxText.Get("UxCode_FormPreview_SourceLinkUnresolvedLine"));
        }
        foreach (var i in o.Issues)
            sb.Append(CoreUxText.Format("UxCode_FormPreview_SourceIssueLineFormat", i.Code, i.Path, i.Message, i.Fix));
        return sb.ToString();
    }

    public static string SourceStatus(FormPreviewSourceResultView o) =>
        CoreUxText.Format("UxCode_FormPreview_SourceStatusFormat", o.Anchor, o.Resolved ? "true" : "false");

    public static string VerifyResult(FormPreviewVerifyView o)
    {
        var sb = new StringBuilder();
        sb.Append(CoreUxText.Format("UxCode_FormPreview_VerifyResultHeaderFormat",
            o.Valid ? "true" : "false", o.Stale ? "true" : "false", o.FreshnessChecked ? "true" : "false",
            o.PreviewDigestMatches ? "true" : "false", o.PreviewHtmlDigestMatches ? "true" : "false",
            o.IdMatches ? "true" : "false", o.ExportParity.Aligned ? "true" : "false",
            o.ExportParity.DigestsMatch ? "true" : "false", o.ExportParity.RecordedAligned ? "true" : "false",
            o.CurrentArtifactDigest, o.CurrentPreviewDigest, o.CurrentMatches));
        foreach (var i in o.Issues)
            sb.Append(CoreUxText.Format("UxCode_FormPreview_VerifyIssueLineFormat", i.Severity, i.Code, i.Path, i.Message, i.Fix));
        return sb.ToString();
    }

    public static string VerifyStatus(FormPreviewVerifyView o) =>
        o.Valid
            ? CoreUxText.Format("UxCode_FormPreview_VerifyStatusValidFormat", "true")
            : CoreUxText.Format("UxCode_FormPreview_VerifyStatusInvalidFormat", "false");
}
