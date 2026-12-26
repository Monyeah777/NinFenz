using NFStudio.App.Core.Domain.Point;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>A-02：PointPage typed view / parser / 旧文案逐字单测（不依赖 core/UI）。</summary>
internal static class PointViewTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            CoreUxTextTestCatalog.InstallZh();
            ListParsing(check);
            ShowParsing(check);
            UsageParsing(check);
            ViewsPreview(check);
            OperationAndRender(check);
            SourceParsing(check);
        }
        catch (Exception ex)
        {
            check(false, "PointViewTests crashed: " + ex.Message);
        }
    }

    private static CoreResponse Resp(string resultJson)
    {
        var envelope = "{\"ok\":true,\"exit\":0,\"result\":" + resultJson + "}";
        return CoreResponse.Parse(envelope);
    }

    private static void ListParsing(Action<bool, string> check)
    {
        var list = PointViewParser.List(Resp("""
        {"schema":"nf-point-list/1","points":[{"id":"pt_0123456789abcdef","title":"成本下降","statement":"成本下降了。","version":2,"state":"valid","usage":{"total":3,"fresh":2,"stale":1}}],"count":1,"scanned":2,"invalid":[{"path":"point-units/pt_bad","message":"坏记录"}]}
        """));
        check(list is { Points.Count: 1 } && list.Count == 1 && list.Scanned == 2 && list.Invalid?.Count == 1, "point list typed parsed");
        var item = list?.Points?[0];
        if (item is null) { check(false, "point list item parsed"); return; }
        check(PointText.ListLine(0, item) ==
            "0｜pt_0123456789abcdef v2 · [✓ VALID] · usage=3(stale=1) · 成本下降 — 成本下降了。", "point list line old text");
        check(PointText.LibraryStatus(list!) == "要点 1 条（扫描 2 条记录）· 无效记录 1 条", "library status old text");
        var invalidState = list!.Points?[0] is not null ? Resp("""
        {"points":[{"id":"pt_x","version":1,"state":"invalid","title":"t","statement":"s","usage":null}],"count":1,"scanned":1}
        """) : null;
        var bad = invalidState is null ? null : PointViewParser.List(invalidState);
        check(bad?.Points?[0] is { } bi && PointText.ListLine(1, bi) ==
            "1｜pt_x v1 · [⚠ INVALID] · usage=(stale=) · t — s", "point list invalid/missing usage old text");
        check(PointViewParser.List(Resp("{\"count\":0}")) is null, "point list missing points falls back");
        check(PointViewParser.List(Resp("{\"points\":null}")) is null, "point list null points falls back");
        check(PointViewParser.List(Resp("[]")) is null, "point list non-object falls back");
        var empty = PointViewParser.List(Resp("{\"points\":[],\"count\":0,\"scanned\":0}"));
        check(empty is { Points.Count: 0 } && PointText.LibraryStatus(empty) == "要点 0 条（扫描 0 条记录）· 无效记录 0 条", "point list empty ok");
    }

    private static void ShowParsing(Action<bool, string> check)
    {
        var show = PointViewParser.Show(Resp("""
        {"schema":"nf-point-show/1","found":true,"point":{"schema":"nf-point-unit/1","id":"pt_aaa","version":2,"title":"成本下降","statement":"成本下降了。","labels":["cost","\u4E2D\u6587"],"source":{"claim_refs":[{"ledger_id":"ldg_1","claim_id":"clm_1","evidence_sha256":"ev1","ledger_sha256":"ls1","ledger_path":"claim-ledgers/custom.json"},{"ledger_id":"ldg_2","claim_id":"clm_2","evidence_sha256":"ev2","ledger_sha256":"ls2"}],"input_refs":[{"kind":"file","id":"input_1","digest":"dg1","locator":"inputs/data.txt"}]},"created_at":"2026-12-25T00:00:00Z","updated_at":"2026-12-25T01:00:00Z","by":"user","point_digest":"0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"},"state":"invalid","issues":[{"code":"NF-PT-009","path":"$.source.claim_refs[0]","message":"坏证据","fix":"换 ledger"}],"current_version":2,"is_current":true,"versions":[{"version":1,"point_digest":"aaaaaaaaaaaaaaaaaaaaaaaaaaaa","updated_at":"old","by":"u1","is_current":false},{"version":2,"point_digest":"0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef","updated_at":"now","by":"user","is_current":true}]}
        """));
        check(show is { Point.Id: "pt_aaa", Sources.Count: 3, Issues.Count: 1 }, "point show typed parsed");
        if (show is null) return;
        var detail = "要点 pt_aaa v2/2 · ⚠ INVALID · 成本下降 · labels=[\"cost\",\"\\u4E2D\\u6587\"] · updated_at=2026-12-25T01:00:00Z by=user"
            + " · point_digest=0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef · is_current=true"
            + "\nstatement（唯一 canonical 文本）: 成本下降了。";
        check(PointText.DetailText(show) == detail, "point detail old text (labels JSON text escaped)");
        check(PointText.IssueLine(show.Issues![0]!) == "[NF-PT-009] $.source.claim_refs[0] · 坏证据 → 修复：换 ledger", "issue line old text");
        check(PointText.IssuesError(show.Issues!) ==
            "来源/证据问题（要点仍可读，但不构成有效依据）：[NF-PT-009] $.source.claim_refs[0] · 坏证据 → 修复：换 ledger", "issues error old text");
        check(show.Sources[0].ListKind == "claim" && show.Sources[2].ListKind == "input", "source list order claim then input");
        check(PointText.SourceLine(0, show.Sources[0]) == "0｜claim · ledger=ldg_1 · claim=clm_1 · evidence_sha256=ev1", "claim source line old text");
        check(PointText.SourceLine(2, show.Sources[2]) == "2｜input · file · input_1 · locator=inputs/data.txt · digest=dg1", "input source line old text");
        check(PointText.SourceSummaryText(3) == "来源定位（选中来源后显示可跳 locator；claim 是证据层，不在本页修改）：共 3 条", "source summary old text");
        check(PointText.SourceSummaryText(0) == "来源定位（选中来源后显示可跳 locator；claim 是证据层，不在本页修改）：无", "source summary zero old text");
        check(PointText.SourceJump(show.Sources[0]) ==
            "跳来源（claim，证据层）：claim-ledgers/custom.json#/claims/clm_1 · ledger_sha256=ls1 · evidence=claim-evidence/ev1.json · claim 仍是依据，要点只是表述", "claim jump with ledger_path old text");
        check(PointText.SourceJump(show.Sources[1]) ==
            "跳来源（claim，证据层）：claim-ledgers/ldg_2.json#/claims/clm_2 · ledger_sha256=ls2 · evidence=claim-evidence/ev2.json · claim 仍是依据，要点只是表述", "claim jump default path old text");
        check(PointText.SourceJump(show.Sources[2]) ==
            "跳来源（input）：locator=inputs/data.txt · kind=file · id=input_1 · sha256=dg1（root 内相对路径，摘要不符即 invalid）", "input jump old text");
        check(PointText.VersionsText(show.Versions) ==
            "版本历史（旧版本仍可读，不可无版本覆盖）：v1 · aaaaaaaaaaaa · old by u1；v2★ · 0123456789ab · now by user", "versions old text");
        check(PointText.HistoryText("pt_aaa") ==
            "旧版本仍可读：nf point show pt_aaa --version N；旧 view 的旧渲染保留在 point-view-history/pt_aaa/。", "history old text");
        check(PointViewParser.Show(Resp("{\"found\":false}")) is null, "point show missing point falls back");
        check(PointViewParser.Show(Resp("[]")) is null, "point show non-object falls back");
        var noSource = PointViewParser.Show(Resp("{\"point\":{\"id\":\"pt_b\",\"source\":{\"claim_refs\":[]}}}"));
        check(noSource is { Sources.Count: 0 }, "point show empty source list");
    }

    private static void UsageParsing(Action<bool, string> check)
    {
        var usage = PointViewParser.Usage(Resp("""
        {"schema":"nf-point-usage/1","point_state":"valid","by_form":{"longform":1,"card":1,"qa":1},"summary":{"total":3,"fresh":2,"stale":1},"used_by":[{"form":"longform","view_id":"ptv_1","doc":"guide-main","path":"body/0","state":"stale","stale":true,"point_version":1,"point_digest":"pd1","render_digest":"rd1","locator":"path:point-views/pt_a/ptv_1.json#/point_id","address":"nf://point-view/ptv_1"},{"form":"card","view_id":"ptv_2","doc":"card-3","path":"cards[0].line","state":"fresh","stale":false,"point_version":2,"point_digest":"pd2","render_digest":"rd2","locator":"path:point-views/pt_a/ptv_2.json#/point_id","address":"nf://point-view/ptv_2"}],"scope":{"scanned_dirs":["point-views/pt_a"],"views_scanned":2,"forms":["longform","card","qa"]},"usage_digest":"ud1","invalid":[{"path":"point-views/pt_a/bad.json","message":"非法"}]}
        """));
        check(usage is { UsedBy.Count: 2, Invalid.Count: 1 } && usage.Summary?.Total == 3, "point usage typed parsed");
        if (usage is null) return;
        check(PointText.UsageSummaryText(usage) ==
            "被谁引用：total=3 fresh=2 stale=1 · by_form longform=1 card=1 qa=1 · point_state=✓ VALID · usage_digest=ud1 · scope={\"scanned_dirs\":[\"point-views/pt_a\"],\"views_scanned\":2,\"forms\":[\"longform\",\"card\",\"qa\"]}",
            "usage summary old text (scope JSON text)");
        check(PointText.UsageLine(0, usage.UsedBy![0]!) ==
            "0｜[longform] ⚠ STALE（需重渲染） · doc=guide-main path=body/0 · view=ptv_1 · point v1", "usage stale line old text");
        check(PointText.UsageLine(1, usage.UsedBy![1]!) ==
            "1｜[card] ✓ FRESH · doc=card-3 path=cards[0].line · view=ptv_2 · point v2", "usage fresh line old text");
        check(PointText.UsageJumpText(usage.UsedBy![1]!) ==
            "跳引用（card · ✓ FRESH）：locator=path:point-views/pt_a/ptv_2.json#/point_id · address=nf://point-view/ptv_2 · doc=card-3 path=cards[0].line · view=ptv_2 · 所钉 point v2 digest=pd2",
            "usage jump old text");
        check(PointText.UsageInvalidError(usage.Invalid!) ==
            "无效 view 记录（不静默漏）：point-views/pt_a/bad.json（非法）", "usage invalid old text");
        check(PointViewParser.Usage(Resp("{\"summary\":{}}")) is null, "usage missing used_by falls back");
        check(PointViewParser.Usage(Resp("{\"used_by\":null}")) is null, "usage null used_by falls back");
        check(PointViewParser.Usage(Resp("[]")) is null, "usage non-object falls back");
    }

    private static void ViewsPreview(Action<bool, string> check)
    {
        var views = PointViewParser.ListViews(Resp("""
        {"schema":"nf-point-view-list/1","views":[{"view_id":"ptv_1","form":"longform","state":"fresh","stale":false,"rendered_text":"成本下降了。","render_digest":"rd1","point_digest":"pd2","point_version":2,"current_point_version":2},{"view":{"question":"这个要点说了什么？"},"view_id":"ptv_2","form":"card","state":"stale","stale":true,"rendered_text":"成本下降了。","render_digest":"rd2","point_digest":"pd1","point_version":1,"current_point_version":2},{"view":{"question":"这个要点说了什么？"},"view_id":"ptv_3","form":"qa","state":"fresh","stale":false,"rendered_text":"成本下降了。","render_digest":"rd3","point_digest":"pd2","point_version":2,"current_point_version":2}],"count":3}
        """));
        check(views is { Views.Count: 3 }, "point views typed parsed");
        if (views is null) return;
        var p = PointText.Preview(views);
        check(p.Longform == "成本下降了。" && p.Card == "成本下降了。" && p.QaAnswer == "成本下降了。", "preview rendered text");
        check(p.QaQuestion == "Q: 这个要点说了什么？", "preview qa question old text");
        check(p.StateText == "三形态状态：longform=✓ FRESH（v2→当前 v2） · card=⚠ STALE（v1→当前 v2） · card 需 nf point render / 点「重渲染该点三形态」 · qa=✓ FRESH（v2→当前 v2）", "preview state old text");
        check(p.DigestText == "longform: view=ptv_1 · render_digest=rd1 · point_digest=pd2\ncard: view=ptv_2 · render_digest=rd2 · point_digest=pd1\nqa: view=ptv_3 · render_digest=rd3 · point_digest=pd2", "preview digest old text");
        var none = PointText.Preview(new PointViewsView { Views = new List<PointViewStateView?>() });
        check(none.Longform == "（未绑定 longform view：点「应用到三形态」）" && none.Card == "（未绑定 card view：点「应用到三形态」）"
            && none.QaQuestion == "" && none.QaAnswer == "（未绑定 qa view：点「应用到三形态」）", "preview unbound fallback old text");
        check(none.StateText == "尚无 view（三个形态都只引用 point，不复制正文）。" && none.DigestText == "", "preview empty state old text");
        var partial = PointText.Preview(new PointViewsView { Views = new List<PointViewStateView?> { new() { Form = "longform", State = "invalid", RenderedText = "x" } } });
        check(partial.Card.StartsWith("（未绑定 card view") && partial.StateText.Contains("longform=⚠ INVALID（v→当前 v）"), "preview partial/invalid old text");
        check(PointViewParser.ListViews(Resp("{\"count\":0}")) is null, "views missing views falls back");
        check(PointViewParser.ListViews(Resp("[]")) is null, "views non-object falls back");
        var st = PointViewParser.ViewShow(Resp("{\"view_id\":\"ptv_9\",\"form\":\"card\",\"state\":\"stale\",\"stale\":true,\"rendered_text\":\"旧文本\",\"point_version\":1,\"current_point_version\":2}"));
        check(st is not null && PointText.PreviewFromUsageText(st) ==
            "从引用跳转到 view ptv_9：form=card state=stale · 渲染=旧文本 · ⚠ 旧 view 仍钉 v1，当前 point v2，不得当最新", "preview from usage stale old text");
        var fresh = PointViewParser.ViewShow(Resp("{\"view_id\":\"ptv_9\",\"form\":\"qa\",\"state\":\"fresh\",\"stale\":false,\"rendered_text\":\"新文本\",\"point_version\":2,\"current_point_version\":2}"));
        check(fresh is not null && PointText.PreviewFromUsageText(fresh) ==
            "从引用跳转到 view ptv_9：form=qa state=fresh · 渲染=新文本", "preview from usage fresh old text");
        check(PointViewParser.ViewShow(Resp("null")) is null, "view show null result falls back");
    }

    private static void OperationAndRender(Action<bool, string> check)
    {
        var created = PointViewParser.Operation(Resp("""
        {"action":"create","ok":true,"already":false,"point":{"id":"pt_a","version":1,"point_digest":"pd"}}
        """));
        check(created is { Point: { } } && PointText.CreatedStatus(created!) == "要点已创建：pt_a v1 · point_digest=pd", "create status old text");
        var already = PointViewParser.Operation(Resp("{\"action\":\"create\",\"already\":true,\"point\":{\"id\":\"pt_a\",\"version\":1,\"point_digest\":\"pd\"}}"));
        check(already is not null && PointText.CreatedStatus(already) == "要点已存在(already)：pt_a v1 · point_digest=pd", "create already status old text");
        var nochange = PointViewParser.Operation(Resp("{\"already\":true,\"point\":{\"id\":\"pt_a\",\"version\":3}}"));
        check(nochange is not null && PointText.EditAlreadyStatus(nochange) == "无变更：仍是 v3（零写入）。", "edit already status old text");
        var saved = PointViewParser.Operation(Resp("""
        {"action":"edit","already":false,"point":{"id":"pt_a","version":3,"point_digest":"pd3"},"previous_version":2,"changed":["statement"]}
        """));
        check(saved is not null && PointText.EditSavedStatus(saved) ==
            "已保存 statement：v2 → v3 · changed=[\"statement\"] · point_digest=pd3；旧 view 现在 stale，点「重渲染该点三形态」同步。", "edit saved status old text");
        var rerender = PointViewParser.Render(Resp("""
        {"action":"render","already":false,"changed":2,"total":2,"point_version":3,"point_digest":"pd3"}
        """));
        check(rerender is not null && PointText.RerenderStatus(rerender) ==
            "重渲染完成：changed=2 total=2 · point v3 digest=pd3；三形态已从同一 statement 同步。", "rerender status old text");
        var synced = PointViewParser.Render(Resp("{\"action\":\"render\",\"already\":true,\"changed\":0,\"total\":0,\"point_version\":3,\"point_digest\":\"pd3\"}"));
        check(synced is not null && PointText.RerenderStatus(synced) ==
            "重渲染完成：changed=0 total=0（已同步，零写入） · point v3 digest=pd3；三形态已从同一 statement 同步。", "rerender already status old text");
        check(PointViewParser.Operation(Resp("[]")) is null && PointViewParser.Render(Resp("null")) is null, "operation/render invalid shapes fall back");
        var viewCreate = PointViewParser.Render(Resp("{\"action\":\"view-create\",\"already\":false,\"total\":1,\"changed\":1}"));
        check(viewCreate is not null, "view-create response parses as render view");
    }

    private static void SourceParsing(Action<bool, string> check)
    {
        var ok = PointPageViewModel.ParseSource("{\"claim_refs\":[{\"claim_id\":\"c\"}]}");
        check(ok.Source is not null && ok.Error is null && ok.Source.Document.ContainsKey("claim_refs"), "source object parsed");
        var empty = PointPageViewModel.ParseSource("   ");
        check(empty.Source is null && empty.Error == "source 必须是 JSON 对象：claim_refs 或 input_refs 至少一条（无来源要点不成立）。", "source blank old error");
        var array = PointPageViewModel.ParseSource("[1,2]");
        check(array.Source is null && array.Error == empty.Error, "source non-object old error");
        var nullText = PointPageViewModel.ParseSource("null");
        check(nullText.Source is null && nullText.Error == empty.Error, "source null old error");
        var bad = PointPageViewModel.ParseSource("{\"claim_refs\":");
        check(bad.Source is null && bad.Error is not null && bad.Error.StartsWith("source JSON 解析失败：") && bad.Error.Length > "source JSON 解析失败：".Length, "source invalid JSON keeps parser message");
        var okNull = PointPageViewModel.ParseSource(null);
        check(okNull.Source is null && okNull.Error == empty.Error, "source null text old error");
    }
}
