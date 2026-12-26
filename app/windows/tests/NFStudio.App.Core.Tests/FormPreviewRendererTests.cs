using NFStudio.App.Core.Domain.FormPreview;

namespace NFStudio.App.Core.Tests;

/// <summary>A-04：FormPreviewRenderer.Render → PreviewViewModel 的纯函数单测（不依赖 XAML/core）。
/// 覆盖 blocks/pages/list/未知形态、aligned 后缀、页按钮 TabIndex、来源项与空数据。</summary>
internal static class FormPreviewRendererTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            CoreUxTextTestCatalog.InstallZh();
            BlocksShape(check);
            PagesShape(check);
            ListShape(check);
            UnknownShape(check);
            AlignmentSuffix(check);
            SourceItemsAndDefaults(check);
            EmptyShapes(check);
        }
        catch (Exception ex)
        {
            check(false, "FormPreviewRendererTests crashed: " + ex.Message);
        }
    }

    private static FormPreviewSourceLinkView Link(string anchor, string citation = "") => new()
    {
        Anchor = anchor, Kind = "point_unit", Ref = "pt_" + anchor, State = "fresh", Citation = citation, Label = "来源 " + anchor,
    };

    private static FormPreviewItemView Item(string ordinal, string text, string status = "confirmed", bool resolved = true, bool included = true) => new()
    {
        Ordinal = ordinal, Role = "paragraph", Text = text, UnitId = "u_" + ordinal, Path = "p/" + ordinal,
        Status = status, Resolved = resolved, Included = included, Question = "问题 " + ordinal, Answer = "答案 " + ordinal,
        SourceLinks = new[] { Link("src_" + ordinal + "001") },
    };

    private static FormPreviewPageView Page(string index, string number, string count, params FormPreviewCardView[] cards) => new()
    {
        PageIndex = index, PageNumber = number, PageCount = count, ItemCount = cards.Length.ToString(), Title = "第" + number + "页", Items = cards,
    };

    private static FormPreviewCardView Card(string title, string text, string anchor) => new()
    {
        Role = "point", Title = title, Text = text, SourceLinks = new[] { Link(anchor) },
    };

    private static FormPreviewView View(
        string kind,
        bool aligned = true,
        IReadOnlyList<FormPreviewItemView>? items = null,
        IReadOnlyList<FormPreviewPageView>? pages = null,
        IReadOnlyList<FormPreviewSourceLinkView>? links = null)
    {
        items ??= Array.Empty<FormPreviewItemView>();
        pages ??= Array.Empty<FormPreviewPageView>();
        var html = "<!DOCTYPE html><title>t</title><main id=\"preview-content\">x</main><section id=\"sources\"></section>";
        return new FormPreviewView
        {
            Id = "prv_a04", PreviewDigest = "pd", PreviewHtmlDigest = "phd", FormId = "form_a04", FormVersion = "1.0.0", PreviewHtml = html,
            View = new FormPreviewKindView
            {
                Kind = kind, ItemCount = items.Count.ToString(), PageCapacity = "3", PageCount = pages.Count.ToString(),
                Empty = items.Count == 0 && pages.Count == 0,
            },
            ExportParity = new FormPreviewParityView
            {
                Aligned = aligned, Format = "md", PreviewTextDigest = "pt", ExpectedTextDigest = "et", ExportDigest = "ex",
            },
            PagesArrayCount = pages.Count,
            Items = items,
            Pages = pages,
            SourceLinks = links ?? Array.Empty<FormPreviewSourceLinkView>(),
        };
    }

    private static void BlocksShape(Action<bool, string> check)
    {
        var items = new[] { Item("1", "first body"), Item("2", "second body") };
        var p = View("blocks", items: items);
        var vm = FormPreviewRenderer.Render(p);
        check(vm.Kind == "blocks" && vm.ShowLongform && !vm.ShowCards && !vm.ShowQa, "A04 render blocks: shape flags");
        check(vm.BlockLines.Count == 2 && vm.BlockLines[0] == FormPreviewText.BlockLine(items[0]) && vm.BlockLines[1] == FormPreviewText.BlockLine(items[1]), "A04 render blocks: item lines match BlockLine");
        check(vm.PageButtons.Count == 0 && vm.PageLines.Count == 0 && vm.QaLines.Count == 0, "A04 render blocks: other shapes stay empty");
        check(vm.StatusLine == FormPreviewText.BlocksStatus(), "A04 render blocks: status is BlocksStatus");
        check(vm.DigestLine == FormPreviewText.DigestLine(p, p.View, "blocks") && vm.ParityLine == FormPreviewText.ParityLine(p.ExportParity, true) && vm.HtmlSummaryLine == FormPreviewText.HtmlSummaryLine(p), "A04 render blocks: summary lines come from FormPreviewText");
    }

    private static void PagesShape(Action<bool, string> check)
    {
        var pages = new[]
        {
            Page("0", "1", "2", Card("封面", "卡片一正文", "src_c001")),
            Page("1", "2", "2", Card("要点", "卡片二正文", "src_c002")),
        };
        var p = View("pages", pages: pages);
        var vm = FormPreviewRenderer.Render(p);
        check(vm.Kind == "pages" && vm.ShowCards && !vm.ShowLongform && !vm.ShowQa, "A04 render pages: shape flags");
        check(vm.PageButtons.Count == 2 && vm.PageButtons[0].TabIndex == 15 && vm.PageButtons[1].TabIndex == 16, "A04 render pages: unique TabIndex from 15");
        check(vm.PageButtons[0].Content == FormPreviewText.PageButtonContent(pages[0]) && vm.PageButtons[0].Tag == "page-0" && vm.PageButtons[1].Tag == "page-1", "A04 render pages: button content/tag from page views");
        check(vm.PageButtons[1].AutomationName == FormPreviewText.PageButtonAutomationName(pages[1]), "A04 render pages: button automation name");
        check(vm.PageLines.Count == 2 && vm.PageLines[1] == FormPreviewText.PageBody(pages[1]), "A04 render pages: page body lines match PageBody");
        check(vm.BlockLines.Count == 0 && vm.QaLines.Count == 0, "A04 render pages: blocks/qa lines stay empty");
        check(vm.StatusLine == FormPreviewText.CardsStatus(p.View), "A04 render pages: status is CardsStatus");
    }

    private static void ListShape(Action<bool, string> check)
    {
        var items = new[]
        {
            Item("1", "unused text", status: "needs_review", resolved: false, included: true),
            Item("2", "unused text", status: "deleted", resolved: true, included: false),
        };
        var p = View("list", items: items);
        var vm = FormPreviewRenderer.Render(p);
        check(vm.Kind == "list" && vm.ShowQa && !vm.ShowLongform && !vm.ShowCards, "A04 render list: shape flags");
        check(vm.QaLines.Count == 2 && vm.QaLines[0] == FormPreviewText.QaLine(items[0]) && vm.QaLines[1] == FormPreviewText.QaLine(items[1]), "A04 render list: QA lines match QaLine");
        check(vm.BlockLines.Count == 0 && vm.PageButtons.Count == 0 && vm.PageLines.Count == 0, "A04 render list: blocks/pages stay empty");
        check(vm.StatusLine == FormPreviewText.QaStatus(), "A04 render list: status is QaStatus");
    }

    private static void UnknownShape(Action<bool, string> check)
    {
        var p = View("timeline", items: new[] { Item("1", "body") });
        var vm = FormPreviewRenderer.Render(p);
        check(vm.Kind == "timeline" && !vm.ShowLongform && !vm.ShowCards && !vm.ShowQa, "A04 render unknown: all shape panels hidden");
        check(vm.StatusLine == FormPreviewText.UnknownStatus("timeline"), "A04 render unknown: status is UnknownStatus");
        check(vm.BlockLines.Count == 0 && vm.PageButtons.Count == 0 && vm.PageLines.Count == 0 && vm.QaLines.Count == 0, "A04 render unknown: no shape data emitted");
        check(vm.DigestLine.Contains("view=timeline"), "A04 render unknown: digest line still carries the kind");
    }

    private static void AlignmentSuffix(Action<bool, string> check)
    {
        var pages = new[] { Page("0", "1", "1", Card("封面", "卡片正文", "src_c001")) };
        var unaligned = View("pages", aligned: false, pages: pages);
        var vm = FormPreviewRenderer.Render(unaligned);
        check(!vm.Aligned && vm.StatusLine == FormPreviewText.CardsStatus(unaligned.View) + FormPreviewText.NotAlignedSuffix(), "A04 render unaligned: suffix appended after shape status");
        check(vm.ParityLine == FormPreviewText.ParityLine(unaligned.ExportParity, false), "A04 render unaligned: parity line reflects aligned=false");
        var aligned = FormPreviewRenderer.Render(View("pages", pages: pages));
        check(aligned.Aligned && aligned.StatusLine == FormPreviewText.CardsStatus(unaligned.View) && !aligned.StatusLine.Contains(FormPreviewText.NotAlignedSuffix()), "A04 render aligned: no unaligned suffix");
        var listUnaligned = FormPreviewRenderer.Render(View("list", aligned: false, items: new[] { Item("1", "x") }));
        check(listUnaligned.StatusLine == FormPreviewText.QaStatus() + FormPreviewText.NotAlignedSuffix(), "A04 render unaligned: list status also gets suffix");
        var blocksUnaligned = FormPreviewRenderer.Render(View("blocks", aligned: false, items: new[] { Item("1", "x") }));
        check(blocksUnaligned.StatusLine == FormPreviewText.BlocksStatus() + FormPreviewText.NotAlignedSuffix(), "A04 render unaligned: blocks status also gets suffix");
    }

    private static void SourceItemsAndDefaults(Action<bool, string> check)
    {
        var links = new[] { Link("src_0001", "1"), Link("src_0002") };
        var p = View("blocks", items: new[] { Item("1", "body") }, links: links);
        var vm = FormPreviewRenderer.Render(p);
        check(vm.SourceItems.Count == 2 && vm.SourceItems[0].Anchor == "src_0001" && vm.SourceItems[1].Anchor == "src_0002", "A04 render sources: anchors preserved in order");
        check(vm.SourceItems[0].Content == FormPreviewText.SourceItemContent(links[0]) && vm.SourceItems[1].Content == FormPreviewText.SourceItemContent(links[1]), "A04 render sources: item content from SourceItemContent");
        check(vm.SourceItems[0].AutomationName == FormPreviewText.SourceItemAutomationName(links[0]), "A04 render sources: automation name from SourceItemAutomationName");
        check(vm.DefaultAnchor == "src_0001", "A04 render sources: default anchor is first link");
        var noLinks = FormPreviewRenderer.Render(View("unknown"));
        check(noLinks.SourceItems.Count == 0 && noLinks.DefaultAnchor == "", "A04 render sources: no links means empty list and empty default anchor");
    }

    private static void EmptyShapes(Action<bool, string> check)
    {
        var emptyList = FormPreviewRenderer.Render(View("list"));
        check(emptyList.QaLines.Count == 0 && emptyList.PageButtons.Count == 0 && emptyList.BlockLines.Count == 0, "A04 render empty: list emits empty collections");
        var emptyBlocks = FormPreviewRenderer.Render(View("blocks"));
        check(emptyBlocks.BlockLines.Count == 0 && emptyBlocks.StatusLine == FormPreviewText.BlocksStatus(), "A04 render empty: blocks emits empty lines and status");
        var emptyPagesView = View("pages");
        var emptyPages = FormPreviewRenderer.Render(emptyPagesView);
        check(emptyPages.PageButtons.Count == 0 && emptyPages.PageLines.Count == 0 && emptyPages.StatusLine == FormPreviewText.CardsStatus(emptyPagesView.View), "A04 render empty: pages emits no buttons/lines");
    }
}
