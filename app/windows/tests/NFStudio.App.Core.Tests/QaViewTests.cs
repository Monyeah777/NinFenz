using System.Text.Json;
using NFStudio.App.Core.Domain.Qa;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>A-02：QaPage typed view / parser / view model 单测（不依赖 core/UI）。
/// 逐项核对旧页面 PageUi.S / as 对象 / is 数组 / Count / GetValue&lt;bool&gt; 的读取语义。</summary>
internal static class QaViewTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            TextSemantics(check);
            ListShape(check);
            RuleShape(check);
            ShowShape(check);
            SourceMapShape(check);
            WriteShape(check);
            ViewModelRules(check);
            BoundaryShape(check);
        }
        catch (Exception ex)
        {
            check(false, "QaViewTests crashed: " + ex.Message);
        }
    }

    private static CoreResponse Resp(string resultJson) =>
        CoreResponse.Parse("{\"ok\":true,\"exit\":0,\"result\":" + resultJson + "}");

    private static CoreResponse ErrorResp() =>
        CoreResponse.Parse("{\"ok\":false,\"exit\":1,\"error\":{\"code\":\"NF-QA-002\",\"message\":\"m\",\"fix\":\"f\",\"exit\":1}}");

    private static JsonElement El(string json)
    {
        using var doc = JsonDocument.Parse(json);
        return doc.RootElement.Clone();
    }

    private static void TextSemantics(Action<bool, string> check)
    {
        check(QaText.NodeText(null) == "", "qa node text null empty");
        check(QaText.NodeText(El("null")) == "", "qa node text json null empty");
        check(QaText.NodeText(El("\"hi\"")) == "hi", "qa node text string raw");
        check(QaText.NodeText(El("12")) == "12", "qa node text number");
        check(QaText.NodeText(El("true")) == "true", "qa node text bool");
        check(QaText.NodeText(El("{\"b\":2,\"a\":1}")) == "{\"b\":2,\"a\":1}", "qa node text object compact json");
        check(QaText.NodeText(El("[1,true,\"x\"]")) == "[1,true,\"x\"]", "qa node text array compact json");

        var obj = El("{\"a\":\"x\",\"n\":3,\"b\":false,\"o\":{\"k\":1}}");
        check(QaText.Str(obj, "a") == "x", "qa str string raw");
        check(QaText.Str(obj, "n") == "3", "qa str number text");
        check(QaText.Str(obj, "b") == "false", "qa str bool text");
        check(QaText.Str(obj, "o") == "{\"k\":1}", "qa str object compact");
        check(QaText.Str(obj, "missing") == "", "qa str missing empty");
        check(QaText.Str(El("[]"), "a") == "", "qa str non-object empty");

        check(QaText.StrictTrue(El("true")), "qa strict true bool true");
        check(!QaText.StrictTrue(El("\"true\"")), "qa strict true string true false");
        check(!QaText.StrictTrue(El("1")), "qa strict true number false");
        check(!QaText.StrictTrue(El("null")), "qa strict true null false");
        check(!QaText.StrictTrue(null), "qa strict true missing false");
        check(QaText.StrictTrue(obj, "missing") == false, "qa strict true obj missing false");
        check(QaText.StrictTrue(El("{\"b\":true}"), "b"), "qa strict true obj bool true");
        check(!QaText.StrictTrue(El("{\"b\":\"true\"}"), "b"), "qa strict true obj string true false");

        check(QaText.Short(null) == "", "qa short null empty");
        check(QaText.Short("abc") == "abc", "qa short keeps short");
        check(QaText.Short("1234567890123456") == "1234567890123456", "qa short keeps 16");
        check(QaText.Short("0123456789abcdefXYZ") == "0123456789abcdef…", "qa short truncates 16 plus ellipsis");
    }

    private static void ListShape(Action<bool, string> check)
    {
        const string json = """
            {"count": 3,
             "sets": [
               {"id": "qaset_a", "title": "集一", "state": "fresh", "ready": true, "item_count": 2,
                "set_digest": "0123456789abcdefXYZ",
                "status_counts": {"candidate": 1, "needs_review": 0, "confirmed": 1, "deleted": 0},
                "pending": {"changed": 1, "added": 2, "removed": 3, "unchanged": 4}},
               "junk", 7, null, [1],
               {"id": "qaset_b", "title": 42, "state": true, "ready": "yes", "item_count": "7",
                "set_digest": "d", "status_counts": "nope", "pending": []}
             ]}
            """;
        var r = QaViewParser.List(Resp(json));
        check(r is not null, "qa list parsed");
        if (r is null) return;
        check(r.Count == "3", "qa list count text");
        check(r.Sets.Count == 2, "qa list skips non-object entries");
        var a = r.Sets[0];
        check(a.Id == "qaset_a" && a.Title == "集一" && a.State == "fresh" && a.Ready == "true" && a.ItemCount == "2", "qa set summary fields");
        check(a.SetDigest == "0123456789abcdefXYZ" && QaText.Short(a.SetDigest) == "0123456789abcdef…", "qa set summary digest raw and short");
        check(a.StatusCounts is not null && a.StatusCounts.Candidate == "1" && a.StatusCounts.NeedsReview == "0" && a.StatusCounts.Confirmed == "1" && a.StatusCounts.Deleted == "0", "qa set summary status counts");
        check(a.Pending is not null && a.Pending.Changed == "1" && a.Pending.Added == "2" && a.Pending.Removed == "3" && a.Pending.Unchanged == "4", "qa set summary pending");
        var b = r.Sets[1];
        check(b.Title == "42" && b.State == "true" && b.Ready == "yes" && b.ItemCount == "7" && b.SetDigest == "d", "qa set summary non-string scalars raw text");
        check(b.StatusCounts is null && b.Pending is null, "qa set summary non-object status counts/pending null");

        var bare = QaViewParser.List(Resp("{}"));
        check(bare is not null && bare.Count == "" && bare.Sets.Count == 0, "qa list empty object");
        var nonArray = QaViewParser.List(Resp("{\"sets\":{\"id\":\"x\"}}"));
        check(nonArray is not null && nonArray.Sets.Count == 0, "qa list non-array sets empty");
    }

    private static void RuleShape(Action<bool, string> check)
    {
        const string json = """
            {"id": "qa_one_per_point", "builtin": true, "rule_digest": "sha256:abcdef0123456789", "valid": true,
             "rule": {"question": "Q {title}", "answer": "A {statement}", "source_kind": "point_unit",
                      "one_per_source": true, "status": "candidate", "max_items": 100}}
            """;
        var r = QaViewParser.Rule(Resp(json));
        check(r is not null, "qa rule parsed");
        if (r is null) return;
        check(r.Id == "qa_one_per_point" && r.Builtin == "true" && r.RuleDigest == "sha256:abcdef0123456789" && r.Valid == "true", "qa rule envelope fields");
        check(r.Rule is not null && r.Rule.Question == "Q {title}" && r.Rule.Answer == "A {statement}" && r.Rule.SourceKind == "point_unit", "qa rule body text fields");
        check(r.Rule is not null && r.Rule.OnePerSource == "true" && r.Rule.Status == "candidate" && r.Rule.MaxItems == "100", "qa rule body bool/number as raw text");

        var missingRule = QaViewParser.Rule(Resp("{\"id\":\"x\"}"));
        check(missingRule is not null && missingRule.Rule is null && missingRule.Id == "x", "qa rule missing body null");
        var nonObjectRule = QaViewParser.Rule(Resp("{\"rule\":\"text\"}"));
        check(nonObjectRule is not null && nonObjectRule.Rule is null, "qa rule non-object body null");
        var wrongCase = QaViewParser.Rule(Resp("{\"ID\":\"x\",\"Rule\":{\"QUESTION\":\"q\"}}"));
        check(wrongCase is not null && wrongCase.Id == "" && wrongCase.Rule is null, "qa rule property names case sensitive");
    }

    private static void ShowShape(Action<bool, string> check)
    {
        const string json = """
            {"set_digest": "sd_0123456789abcdefXYZ", "state": "outdated", "ready": true, "rule_id": "qa_one_per_point",
             "rule_version": 3, "rule_digest": "rd_0123456789abcdefXYZ", "rule_changed": true,
             "effective_status_counts": "candidate=1;confirmed=0", "historical": false,
             "set": {"id": "qaset_a", "source_graph": {"id": "proj_abc"}},
             "pending": {"changed": 1, "added": 0, "removed": 0, "unchanged": 2},
             "pending_summary": {"changed": 1, "added": 2, "removed": 3, "unchanged": 4},
             "issues": [{"code": "NF-QA-015", "path": "items[0]", "message": "坏", "fix": "修"}, "junk", 3],
             "items": [
               {"qa_id": "qa_1111111111111111", "state": "outdated", "question": "问题一", "answer": "答案一",
                "ordinal": 1, "status": "confirmed", "effective_status": "needs_review", "item_digest": "idig",
                "edits_count": 2, "history_count": 3, "edits": [{"x": 1}], "history": {"h": 1},
                "source_refs": [{"source_id": "src_0", "kind": "point_unit", "ref": "pt_0", "version": 2,
                                   "digest": "dg", "path": "point-units/p.json", "locator": "statement", "quote": "引文"},
                                 "junk", 5]},
               "junk", 42
             ]}
            """;
        var r = QaViewParser.Show(Resp(json));
        check(r is not null, "qa show parsed");
        if (r is null) return;
        check(r.SetDigest == "sd_0123456789abcdefXYZ" && r.State == "outdated" && r.Ready == "true", "qa show header fields");
        check(r.RuleId == "qa_one_per_point" && r.RuleVersion == "3" && r.RuleDigest == "rd_0123456789abcdefXYZ" && r.RuleChanged == "true", "qa show rule fields");
        check(r.EffectiveStatusCounts == "candidate=1;confirmed=0" && !r.Historical && r.SourceGraphId == "proj_abc", "qa show counts/historical/source graph nested in set");
        check(r.Pending is not null && r.Pending.Changed == "1" && r.Pending.Unchanged == "2", "qa show pending");
        check(r.PendingSummary is not null && r.PendingSummary.Changed == "1" && r.PendingSummary.Added == "2" && r.PendingSummary.Removed == "3" && r.PendingSummary.Unchanged == "4", "qa show pending summary");
        check(r.Issues.Count == 1 && r.Issues[0].Code == "NF-QA-015" && r.Issues[0].Path == "items[0]" && r.Issues[0].Message == "坏" && r.Issues[0].Fix == "修", "qa show issues skip non-objects");
        check(r.Items.Count == 1, "qa show items skip non-objects");
        var it = r.Items[0];
        check(it.QaId == "qa_1111111111111111" && it.State == "outdated" && it.Question == "问题一" && it.Answer == "答案一", "qa item text fields");
        check(it.Ordinal == "1" && it.Status == "confirmed" && it.EffectiveStatus == "needs_review", "qa item status/ordinal fields");
        check(it.ItemDigest == "idig" && it.EditsCount == "2" && it.HistoryCount == "3" && it.Edits == "[{\"x\":1}]" && it.History == "{\"h\":1}", "qa item digest/count/raw json text");
        check(it.SourceRefs.Count == 1, "qa item source refs skip non-objects");
        var sr = it.SourceRefs[0];
        check(sr.SourceId == "src_0" && sr.Kind == "point_unit" && sr.Ref == "pt_0" && sr.Version == "2" && sr.Digest == "dg", "qa source ref identity fields");
        check(sr.Path == "point-units/p.json" && sr.Locator == "statement" && sr.Quote == "引文", "qa source ref path/locator/quote");

        var hist = QaViewParser.Show(Resp("{\"historical\":true}"));
        check(hist is not null && hist.Historical, "qa show historical bool true");
        var histStr = QaViewParser.Show(Resp("{\"historical\":\"true\"}"));
        check(histStr is not null && !histStr.Historical, "qa show historical string true false");
        var histNum = QaViewParser.Show(Resp("{\"historical\":1}"));
        check(histNum is not null && !histNum.Historical, "qa show historical number false");
        var rootGraph = QaViewParser.Show(Resp("{\"source_graph\":{\"id\":\"wrong\"}}"));
        check(rootGraph is not null && rootGraph.SourceGraphId == "", "qa show root source_graph ignored (old reads set.source_graph)");
        var badGraph = QaViewParser.Show(Resp("{\"set\":{\"source_graph\":\"x\"}}"));
        check(badGraph is not null && badGraph.SourceGraphId == "", "qa show non-object source_graph empty");
        var bare = QaViewParser.Show(Resp("{}"));
        check(bare is not null && bare.Items.Count == 0 && bare.Issues.Count == 0 && bare.SourceGraphId == "" && !bare.Historical, "qa show empty object");
        check(QaViewParser.Show(Resp("{\"set\":{\"source_graph\":{\"id\":\"g\"}}}")) is { SourceGraphId: "g" }, "qa show source_graph under set");
    }

    private static void SourceMapShape(Action<bool, string> check)
    {
        const string json = """
            {"state": "fresh", "item_count": 3, "source_count": 2, "link_count": 3,
             "map_digest": "md_0123456789abcdefXYZ",
             "by_source": [
               {"state": "valid", "source_id": "src_0", "count": 2, "ref": "pt_0",
                "recorded_digest": "rec_0123456789abcdefXYZ", "current_digest": "cur",
                "path": "p/0", "locator": "statement",
                "items": [{"qa_id": "qa_0", "status": "candidate", "effective_status": "candidate", "question": "Q0", "path": "p/0"},
                          "junk", {"qa_id": "qa_1", "status": "confirmed", "effective_status": "needs_review", "question": "Q1", "path": "p/1"}]},
               {"state": "outdated", "source_id": "src_1", "count": 0, "items": []},
               "not-object"
             ],
             "missing": [
               {"source_id": "src_2", "reason": "deleted", "message": "没了",
                "items": [{"qa_id": "qa_2", "status": "deleted", "effective_status": "deleted", "question": "Q2"}, 5]},
               "bad", 3
             ]}
            """;
        var r = QaViewParser.SourceMap(Resp(json));
        check(r is not null, "qa source map parsed");
        if (r is null) return;
        check(r.State == "fresh" && r.ItemCount == "3" && r.SourceCount == "2" && r.LinkCount == "3" && r.MapDigest == "md_0123456789abcdefXYZ", "qa source map header");
        check(r.BySource.Count == 2, "qa source map skips non-object sources");
        var b = r.BySource[0];
        check(b.State == "valid" && b.SourceId == "src_0" && b.Count == "2" && b.Ref == "pt_0", "qa source entry identity");
        check(b.RecordedDigest == "rec_0123456789abcdefXYZ" && b.CurrentDigest == "cur" && b.Path == "p/0" && b.Locator == "statement", "qa source entry digests/path");
        check(b.Items.Count == 2 && b.Items[0].QaId == "qa_0" && b.Items[0].Status == "candidate" && b.Items[0].Path == "p/0", "qa source map items");
        check(b.Items[1].QaId == "qa_1" && b.Items[1].Status == "confirmed" && b.Items[1].EffectiveStatus == "needs_review" && b.Items[1].Question == "Q1" && b.Items[1].Path == "p/1", "qa source map second item");
        check(r.BySource[1].SourceId == "src_1" && r.BySource[1].Items.Count == 0 && r.BySource[1].Path == "", "qa source entry defaults");
        check(r.MissingCount == 3, "qa source map missing count includes non-object entries (old array Count)");
        check(r.Missing.Count == 1, "qa source map missing skips non-object entries");
        var mm = r.Missing[0];
        check(mm.SourceId == "src_2" && mm.Reason == "deleted" && mm.Message == "没了", "qa missing source fields");
        check(mm.Items.Count == 1 && mm.Items[0].QaId == "qa_2" && mm.Items[0].Status == "deleted" && mm.Items[0].Question == "Q2" && mm.Items[0].Path == "", "qa missing source items");

        var none = QaViewParser.SourceMap(Resp("{}"));
        check(none is not null && none.MissingCount == 0 && none.Missing.Count == 0 && none.BySource.Count == 0, "qa source map empty object");
        var badMissing = QaViewParser.SourceMap(Resp("{\"missing\":\"x\"}"));
        check(badMissing is not null && badMissing.MissingCount == 0, "qa source map non-array missing count zero");
        var junkMissing = QaViewParser.SourceMap(Resp("{\"missing\":[\"a\",2,null]}"));
        check(junkMissing is not null && junkMissing.MissingCount == 3 && junkMissing.Missing.Count == 0, "qa source map junk missing count kept");
    }

    private static void WriteShape(Action<bool, string> check)
    {
        const string json = """
            {"previous_set_digest": "prev_digest", "untouched": 2, "set_digest": "new_0123456789abcdefXYZ",
             "already": true, "changed": [{"id": "a"}, "junk", 3], "added": "not-array", "removed": [1, 2, 3, 4]}
            """;
        var r = QaViewParser.Write(Resp(json));
        check(r is not null, "qa write parsed");
        if (r is null) return;
        check(r.PreviousSetDigest == "prev_digest" && r.Untouched == "2" && r.SetDigest == "new_0123456789abcdefXYZ", "qa write header fields");
        check(r.ChangedCount == 3 && r.AddedCount == 0 && r.RemovedCount == 4, "qa write array counts legacy semantics");
        check(r.Already, "qa write already bool true");

        var stringAlready = QaViewParser.Write(Resp("{\"already\":\"true\"}"));
        check(stringAlready is not null && !stringAlready.Already, "qa write already string true false");
        var numAlready = QaViewParser.Write(Resp("{\"already\":1}"));
        check(numAlready is not null && !numAlready.Already, "qa write already number false");
        var bare = QaViewParser.Write(Resp("{}"));
        check(bare is not null && bare.PreviousSetDigest == "" && bare.Untouched == "" && bare.SetDigest == "" && bare.ChangedCount == 0 && bare.AddedCount == 0 && bare.RemovedCount == 0 && !bare.Already, "qa write empty object");
    }

    private static void ViewModelRules(Action<bool, string> check)
    {
        var vm = new QaPageViewModel();
        check(vm.SetId == "" && vm.CurrentDigest == "" && vm.PreviousDigest == "" && vm.SelectedItem == "" && vm.Items.Count == 0, "qa vm starts empty");
        var view = QaViewParser.Show(Resp("{\"set_digest\":\"d1\",\"items\":[{\"qa_id\":\"qa_0\",\"question\":\"Q0\"},{\"qa_id\":\"qa_1\"}, \"junk\"]}"));
        check(view is not null, "qa vm show parsed");
        if (view is null) return;
        vm.ApplySet("qaset_a", view);
        check(vm.SetId == "qaset_a" && vm.CurrentDigest == "d1" && vm.Items.Count == 2, "qa vm apply set");
        vm.SelectItem(view.Items[0]);
        check(vm.SelectedItem == "qa_0", "qa vm select item");
        vm.ApplyWrite(new QaWriteView { PreviousSetDigest = "p1" });
        check(vm.PreviousDigest == "p1", "qa vm apply write previous digest");
        vm.ApplyWrite(new QaWriteView { PreviousSetDigest = "" });
        check(vm.PreviousDigest == "p1", "qa vm empty previous digest keeps prior");
        var view2 = QaViewParser.Show(Resp("{\"set_digest\":\"d2\",\"items\":[{\"qa_id\":\"qa_2\"}]}"));
        check(view2 is not null, "qa vm second show parsed");
        if (view2 is null) return;
        vm.ApplySet("qaset_b", view2);
        check(vm.SetId == "qaset_b" && vm.CurrentDigest == "d2" && vm.Items.Count == 1 && vm.SelectedItem == "qa_0", "qa vm apply set replaces items and digest, keeps old selection");
        vm.ApplyWrite(new QaWriteView { PreviousSetDigest = "p2" });
        check(vm.PreviousDigest == "p2", "qa vm apply write replaces prior digest");
    }

    private static void BoundaryShape(Action<bool, string> check)
    {
        foreach (var raw in new[] { "[]", "\"text\"", "1", "true", "null" })
        {
            check(QaViewParser.List(Resp(raw)) is null, "qa list non-object result null: " + raw);
            check(QaViewParser.Rule(Resp(raw)) is null, "qa rule non-object result null: " + raw);
            check(QaViewParser.Show(Resp(raw)) is null, "qa show non-object result null: " + raw);
            check(QaViewParser.SourceMap(Resp(raw)) is null, "qa source map non-object result null: " + raw);
            check(QaViewParser.Write(Resp(raw)) is null, "qa write non-object result null: " + raw);
        }
        check(QaViewParser.List(ErrorResp()) is null, "qa list error envelope null");
        check(QaViewParser.Rule(ErrorResp()) is null, "qa rule error envelope null");
        check(QaViewParser.Show(ErrorResp()) is null, "qa show error envelope null");
        check(QaViewParser.SourceMap(ErrorResp()) is null, "qa source map error envelope null");
        check(QaViewParser.Write(ErrorResp()) is null, "qa write error envelope null");
    }
}
