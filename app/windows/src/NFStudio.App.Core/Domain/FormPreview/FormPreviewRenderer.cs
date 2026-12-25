using System;
using System.Collections.Generic;

namespace NFStudio.App.Core.Domain.FormPreview;

/// <summary>A-04：卡片分页导航按钮的纯数据（页面只把字段装到 Button）。</summary>
public sealed class PreviewPageButton
{
    public string Content { get; init; } = "";
    public string Tag { get; init; } = "";
    public string AutomationName { get; init; } = "";
    public int TabIndex { get; init; }
}

/// <summary>A-04：来源区一条的纯数据（页面只把字段装到 ListViewItem）。</summary>
public sealed class PreviewSourceItem
{
    public string Anchor { get; init; } = "";
    public string Content { get; init; } = "";
    public string AutomationName { get; init; } = "";
}

/// <summary>A-04：FormPreviewPage 的渲染视图模型——形状分发、摘要/状态文案、分页按钮与来源项都在这里算好；
/// 页面只做控件赋值（Visibility/Items/Text），不再含 kind 分支或文案拼装。</summary>
public sealed class PreviewViewModel
{
    public string Kind { get; init; } = "";
    public bool Aligned { get; init; }
    public bool ShowLongform { get; init; }
    public bool ShowCards { get; init; }
    public bool ShowQa { get; init; }
    public string DigestLine { get; init; } = "";
    public string ParityLine { get; init; } = "";
    public string HtmlSummaryLine { get; init; } = "";
    public string StatusLine { get; init; } = "";
    public IReadOnlyList<string> BlockLines { get; init; } = Array.Empty<string>();
    public IReadOnlyList<PreviewPageButton> PageButtons { get; init; } = Array.Empty<PreviewPageButton>();
    public IReadOnlyList<string> PageLines { get; init; } = Array.Empty<string>();
    public IReadOnlyList<string> QaLines { get; init; } = Array.Empty<string>();
    public IReadOnlyList<PreviewSourceItem> SourceItems { get; init; } = Array.Empty<PreviewSourceItem>();
    public string DefaultAnchor { get; init; } = "";
}

/// <summary>A-04：FormPreview 的纯渲染器（不依赖 XAML）。原页面 RenderItems 的 kind 分支、
/// 逐项文案、分页按钮 TabIndex/自动名、状态组合与来源项构造整体搬到这里，可绕开 WinUI 单测。</summary>
public static class FormPreviewRenderer
{
    public const int FirstPageButtonTabIndex = 15;

    public static PreviewViewModel Render(FormPreviewView p)
    {
        var v = p.View;
        var ep = p.ExportParity;
        var kind = v.Kind;
        var aligned = ep.Aligned;
        var status = StatusFor(kind, v);
        if (!aligned) status += FormPreviewText.NotAlignedSuffix();
        var isBlocks = kind == "blocks";
        var isPages = kind == "pages";
        var isList = kind == "list";
        return new PreviewViewModel
        {
            Kind = kind,
            Aligned = aligned,
            ShowLongform = isBlocks,
            ShowCards = isPages,
            ShowQa = isList,
            DigestLine = FormPreviewText.DigestLine(p, v, kind),
            ParityLine = FormPreviewText.ParityLine(ep, aligned),
            HtmlSummaryLine = FormPreviewText.HtmlSummaryLine(p),
            StatusLine = status,
            BlockLines = isBlocks ? Lines(p.Items, it => FormPreviewText.BlockLine(it)) : Array.Empty<string>(),
            PageButtons = isPages ? PageButtons(p.Pages) : Array.Empty<PreviewPageButton>(),
            PageLines = isPages ? Lines(p.Pages, pg => FormPreviewText.PageBody(pg)) : Array.Empty<string>(),
            QaLines = isList ? Lines(p.Items, it => FormPreviewText.QaLine(it)) : Array.Empty<string>(),
            SourceItems = SourceItems(p.SourceLinks),
            DefaultAnchor = p.SourceLinks.Count == 0 ? "" : p.SourceLinks[0].Anchor,
        };
    }

    private static string StatusFor(string kind, FormPreviewKindView v) => kind switch
    {
        "blocks" => FormPreviewText.BlocksStatus(),
        "pages" => FormPreviewText.CardsStatus(v),
        "list" => FormPreviewText.QaStatus(),
        _ => FormPreviewText.UnknownStatus(kind),
    };

    private static IReadOnlyList<string> Lines<T>(IReadOnlyList<T> source, Func<T, string> format)
    {
        if (source.Count == 0) return Array.Empty<string>();
        var lines = new List<string>(source.Count);
        foreach (var item in source) lines.Add(format(item));
        return lines;
    }

    private static IReadOnlyList<PreviewPageButton> PageButtons(IReadOnlyList<FormPreviewPageView> pages)
    {
        if (pages.Count == 0) return Array.Empty<PreviewPageButton>();
        var buttons = new List<PreviewPageButton>(pages.Count);
        for (var i = 0; i < pages.Count; i++)
        {
            var pg = pages[i];
            buttons.Add(new PreviewPageButton
            {
                Content = FormPreviewText.PageButtonContent(pg),
                Tag = FormPreviewText.PageButtonTag(pg),
                AutomationName = FormPreviewText.PageButtonAutomationName(pg),
                TabIndex = FirstPageButtonTabIndex + i,
            });
        }
        return buttons;
    }

    private static IReadOnlyList<PreviewSourceItem> SourceItems(IReadOnlyList<FormPreviewSourceLinkView> links)
    {
        if (links.Count == 0) return Array.Empty<PreviewSourceItem>();
        var items = new List<PreviewSourceItem>(links.Count);
        foreach (var l in links)
        {
            items.Add(new PreviewSourceItem
            {
                Anchor = l.Anchor,
                Content = FormPreviewText.SourceItemContent(l),
                AutomationName = FormPreviewText.SourceItemAutomationName(l),
            });
        }
        return items;
    }
}
