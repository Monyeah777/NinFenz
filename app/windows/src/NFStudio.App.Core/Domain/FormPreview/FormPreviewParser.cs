using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.FormPreview;

/// <summary>A-02：核心响应 -> typed view 的唯一边界；结果不是对象返回 null，由页面沿用旧 Err 文案。</summary>
public static class FormPreviewParser
{
    public static FormPreviewDocument? Document(CoreResponse response)
    {
        var root = FormPreviewJson.Root(response);
        if (root is null) return null;
        return FormPreviewDocument.From(response, ParsePreview(root.Value));
    }

    public static FormPreviewView? Preview(CoreResponse response)
    {
        var root = FormPreviewJson.Root(response);
        return root is null ? null : ParsePreview(root.Value);
    }

    private static FormPreviewView ParsePreview(JsonElement r)
    {
        var view = FormPreviewJson.Object(r, "view");
        var items = new List<FormPreviewItemView>();
        foreach (var it in FormPreviewJson.ObjectItems(r, "items")) items.Add(ReadItem(it));
        var pages = new List<FormPreviewPageView>();
        foreach (var pg in FormPreviewJson.ObjectItems(r, "pages")) pages.Add(ReadPage(pg));
        var links = new List<FormPreviewSourceLinkView>();
        foreach (var l in FormPreviewJson.ObjectItems(r, "source_links")) links.Add(ReadSourceLink(l));
        return new FormPreviewView
        {
            Id = FormPreviewJson.Text(r, "id"),
            PreviewDigest = FormPreviewJson.Text(r, "preview_digest"),
            PreviewHtmlDigest = FormPreviewJson.Text(r, "preview_html_digest"),
            FormId = FormPreviewJson.Text(r, "form_id"),
            FormVersion = FormPreviewJson.Text(r, "form_version"),
            PreviewHtml = FormPreviewJson.Text(r, "preview_html"),
            View = new FormPreviewKindView
            {
                Kind = FormPreviewJson.Text(view, "kind"),
                ItemCount = FormPreviewJson.Text(view, "item_count"),
                PageCapacity = FormPreviewJson.Text(view, "page_capacity"),
                PageCount = FormPreviewJson.Text(view, "page_count"),
                Empty = FormPreviewJson.IsTrue(view, "empty"),
            },
            ExportParity = ReadParity(FormPreviewJson.Object(r, "export_parity")),
            PagesArrayCount = FormPreviewJson.ArrayCount(r, "pages"),
            Items = items,
            Pages = pages,
            SourceLinks = links,
        };
    }

    private static FormPreviewItemView ReadItem(JsonElement it) => new()
    {
        Ordinal = FormPreviewJson.Text(it, "ordinal"),
        Role = FormPreviewJson.Text(it, "role"),
        Text = FormPreviewJson.Text(it, "text"),
        UnitId = FormPreviewJson.Text(it, "unit_id"),
        Path = FormPreviewJson.Text(it, "path"),
        Status = FormPreviewJson.Text(it, "status"),
        Resolved = FormPreviewJson.IsTrue(it, "resolved"),
        Included = FormPreviewJson.IsTrue(it, "included"),
        Question = FormPreviewJson.Text(it, "question"),
        Answer = FormPreviewJson.Text(it, "answer"),
        SourceLinks = ReadSourceLinks(it),
    };

    private static FormPreviewPageView ReadPage(JsonElement pg)
    {
        var cards = new List<FormPreviewCardView>();
        foreach (var c in FormPreviewJson.ObjectItems(pg, "items"))
            cards.Add(new FormPreviewCardView
            {
                Role = FormPreviewJson.Text(c, "role"),
                Title = FormPreviewJson.Text(c, "title"),
                Text = FormPreviewJson.Text(c, "text"),
                SourceLinks = ReadSourceLinks(c),
            });
        return new FormPreviewPageView
        {
            PageIndex = FormPreviewJson.Text(pg, "page_index"),
            PageNumber = FormPreviewJson.Text(pg, "page_number"),
            PageCount = FormPreviewJson.Text(pg, "page_count"),
            ItemCount = FormPreviewJson.Text(pg, "item_count"),
            Title = FormPreviewJson.Text(pg, "title"),
            Items = cards,
        };
    }

    private static FormPreviewSourceLinkView ReadSourceLink(JsonElement l) => new()
    {
        Anchor = FormPreviewJson.Text(l, "anchor"),
        Kind = FormPreviewJson.Text(l, "kind"),
        Ref = FormPreviewJson.Text(l, "ref"),
        State = FormPreviewJson.Text(l, "state"),
        Citation = FormPreviewJson.Text(l, "citation"),
        Label = FormPreviewJson.Text(l, "label"),
    };

