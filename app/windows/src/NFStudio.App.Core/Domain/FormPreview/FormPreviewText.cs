using System.Collections.Generic;
using System.Text;

namespace NFStudio.App.Core.Domain.FormPreview;

/// <summary>A-02：FormPreviewPage 旧展示文案的逐字搬运；只拼 typed view，不接触 JSON。</summary>
public static class FormPreviewText
{
    public static string StatusLabel(string st) => st switch
    {
        "confirmed" => "已确认",
        "needs_review" => "待复核",
        "deleted" => "已删除（不进导出）",
        _ => "待确认",
    };

    public static string Anchors(IReadOnlyList<FormPreviewSourceLinkView> links)
    {
        var list = new List<string>();
        foreach (var l in links)
            list.Add(l.Anchor + (l.Citation.Length > 0 ? "[" + l.Citation + "]" : ""));
        return list.Count == 0 ? "(无来源锚点)" : string.Join(",", list);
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
            parity += "\n未对齐（blocker，不能通过）first_diff at_char=" + mm.AtChar + " · expected=\"" + mm.Expected + "\" · actual=\"" + mm.Actual + "\" → 修 artifact/导出源，不改摘要";
        }
        else if (aligned)
        {
            parity += " · 预览与真实导出可见文本一致（对齐）";
        }
        return parity;
    }

    public static string HtmlSummaryLine(FormPreviewView p)
    {
        var html = p.PreviewHtml;
        return "preview_html: bytes=" + html.Length + " · 静态 HTML（lang=zh-CN，<title>，<main id=\"preview-content\">，来源区 <section id=\"sources\">）· 无 script 元素=" + (!html.Contains("<script")) +
            " · 卡片分页导航=" + html.Contains("id=\"page-nav\"") + " · 问答列表=" + html.Contains("class=\"qa-list\"") + " · 来源锚点块=" + html.Contains("id=\"source-");
    }

    public static string BlockLine(FormPreviewItemView it) =>
        "#" + it.Ordinal + " [" + it.Role + "] " + it.Text +
        "\n    unit_id=" + it.UnitId + " · path=" + it.Path + " · 来源=" + Anchors(it.SourceLinks);

    public static string PageButtonContent(FormPreviewPageView pg) => "第 " + pg.PageNumber + " 页";

    public static string PageButtonTag(FormPreviewPageView pg) => "page-" + pg.PageIndex;

    public static string PageButtonAutomationName(FormPreviewPageView pg) =>
        "跳到第 " + pg.PageNumber + " 页，共 " + pg.PageCount + " 页";

    public static string PageBody(FormPreviewPageView pg)
    {
        var sb = new StringBuilder();
        sb.Append(pg.Title).Append(" · page_index=").Append(pg.PageIndex).Append(" · item_count=").Append(pg.ItemCount);
        foreach (var c in pg.Items)
            sb.Append("\n  · [").Append(c.Role).Append("] ").Append(c.Title).Append(" — ").Append(c.Text).Append("\n      来源=").Append(Anchors(c.SourceLinks));
        return sb.ToString();
    }

    public static string CardsStatus(FormPreviewKindView v) =>
        "已加载卡片专用预览：pages 分页 · 每张卡恰好一页一次 · page_capacity=" + v.PageCapacity + " · page_count=" + v.PageCount;

    public static string QaLine(FormPreviewItemView it) =>
        "[" + StatusLabel(it.Status) + " · resolved=" + (it.Resolved ? "true" : "false") + " · included=" + (it.Included ? "true" : "false") + "] " + it.Question +
        "\n    答：" + it.Answer + "\n    来源=" + Anchors(it.SourceLinks);

    public static string QaStatus() => "已加载问答专用预览：list 问答列表 · status/resolved 文字化 · deleted 不进导出";

    public static string UnknownStatus(string kind) => "已加载预览：view.kind=" + kind + "（未知视图，仅显示摘要）";

    public static string BlocksStatus() =>
        "已加载长文专用预览：blocks 分块（标题/导语/小节/段落/来源，按形态顺序）· 不是卡片或问答";

    public static string NotAlignedSuffix() => " · aligned=false：预览未与导出一致（blocker）";

    public static string SourceItemContent(FormPreviewSourceLinkView l) =>
        "[" + l.Anchor + "] " + l.Kind + "/" + l.Ref + " · state=" + l.State + " · citation=" + l.Citation + " · " + l.Label;

    public static string SourceItemAutomationName(FormPreviewSourceLinkView l) =>
        "来源锚点 " + l.Anchor + "：" + l.Kind + " " + l.Ref + " 状态 " + l.State;

    public static string SourceResult(FormPreviewSourceResultView o)
    {
        var sb = new StringBuilder();
        sb.Append("回源解析 preview=").Append(o.PreviewId).Append(" · anchor=").Append(o.Anchor).Append(" · resolved=").Append(o.Resolved ? "true" : "false");
        foreach (var l in o.Links)
        {
            sb.Append("\n  [").Append(l.Anchor).Append("] kind=").Append(l.Kind).Append(" ref=").Append(l.Ref).Append(" v").Append(l.Version)
              .Append(" state=").Append(l.State).Append("\n      path=").Append(l.Path).Append(" · locator=").Append(l.Locator)
              .Append("\n      digest=").Append(l.Digest).Append(" · current_digest=").Append(l.CurrentDigest)
              .Append("\n      excerpt=").Append(l.Excerpt);
            if (!l.Resolved) sb.Append("\n      ! 未解析（缺失/过期不造假链接）");
        }
        foreach (var i in o.Issues)
            sb.Append("\n  ! [").Append(i.Code).Append("] ").Append(i.Path).Append(": ").Append(i.Message).Append(" → 修：").Append(i.Fix);
        return sb.ToString();
    }

    public static string SourceStatus(FormPreviewSourceResultView o) =>
        "回源完成：anchor=" + o.Anchor + " · resolved=" + (o.Resolved ? "true" : "false");

    public static string VerifyResult(FormPreviewVerifyView o)
    {
        var sb = new StringBuilder();
        sb.Append("复核：valid=").Append(o.Valid ? "true" : "false").Append(" · stale=").Append(o.Stale ? "true" : "false")
          .Append(" · freshness_checked=").Append(o.FreshnessChecked ? "true" : "false")
          .Append("\n  preview_digest matches=").Append(o.PreviewDigestMatches ? "true" : "false")
          .Append(" · preview_html_digest matches=").Append(o.PreviewHtmlDigestMatches ? "true" : "false")
          .Append(" · id matches=").Append(o.IdMatches ? "true" : "false")
          .Append("\n  export parity: aligned=").Append(o.ExportParity.Aligned ? "true" : "false")
          .Append(" · digests_match=").Append(o.ExportParity.DigestsMatch ? "true" : "false")
          .Append(" · recorded_aligned=").Append(o.ExportParity.RecordedAligned ? "true" : "false")
          .Append("\n  current_artifact_digest=").Append(o.CurrentArtifactDigest)
          .Append(" · current_preview_digest=").Append(o.CurrentPreviewDigest)
          .Append(" · current_matches=").Append(o.CurrentMatches);
        foreach (var i in o.Issues)
            sb.Append("\n  ! [").Append(i.Severity).Append(" ").Append(i.Code).Append("] ").Append(i.Path).Append(": ").Append(i.Message).Append(" → 修：").Append(i.Fix);
        return sb.ToString();
    }

    public static string VerifyStatus(FormPreviewVerifyView o) =>
        "复核完成：valid=" + (o.Valid ? "true" : "false") + (o.Valid ? "（当前稿与导出一致）" : "（不能通过：按 issues 修）");
}
