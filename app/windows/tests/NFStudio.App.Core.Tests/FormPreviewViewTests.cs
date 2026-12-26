using NFStudio.App.Core.Domain.FormPreview;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>A-02：FormPreviewPage typed view / parser / 文案单测（不依赖 core/UI）。</summary>
internal static class FormPreviewViewTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            CoreUxTextTestCatalog.InstallZh();
            PreviewCards(check);
            PreviewLongform(check);
            PreviewQa(check);
            SourceResult(check);
            VerifyResult(check);
            InlineArtifact(check);
        }
        catch (Exception ex)
        {
            check(false, "FormPreviewViewTests crashed: " + ex.Message);
        }
    }

    private static CoreResponse Resp(string resultJson) =>
        CoreResponse.Parse("{\"ok\":true,\"exit\":0,\"result\":" + resultJson + "}");

    private static void Eq(Action<bool, string> check, string actual, string expected, string label) =>
        check(actual == expected, label + (actual == expected ? "" : " | actual=" + actual.Replace("\n", "\\n")));

    private const string CardsJson = """
        {
          "id":"prv_1","preview_digest":"pd","preview_html_digest":"phd","form_id":"cards","form_version":"1.0.0",
          "preview_html":"<!DOCTYPE html><title>t</title><main id=\"preview-content\">x</main><section id=\"sources\"></section><div id=\"page-nav\"></div><div class=\"qa-list\"></div><div id=\"source-a\"></div>",
          "view":{"kind":"pages","item_count":2,"page_capacity":3,"page_count":1,"empty":false},
          "export_parity":{"aligned":true,"format":"md","preview_text_digest":"pt","expected_text_digest":"et","export_digest":"ex","mismatch":null},
          "items":[{"role":"point","text":"ignored"}],
          "pages":[{"page_index":0,"page_number":1,"page_count":1,"item_count":1,"title":"封面",
            "items":[{"role":"point","title":"标题","text":"正文",
              "source_links":[{"anchor":"src_0001","citation":1},{"anchor":"src_0002","citation":""}]},"skip"]},
            "skip"],
          "source_links":[
            {"anchor":"src_0001","kind":"point_unit","ref":"pt_1","state":"fresh","citation":1,"label":"来源 1"},
            {"anchor":"src_0002","kind":"computed","ref":"cn_1","state":"stale","citation":"","label":"来源 2"},
            "skip"
          ]
        }
        """;

    private static void PreviewCards(Action<bool, string> check)
    {
        var response = Resp(CardsJson);
        var doc = FormPreviewParser.Document(response);
        check(doc is not null, "cards document parsed");
        if (doc is null) return;
        check(ReferenceEquals(doc.Payload, response.Result), "document keeps original payload for verify/source");
        var p = doc.View;
        check(p.PagesArrayCount == 2 && p.Pages.Count == 1 && p.Pages[0].Items.Count == 1, "pages raw count vs typed object entries");
        check(p.SourceLinks.Count == 2 && p.Items.Count == 1, "object entries only");
        Eq(check, FormPreviewText.DigestLine(p, p.View, p.View.Kind),
            "preview id=prv_1 · preview_digest=pd · preview_html_digest=phd · form=cards@1.0.0 · view=pages · items=2 · pages=2 · page_capacity=3 · page_count=1 · empty=false", "cards digest line");
        Eq(check, FormPreviewText.ParityLine(p.ExportParity, p.ExportParity.Aligned),
            "export_parity: aligned=true · format=md · preview_text_digest=pt · expected_text_digest=et · export_digest=ex · 预览与真实导出可见文本一致（对齐）", "aligned parity line");
        Eq(check, FormPreviewText.HtmlSummaryLine(p),
            "preview_html: bytes=" + p.PreviewHtml.Length + " · 静态 HTML（lang=zh-CN，<title>，<main id=\"preview-content\">，来源区 <section id=\"sources\">）· 无 script 元素=True · 卡片分页导航=True · 问答列表=True · 来源锚点块=True", "html summary line");
        var pg = p.Pages[0];
        check(FormPreviewText.PageButtonContent(pg) == "第 1 页", "page button content");
        check(FormPreviewText.PageButtonTag(pg) == "page-0", "page button tag from numeric page_index");
        check(FormPreviewText.PageButtonAutomationName(pg) == "跳到第 1 页，共 1 页", "page button automation name");
        Eq(check, FormPreviewText.PageBody(pg),
            "封面 · page_index=0 · item_count=1\n  · [point] 标题 — 正文\n      来源=src_0001[1],src_0002", "page body line");
        Eq(check, FormPreviewText.CardsStatus(p.View),
            "已加载卡片专用预览：pages 分页 · 每张卡恰好一页一次 · page_capacity=3 · page_count=1", "cards status");
        Eq(check, FormPreviewText.SourceItemContent(p.SourceLinks[0]),
            "[src_0001] point_unit/pt_1 · state=fresh · citation=1 · 来源 1", "source item content");
        Eq(check, FormPreviewText.SourceItemAutomationName(p.SourceLinks[0]),
            "来源锚点 src_0001：point_unit pt_1 状态 fresh", "source item automation name");
    }

    private const string LongformJson = """
        {
          "id":"prv_2","preview_digest":"pd2","preview_html_digest":"phd2","form_id":"longform","form_version":"1.0.0",
          "preview_html":"<html><title>x</title><main id=\"preview-content\">x</main><section id=\"sources\"></section></html>",
          "view":{"kind":"blocks","item_count":2,"empty":false},
          "export_parity":{"aligned":false,"format":"md","preview_text_digest":"pt","expected_text_digest":"et","export_digest":"ex",
            "mismatch":{"first_diff":{"at_char":5,"expected":"eta","actual":"act"}}},
          "items":[
            {"ordinal":1,"role":"title","text":"标题文本","unit_id":"u1","path":"$.title","source_links":[{"anchor":"src_0001","citation":2}]},
            {"ordinal":2,"role":"body","text":"正文","unit_id":"u2","path":"$.body","source_links":[]},
            "skip-me"
          ],
          "pages":"not-array"
        }
        """;

    private static void PreviewLongform(Action<bool, string> check)
    {
        var p = FormPreviewParser.Preview(Resp(LongformJson));
        check(p is not null, "longform parsed");
        if (p is null) return;
        check(p.Items.Count == 2 && p.PagesArrayCount == 0 && p.Pages.Count == 0, "longform items vs non-array pages");
        Eq(check, FormPreviewText.DigestLine(p, p.View, p.View.Kind),
            "preview id=prv_2 · preview_digest=pd2 · preview_html_digest=phd2 · form=longform@1.0.0 · view=blocks · items=2 · pages=0 · empty=false", "blocks digest line");
        Eq(check, FormPreviewText.ParityLine(p.ExportParity, false),
            "export_parity: aligned=false · format=md · preview_text_digest=pt · expected_text_digest=et · export_digest=ex\n未对齐（blocker，不能通过）first_diff at_char=5 · expected=\"eta\" · actual=\"act\" → 修 artifact/导出源，不改摘要", "mismatch parity line");
        Eq(check, FormPreviewText.BlockLine(p.Items[0]),
            "#1 [title] 标题文本\n    unit_id=u1 · path=$.title · 来源=src_0001[2]", "block line with anchors");
        Eq(check, FormPreviewText.BlockLine(p.Items[1]),
            "#2 [body] 正文\n    unit_id=u2 · path=$.body · 来源=(无来源锚点)", "block line without anchors");
        Eq(check, FormPreviewText.BlocksStatus(),
            "已加载长文专用预览：blocks 分块（标题/导语/小节/段落/来源，按形态顺序）· 不是卡片或问答", "blocks status");
        Eq(check, FormPreviewText.NotAlignedSuffix(), " · aligned=false：预览未与导出一致（blocker）", "not aligned suffix");
        var fake = FormPreviewParser.Preview(Resp("{\"export_parity\":{\"aligned\":false,\"mismatch\":\"bad\"}}"));
        check(fake is not null && fake.ExportParity.Mismatch is null, "non-object mismatch is ignored");
        if (fake is not null)
            Eq(check, FormPreviewText.ParityLine(fake.ExportParity, false), "export_parity: aligned=false · format= · preview_text_digest= · expected_text_digest= · export_digest=", "not aligned without mismatch object");
    }

    private const string QaJson = """
        {
          "id":"prv_3","preview_digest":"pd3","preview_html_digest":"phd3","form_id":"qa","form_version":"1.0.0","preview_html":"<html></html>",
          "view":{"kind":"list","item_count":"3","empty":true},
          "export_parity":{"aligned":true,"format":"json"},
          "items":[
            {"status":"confirmed","resolved":true,"included":true,"question":"问1","answer":"答1","source_links":[{"anchor":"src_0001","citation":1}]},
            {"status":"needs_review","resolved":"true","included":0,"question":"问2","answer":"答2"},
            {"status":"deleted","resolved":false,"included":false,"question":"问3","answer":"答3"},
            {"status":"weird","question":"问4","answer":"答4"},
            "skip"
          ]
        }
        """;

    private static void PreviewQa(Action<bool, string> check)
    {
        var p = FormPreviewParser.Preview(Resp(QaJson));
        check(p is not null, "qa parsed");
        if (p is null) return;
        check(p.Items.Count == 4, "qa object items only");
        Eq(check, FormPreviewText.DigestLine(p, p.View, p.View.Kind),
            "preview id=prv_3 · preview_digest=pd3 · preview_html_digest=phd3 · form=qa@1.0.0 · view=list · items=3 · pages=0 · empty=true", "qa digest line");
        Eq(check, FormPreviewText.ParityLine(p.ExportParity, true),
            "export_parity: aligned=true · format=json · preview_text_digest= · expected_text_digest= · export_digest= · 预览与真实导出可见文本一致（对齐）", "sparse parity line");
        Eq(check, FormPreviewText.QaLine(p.Items[0]), "[已确认 · resolved=true · included=true] 问1\n    答：答1\n    来源=src_0001[1]", "qa confirmed line");
        Eq(check, FormPreviewText.QaLine(p.Items[1]), "[待复核 · resolved=false · included=false] 问2\n    答：答2\n    来源=(无来源锚点)", "qa strict bool + needs_review line");
        Eq(check, FormPreviewText.QaLine(p.Items[2]), "[已删除（不进导出） · resolved=false · included=false] 问3\n    答：答3\n    来源=(无来源锚点)", "qa deleted line");
        Eq(check, FormPreviewText.QaLine(p.Items[3]), "[待确认 · resolved=false · included=false] 问4\n    答：答4\n    来源=(无来源锚点)", "qa default status line");
        Eq(check, FormPreviewText.QaStatus(), "已加载问答专用预览：list 问答列表 · status/resolved 文字化 · deleted 不进导出", "qa status");
        Eq(check, FormPreviewText.UnknownStatus("chart"), "已加载预览：view.kind=chart（未知视图，仅显示摘要）", "unknown view status");
        check(FormPreviewParser.Preview(Resp("[1,2]")) is null, "non-object preview rejected");
        check(FormPreviewParser.Preview(CoreResponse.Parse("{\"ok\":true,\"exit\":0}")) is null, "missing preview rejected");
        check(FormPreviewParser.Document(Resp("null")) is null, "null preview rejected");
    }

    private const string SourceJson = """
        {
          "preview_id":"prv_1","anchor":"src_0001","resolved":true,
          "links":[
            {"anchor":"src_0001","kind":"point_unit","ref":"pt_1","version":1,"state":"fresh","path":"point-units/pt_1/v1.json","locator":"statement","digest":"d1","current_digest":"d1","excerpt":"摘录1","resolved":true},
            {"anchor":"src_0002","kind":"computed_number","ref":"cn_1","version":"2","state":"stale","path":"computed-numbers/cn_1/v2.json","locator":"value","digest":"d2","current_digest":"d3","excerpt":"摘录2","resolved":false},
            "skip"
          ],
          "issues":[{"code":"source_stale","path":"$.links[1]","message":"过期","fix":"重新生成"},"skip"]
        }
        """;

    private static void SourceResult(Action<bool, string> check)
    {
        var o = FormPreviewParser.Source(Resp(SourceJson));
        check(o is not null, "source response parsed");
        if (o is null) return;
        check(o.Links.Count == 2 && o.Issues.Count == 1, "source arrays skip non-objects");
        var expected = string.Join("\n", new[]
        {
            "回源解析 preview=prv_1 · anchor=src_0001 · resolved=true",
            "  [src_0001] kind=point_unit ref=pt_1 v1 state=fresh",
            "      path=point-units/pt_1/v1.json · locator=statement",
            "      digest=d1 · current_digest=d1",
            "      excerpt=摘录1",
            "  [src_0002] kind=computed_number ref=cn_1 v2 state=stale",
            "      path=computed-numbers/cn_1/v2.json · locator=value",
            "      digest=d2 · current_digest=d3",
            "      excerpt=摘录2",
            "      ! 未解析（缺失/过期不造假链接）",
            "  ! [source_stale] $.links[1]: 过期 → 修：重新生成",
        });
        Eq(check, FormPreviewText.SourceResult(o), expected, "source result text");
        Eq(check, FormPreviewText.SourceStatus(o), "回源完成：anchor=src_0001 · resolved=true", "source status");
        check(FormPreviewParser.Source(Resp("[]")) is null, "non-object source rejected");
    }

    private const string VerifyJson = """
        {
          "valid":true,"stale":false,"freshness_checked":true,
          "preview_digest_matches":true,"preview_html_digest_matches":true,"id_matches":true,
          "export_parity":{"aligned":true,"digests_match":true,"recorded_aligned":true},
          "current_artifact_digest":"cad","current_preview_digest":"cpd","current_matches":true,
          "issues":[{"severity":"warning","code":"W1","path":"$.x","message":"警告","fix":"处理"},"skip"]
        }
        """;

    private static void VerifyResult(Action<bool, string> check)
    {
        var o = FormPreviewParser.Verify(Resp(VerifyJson));
        check(o is not null, "verify response parsed");
        if (o is null) return;
        check(o.Valid && !o.Stale && o.FreshnessChecked && o.PreviewDigestMatches && o.PreviewHtmlDigestMatches && o.IdMatches, "verify bool fields");
        var expected = string.Join("\n", new[]
        {
            "复核：valid=true · stale=false · freshness_checked=true",
            "  preview_digest matches=true · preview_html_digest matches=true · id matches=true",
            "  export parity: aligned=true · digests_match=true · recorded_aligned=true",
            "  current_artifact_digest=cad · current_preview_digest=cpd · current_matches=true",
            "  ! [warning W1] $.x: 警告 → 修：处理",
        });
        Eq(check, FormPreviewText.VerifyResult(o), expected, "verify result text");
        Eq(check, FormPreviewText.VerifyStatus(o), "复核完成：valid=true（当前稿与导出一致）", "verify valid status");
        var bad = FormPreviewParser.Verify(Resp("{\"valid\":\"true\",\"stale\":1,\"export_parity\":{\"aligned\":\"true\"}}"));
        check(bad is not null && !bad.Valid && !bad.Stale && !bad.ExportParity.Aligned, "verify strict bool only");
        if (bad is not null)
            Eq(check, FormPreviewText.VerifyStatus(bad), "复核完成：valid=false（不能通过：按 issues 修）", "verify invalid status");
        check(FormPreviewParser.Verify(Resp("[]")) is null, "non-object verify rejected");
    }

    private static void InlineArtifact(Action<bool, string> check)
    {
        check(FormPreviewDocument.ParseArtifact("{\"schema\":\"nf-projection-graph/1\"}") is not null, "artifact object parsed");
        check(FormPreviewDocument.ParseArtifact("[1,2]") is null, "artifact array is not object");
        check(FormPreviewDocument.ParseArtifact("null") is null, "artifact null is not object");
        var threw = false;
        try { FormPreviewDocument.ParseArtifact("{bad"); }
        catch (System.Text.Json.JsonException) { threw = true; }
        check(threw, "artifact syntax error propagates to page catch");
    }
}