    private static List<FormPreviewSourceLinkView> ReadSourceLinks(JsonElement parent)
    {
        var links = new List<FormPreviewSourceLinkView>();
        foreach (var l in FormPreviewJson.ObjectItems(parent, "source_links")) links.Add(ReadSourceLink(l));
        return links;
    }

    private static FormPreviewParityView ReadParity(JsonElement? ep)
    {
        if (ep is null) return new FormPreviewParityView();
        var e = ep.Value;
        var mismatch = FormPreviewJson.Object(e, "mismatch");
        FormPreviewMismatchView? firstDiff = null;
        if (mismatch is not null)
        {
            var fd = FormPreviewJson.Object(mismatch.Value, "first_diff");
            firstDiff = new FormPreviewMismatchView
            {
                AtChar = FormPreviewJson.Text(fd, "at_char"),
                Expected = FormPreviewJson.Text(fd, "expected"),
                Actual = FormPreviewJson.Text(fd, "actual"),
            };
        }
        return new FormPreviewParityView
        {
            Aligned = FormPreviewJson.IsTrue(e, "aligned"),
            Format = FormPreviewJson.Text(e, "format"),
            PreviewTextDigest = FormPreviewJson.Text(e, "preview_text_digest"),
            ExpectedTextDigest = FormPreviewJson.Text(e, "expected_text_digest"),
            ExportDigest = FormPreviewJson.Text(e, "export_digest"),
            Mismatch = firstDiff,
        };
    }

    public static FormPreviewSourceResultView? Source(CoreResponse response)
    {
        var root = FormPreviewJson.Root(response);
        if (root is null) return null;
        var r = root.Value;
        var links = new List<FormPreviewSourceLinkDetailView>();
        foreach (var l in FormPreviewJson.ObjectItems(r, "links"))
            links.Add(new FormPreviewSourceLinkDetailView
            {
                Anchor = FormPreviewJson.Text(l, "anchor"),
                Kind = FormPreviewJson.Text(l, "kind"),
                Ref = FormPreviewJson.Text(l, "ref"),
                Version = FormPreviewJson.Text(l, "version"),
                State = FormPreviewJson.Text(l, "state"),
                Path = FormPreviewJson.Text(l, "path"),
                Locator = FormPreviewJson.Text(l, "locator"),
                Digest = FormPreviewJson.Text(l, "digest"),
                CurrentDigest = FormPreviewJson.Text(l, "current_digest"),
                Excerpt = FormPreviewJson.Text(l, "excerpt"),
                Resolved = FormPreviewJson.IsTrue(l, "resolved"),
            });
        return new FormPreviewSourceResultView
        {
            PreviewId = FormPreviewJson.Text(r, "preview_id"),
            Anchor = FormPreviewJson.Text(r, "anchor"),
            Resolved = FormPreviewJson.IsTrue(r, "resolved"),
            Links = links,
            Issues = ReadIssues(r),
        };
    }

    public static FormPreviewVerifyView? Verify(CoreResponse response)
    {
        var root = FormPreviewJson.Root(response);
        if (root is null) return null;
        var r = root.Value;
        var ep = FormPreviewJson.Object(r, "export_parity");
        return new FormPreviewVerifyView
        {
            Valid = FormPreviewJson.IsTrue(r, "valid"),
            Stale = FormPreviewJson.IsTrue(r, "stale"),
            FreshnessChecked = FormPreviewJson.IsTrue(r, "freshness_checked"),
            PreviewDigestMatches = FormPreviewJson.IsTrue(r, "preview_digest_matches"),
            PreviewHtmlDigestMatches = FormPreviewJson.IsTrue(r, "preview_html_digest_matches"),
            IdMatches = FormPreviewJson.IsTrue(r, "id_matches"),
            ExportParity = new FormPreviewVerifyParityView
            {
                Aligned = FormPreviewJson.IsTrue(ep, "aligned"),
                DigestsMatch = FormPreviewJson.IsTrue(ep, "digests_match"),
                RecordedAligned = FormPreviewJson.IsTrue(ep, "recorded_aligned"),
            },
            CurrentArtifactDigest = FormPreviewJson.Text(r, "current_artifact_digest"),
            CurrentPreviewDigest = FormPreviewJson.Text(r, "current_preview_digest"),
            CurrentMatches = FormPreviewJson.Text(r, "current_matches"),
            Issues = ReadIssues(r),
        };
    }

    private static List<FormPreviewIssueView> ReadIssues(JsonElement parent)
    {
        var issues = new List<FormPreviewIssueView>();
        foreach (var i in FormPreviewJson.ObjectItems(parent, "issues"))
            issues.Add(new FormPreviewIssueView
            {
                Severity = FormPreviewJson.Text(i, "severity"),
                Code = FormPreviewJson.Text(i, "code"),
                Path = FormPreviewJson.Text(i, "path"),
                Message = FormPreviewJson.Text(i, "message"),
                Fix = FormPreviewJson.Text(i, "fix"),
            });
        return issues;
    }
}
