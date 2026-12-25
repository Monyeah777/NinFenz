using System.Text.Json;
using System.Text.Json.Nodes;
using NFStudio.App.Core.Domain.EvidenceGap;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>A-02：EvidenceGapPage typed view / parser / view model 单测（不依赖 core/UI）。
/// 逐项核对旧页面 PageUi.S / as 对象 / AsArray / Count / ToJsonString 的读取语义。</summary>
internal static class EvidenceGapViewTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            TextSemantics(check);
            ReportShape(check);
            LinkShape(check);
            ListingShape(check);
            ViewModelRules(check);
            BoundaryShape(check);
        }
        catch (Exception ex)
        {
            check(false, "EvidenceGapViewTests crashed: " + ex.Message);
        }
    }

    private static CoreResponse Resp(string resultJson) =>
        CoreResponse.Parse("{\"ok\":true,\"exit\":0,\"result\":" + resultJson + "}");

    private static CoreResponse ErrorResp() =>
        CoreResponse.Parse("{\"ok\":false,\"exit\":1,\"error\":{\"code\":\"NF-EG-001\",\"message\":\"m\",\"fix\":\"f\",\"exit\":1}}");

    private static JsonElement El(string json)
    {
        using var doc = JsonDocument.Parse(json);
        return doc.RootElement.Clone();
    }

    private static string LegacyS(JsonNode? node)
    {
        if (node is null) return "";
        try { return node.GetValue<string>() ?? ""; } catch (InvalidOperationException) { return node.ToJsonString(); }
    }

    private static string LegacyArr(JsonNode? node)
    {
        if (node is null) return "[]";
        try { return node.ToJsonString(); }
        catch (InvalidOperationException) { return "[]"; }
    }

    private static void TextSemantics(Action<bool, string> check)
    {
        foreach (var json in new[]
        {
            "null", "\"hi\"", "12", "1.5", "true", "false",
            "{\"b\":2,\"a\":1}", "[1,true,\"x\"]", "\"中文\\n\""
        })
        {
            var legacy = LegacyS(JsonNode.Parse(json));
            check(EvidenceGapText.Text(El(json)) == legacy, "evidencegap text matches legacy S: " + json);
        }
        check(EvidenceGapText.Text((JsonElement?)null) == "", "evidencegap text missing null empty");
        check(EvidenceGapText.Text(El("null")) == "", "evidencegap text json null empty");
        check(EvidenceGapText.Text(El("\"hi\"")) == "hi", "evidencegap text string raw");
        check(EvidenceGapText.Text(El("12")) == "12", "evidencegap text number");
        check(EvidenceGapText.Text(El("true")) == "true", "evidencegap text bool");
        check(EvidenceGapText.Text(El("{\"b\":2,\"a\":1}")) == "{\"b\":2,\"a\":1}", "evidencegap text object compact json");
        check(EvidenceGapText.Text(El("[1,true,\"x\"]")) == "[1,true,\"x\"]", "evidencegap text array compact json");

        var obj = El("{\"a\":\"x\",\"n\":3,\"b\":false,\"o\":{\"k\":1},\"arr\":[1,2],\"nil\":null}");
        check(EvidenceGapText.Text(obj, "a") == "x", "evidencegap str string raw");
        check(EvidenceGapText.Text(obj, "n") == "3", "evidencegap str number text");
        check(EvidenceGapText.Text(obj, "b") == "false", "evidencegap str bool text");
        check(EvidenceGapText.Text(obj, "o") == "{\"k\":1}", "evidencegap str object compact");
        check(EvidenceGapText.Text(obj, "arr") == "[1,2]", "evidencegap str array compact");
        check(EvidenceGapText.Text(obj, "missing") == "", "evidencegap str missing empty");
        check(EvidenceGapText.Text(obj, "nil") == "", "evidencegap str json null empty");
        check(EvidenceGapText.Text(El("[]"), "a") == "", "evidencegap str non-object empty");

        check(EvidenceGapText.Object(obj, "o") is not null, "evidencegap object helper");
        check(EvidenceGapText.Object(obj, "arr") is null, "evidencegap object helper array null");
        check(EvidenceGapText.Object(obj, "nil") is null, "evidencegap object helper json null");
        check(EvidenceGapText.Object(obj, "missing") is null, "evidencegap object helper missing null");

        var items = EvidenceGapText.ArrayItems(El("{\"a\":[{\"k\":1},\"x\",null]}"), "a");
        check(items.Count == 3, "evidencegap array items keeps all elements");
        check(items[0].GetProperty("k").GetInt32() == 1, "evidencegap array items keeps object");
        check(EvidenceGapText.Text(items[1], "k") == "", "evidencegap array items scalar reads empty");
        check(EvidenceGapText.Text(items[2], "k") == "", "evidencegap array items null reads empty");
        check(EvidenceGapText.ArrayItems(El("{\"a\":{}}"), "a").Count == 0, "evidencegap array items non-array empty");
        check(EvidenceGapText.ArrayItems(El("{\"a\":null}"), "a").Count == 0, "evidencegap array items null empty");
        check(EvidenceGapText.ArrayItems(El("{}"), "a").Count == 0, "evidencegap array items missing empty");

        check(EvidenceGapText.ArrayCount(El("{\"a\":[\"x\",1,null]}"), "a") == 3, "evidencegap array count raw");
        check(EvidenceGapText.ArrayCount(El("{\"a\":{}}"), "a") == 0, "evidencegap array count non-array zero");
        check(EvidenceGapText.ArrayCount(El("{}"), "a") == 0, "evidencegap array count missing zero");

        foreach (var json in new[]
        {
            "null", "[]", "[{\"kind\":\"claim\",\"id\":\"c1\"}]", "[1,true,\"x\"]",
            "\"x\"", "9", "{\"b\":2,\"a\":1}", "\"中文\""
        })
        {
            var legacy = LegacyArr(JsonNode.Parse(json));
            check(EvidenceGapText.JsonLiteral(El("{\"c\":" + json + "}"), "c", "[]") == legacy, "evidencegap json literal matches legacy Arr: " + json);
        }
        check(EvidenceGapText.JsonLiteral(El("{}"), "c", "[]") == "[]", "evidencegap json literal missing fallback");
        check(EvidenceGapText.JsonLiteral(El("{\"c\":null}"), "c", "[]") == "[]", "evidencegap json literal null fallback");
        check(EvidenceGapText.JsonLiteral(El("[]"), "c", "[]") == "[]", "evidencegap json literal non-object fallback");

        check(EvidenceGapText.Root(Resp("{\"a\":1}")) is not null, "evidencegap root object element");
        check(EvidenceGapText.Root(Resp("[]")) is null, "evidencegap root array null");
        check(EvidenceGapText.Root(Resp("\"x\"")) is null, "evidencegap root scalar null");
        check(EvidenceGapText.Root(ErrorResp()) is null, "evidencegap root error envelope null");
        check(EvidenceGapText.Root(new CoreResponse(true, 0, null, null)) is null, "evidencegap root null result null");
    }

    private static void ReportShape(Action<bool, string> check)
    {
        const string json = """
            {"schema":"nf-evidence-gap-report/1","id":"egr_0123456789abcdef","status":"needs_evidence","ok":false,
             "report_digest":"rd","subject":{"kind":"submission","id":"sub_1","path":"slot-task-submissions/sub_1.json"},
             "summary":{"total":2,"supported":1,"needs_evidence":1,"invalid_evidence":0,"gaps":1},
             "assertions":[
               {"state":"supported","id":"as_1","kind":"assertion","line":1,"span":{"start":0,"end":5},
                "citations":[{"kind":"claim","id":"c1"}],"claim_refs":[{"claim_id":"c1"}],"text":"有引用的句子。"},
               {"state":"needs_evidence","id":"as_2","kind":"number","line":2,"text":"没有引用的数字 42。","citations":[]}
             ],
             "gaps":[
               {"id":"gap_1","assertion_id":"as_2","reason":"no_source","line":2,"offset":3,"end_offset":5,
                "text":"42","fix":"补引用",
                "fix_target":{"line":2,"span":"3..5","text_path":"$.output.text",
                  "record_path":"candidate-records/cd_0123456789abcdef.json","target_path":"drafts/draft.md",
                  "claim_ledgers_dir":"claim-ledgers","evidence_dir":"claim-evidence",
                  "link_cmd":"nf evidence-gap link --gap gap_1","recheck_cmd":"nf evidence-gap audit --candidate cd_0123456789abcdef"}}
             ],
             "fix":"先补来源再 accept"}
            """;
        var report = EvidenceGapViewParser.Report(Resp(json));
        check(report is not null, "evidencegap report parsed");
        if (report is null) return;
        check(report.Id == "egr_0123456789abcdef" && report.Status == "needs_evidence" && report.Ok == "false", "evidencegap report id status ok text");
        check(report.ReportDigest == "rd", "evidencegap report digest");
        check(report.Subject is not null && report.Subject.Kind == "submission" && report.Subject.Id == "sub_1", "evidencegap report subject parsed");
        check(report.Subject is not null && report.Subject.Path == "slot-task-submissions/sub_1.json", "evidencegap report subject path");
        check(report.Summary is not null && report.Summary.Total == "2" && report.Summary.Supported == "1", "evidencegap report summary total supported");
        check(report.Summary is not null && report.Summary.NeedsEvidence == "1" && report.Summary.InvalidEvidence == "0" && report.Summary.Gaps == "1", "evidencegap report summary needs invalid gaps");
        check(report.Assertions.Count == 2, "evidencegap report assertions count");
        var a0 = report.Assertions[0];
        check(a0.State == "supported" && a0.Id == "as_1" && a0.Kind == "assertion" && a0.Line == "1", "evidencegap assertion fields");
        check(a0.Span is not null && a0.Span.Start == "0" && a0.Span.End == "5", "evidencegap assertion span start end");
        check(a0.Citations == "[{\"kind\":\"claim\",\"id\":\"c1\"}]", "evidencegap assertion citations compact");
        check(a0.Text == "有引用的句子。", "evidencegap assertion text");
        var a1 = report.Assertions[1];
        check(a1.State == "needs_evidence" && a1.Kind == "number" && a1.Line == "2", "evidencegap assertion second fields");
        check(a1.Span is null && a1.Citations == "[]", "evidencegap assertion missing span null citations empty");
        check(report.Gaps.Count == 1, "evidencegap report gaps count");
        var g = report.Gaps[0];
        check(g.Id == "gap_1" && g.Reason == "no_source" && g.Line == "2", "evidencegap gap id reason line");
        check(g.Offset == "3" && g.EndOffset == "5" && g.Text == "42" && g.Fix == "补引用", "evidencegap gap offsets text fix");
        check(g.FixTarget is not null, "evidencegap gap fix_target parsed");
        if (g.FixTarget is not null)
        {
            check(g.FixTarget.Line == "2" && g.FixTarget.Span == "3..5" && g.FixTarget.TextPath == "$.output.text", "evidencegap fix_target line span text_path");
            check(g.FixTarget.RecordPath == "candidate-records/cd_0123456789abcdef.json" && g.FixTarget.TargetPath == "drafts/draft.md", "evidencegap fix_target record target path");
            check(g.FixTarget.ClaimLedgersDir == "claim-ledgers" && g.FixTarget.EvidenceDir == "claim-evidence", "evidencegap fix_target ledgers evidence dirs");
            check(g.FixTarget.LinkCmd == "nf evidence-gap link --gap gap_1" && g.FixTarget.RecheckCmd == "nf evidence-gap audit --candidate cd_0123456789abcdef", "evidencegap fix_target link recheck cmds");
        }

        var empty = EvidenceGapViewParser.Report(Resp("{}"));
        check(empty is not null, "evidencegap report defaults parsed");
        if (empty is not null)
        {
            check(empty.Id == "" && empty.Status == "" && empty.Ok == "" && empty.ReportDigest == "", "evidencegap report defaults empty");
            check(empty.Subject is null && empty.Summary is null, "evidencegap report missing subject summary null");
            check(empty.Assertions.Count == 0 && empty.Gaps.Count == 0, "evidencegap report missing arrays empty");
        }

        var nonObjects = EvidenceGapViewParser.Report(Resp("{\"subject\":\"oops\",\"summary\":[1],\"assertions\":{},\"gaps\":7}"));
        check(nonObjects is not null, "evidencegap report non-object fields parsed");
        if (nonObjects is not null)
        {
            check(nonObjects.Subject is null && nonObjects.Summary is null, "evidencegap report non-object subject summary null");
            check(nonObjects.Assertions.Count == 0 && nonObjects.Gaps.Count == 0, "evidencegap report non-array lists empty");
        }

        var mixed = EvidenceGapViewParser.Report(Resp("{\"assertions\":[{\"id\":\"as_x\",\"span\":\"bad\",\"citations\":\"x\"},\"junk\",null],\"gaps\":[{\"id\":\"gap_x\",\"fix_target\":\"bad\"},\"junk\"]}"));
        check(mixed is not null && mixed.Assertions.Count == 3, "evidencegap report assertions keep non-object entries");
        if (mixed is not null)
        {
            check(mixed.Assertions[0].Id == "as_x" && mixed.Assertions[0].Span is null, "evidencegap assertion non-object span null");
            check(mixed.Assertions[0].Citations == "\"x\"", "evidencegap assertion string citations json");
            check(mixed.Assertions[1].Id == "" && mixed.Assertions[2].Id == "", "evidencegap assertion non-object reads empty");
            check(mixed.Gaps.Count == 2, "evidencegap report gaps keep non-object entries");
            check(mixed.Gaps[0].Id == "gap_x" && mixed.Gaps[0].FixTarget is null, "evidencegap gap non-object fix_target null");
            check(mixed.Gaps[1].Id == "" && mixed.Gaps[1].FixTarget is null, "evidencegap gap non-object reads empty");
        }
        var nullCitations = EvidenceGapViewParser.Report(Resp("{\"assertions\":[{\"citations\":null},{\"citations\":9}]}"));
        check(nullCitations is not null && nullCitations.Assertions.Count == 2, "evidencegap assertion citations fixture");
        if (nullCitations is not null)
        {
            check(nullCitations.Assertions[0].Citations == "[]", "evidencegap assertion null citations empty literal");
            check(nullCitations.Assertions[1].Citations == "9", "evidencegap assertion number citations literal");
        }
    }

    private static void LinkShape(Action<bool, string> check)
    {
        const string json = """
            {"schema":"nf-evidence-gap-link/1","link_id":"link_0123456789abcdef","link_digest":"ld",
             "gap_id":"gap_1","assertion_id":"as_1","already":false,"changed":true,
             "claim_ref":{"claim_id":"cl_1","ledger_id":"ledger_1","evidence_sha256":"abcdef"},
             "status":"supported","gap_count":0,"report_id":"egr_0123456789abcdef","receipt_digest":"rec",
             "report":{"id":"egr_0123456789abcdef","status":"supported","ok":true,"report_digest":"rd2",
               "subject":{"kind":"candidate","id":"cd_0123456789abcdef"},"summary":{"total":1,"supported":1,"needs_evidence":0,"invalid_evidence":0,"gaps":0},
               "assertions":[{"state":"supported","id":"as_1","kind":"assertion","line":1,"text":"ok"}],"gaps":[]}}
            """;
        var link = EvidenceGapViewParser.Link(Resp(json));
        check(link is not null, "evidencegap link parsed");
        if (link is null) return;
        check(link.LinkId == "link_0123456789abcdef" && link.LinkDigest == "ld", "evidencegap link id digest");
        check(link.GapId == "gap_1" && link.AssertionId == "as_1", "evidencegap link gap assertion");
        check(link.Already == "false" && link.Changed == "true", "evidencegap link already changed text");
        check(link.ClaimRef is not null && link.ClaimRef.ClaimId == "cl_1" && link.ClaimRef.LedgerId == "ledger_1", "evidencegap link claim_ref ids");
        check(link.ClaimRef is not null && link.ClaimRef.EvidenceSha256 == "abcdef", "evidencegap link claim_ref evidence");
        check(link.Status == "supported" && link.GapCount == "0" && link.ReportId == "egr_0123456789abcdef" && link.ReceiptDigest == "rec", "evidencegap link status count report receipt");
        check(link.Report is not null && link.Report.Id == "egr_0123456789abcdef" && link.Report.Ok == "true", "evidencegap link nested report");
        check(link.Report is not null && link.Report.Assertions.Count == 1 && link.Report.Gaps.Count == 0, "evidencegap link nested report lists");

        var defaults = EvidenceGapViewParser.Link(Resp("{}"));
        check(defaults is not null && defaults.LinkId == "" && defaults.ClaimRef is null && defaults.Report is null, "evidencegap link defaults empty");
        var nonObjects = EvidenceGapViewParser.Link(Resp("{\"claim_ref\":\"bad\",\"report\":7,\"changed\":false}"));
        check(nonObjects is not null && nonObjects.ClaimRef is null && nonObjects.Report is null && nonObjects.Changed == "false", "evidencegap link non-object claim_ref report null");
    }

    private static void ListingShape(Action<bool, string> check)
    {
        const string json = """
            {"schema":"nf-evidence-gap-list/1","count":2,"list_digest":"listd",
             "reports":[
               {"report_id":"egr_a","status":"needs_evidence","gap_count":1,"subject":{"kind":"submission","id":"sub_1"},"path":"evidence-gap/reports/egr_a.json"},
               {"report_id":"egr_b","status":"supported","gap_count":0,"subject":{"kind":"candidate","id":"cd_1"},"path":"evidence-gap/reports/egr_b.json"}
             ],
             "links":[{"link_id":"link_a","link_count":1,"subject":{"kind":"candidate","id":"cd_1"},"path":"evidence-gap/links/link_a.json"}],
             "invalid":[{"path":"evidence-gap/reports/bad.json","code":"NF-EG-020","message":"bad digest","fix":"恢复原文件"},"junk"]}
            """;
        var list = EvidenceGapViewParser.Listing(Resp(json));
        check(list is not null, "evidencegap listing parsed");
        if (list is null) return;
        check(list.Count == "2" && list.ListDigest == "listd" && list.InvalidCount == 2, "evidencegap listing count digest invalid count raw");
        check(list.Reports.Count == 2, "evidencegap listing reports count");
        var r0 = list.Reports[0];
        check(r0.ReportId == "egr_a" && r0.Status == "needs_evidence" && r0.GapCount == "1", "evidencegap listing report fields");
        check(r0.Subject is not null && r0.Subject.Kind == "submission" && r0.Subject.Id == "sub_1", "evidencegap listing report subject");
        check(r0.Path == "evidence-gap/reports/egr_a.json", "evidencegap listing report path");
        var r1 = list.Reports[1];
        check(r1.ReportId == "egr_b" && r1.GapCount == "0" && r1.Subject is not null && r1.Subject.Id == "cd_1", "evidencegap listing report second");
        check(list.Links.Count == 1, "evidencegap listing links count");
        var l0 = list.Links[0];
        check(l0.LinkId == "link_a" && l0.LinkCount == "1" && l0.Subject is not null && l0.Subject.Kind == "candidate", "evidencegap listing link fields");
        check(l0.Subject is not null && l0.Subject.Id == "cd_1" && l0.Path == "evidence-gap/links/link_a.json", "evidencegap listing link subject path");
        check(list.Invalid.Count == 2, "evidencegap listing invalid keeps all entries");
        check(list.Invalid[0].Path == "evidence-gap/reports/bad.json" && list.Invalid[0].Code == "NF-EG-020", "evidencegap listing invalid fields");
        check(list.Invalid[0].Message == "bad digest" && list.Invalid[0].Fix == "恢复原文件", "evidencegap listing invalid message fix");
        check(list.Invalid[1].Path == "" && list.Invalid[1].Code == "", "evidencegap listing invalid non-object reads empty");

        var defaults = EvidenceGapViewParser.Listing(Resp("{}"));
        check(defaults is not null && defaults.Count == "" && defaults.InvalidCount == 0 && defaults.ListDigest == "", "evidencegap listing defaults empty");
        if (defaults is not null)
            check(defaults.Reports.Count == 0 && defaults.Links.Count == 0 && defaults.Invalid.Count == 0, "evidencegap listing missing arrays empty");
        var nonArray = EvidenceGapViewParser.Listing(Resp("{\"invalid\":{},\"reports\":\"bad\",\"links\":null}"));
        check(nonArray is not null && nonArray.InvalidCount == 0 && nonArray.Reports.Count == 0 && nonArray.Links.Count == 0, "evidencegap listing non-array invalid count zero");
        var missingSubjects = EvidenceGapViewParser.Listing(Resp("{\"reports\":[{\"report_id\":\"e\",\"subject\":\"bad\"}],\"links\":[{\"link_id\":\"l\",\"subject\":null}]}"));
        check(missingSubjects is not null && missingSubjects.Reports.Count == 1 && missingSubjects.Reports[0].Subject is null, "evidencegap listing non-object subject null");
        check(missingSubjects is not null && missingSubjects.Links.Count == 1 && missingSubjects.Links[0].Subject is null, "evidencegap listing null subject null");
    }

    private static void ViewModelRules(Action<bool, string> check)
    {
        var vm = new EvidenceGapPageViewModel();
        check(vm.CurrentReport is null && vm.Listing is null && vm.LinkResult is null, "evidencegap vm starts empty");
        check(vm.GapAt(0) is null, "evidencegap vm gap at without report null");
        var report = EvidenceGapViewParser.Report(Resp("{\"id\":\"egr_vm\",\"gaps\":[{\"id\":\"gap_a\"},{\"id\":\"gap_b\"}]}"));
        check(report is not null, "evidencegap vm report fixture");
        if (report is not null)
        {
            vm.AcceptReport(report);
            check(ReferenceEquals(vm.CurrentReport, report), "evidencegap vm accepts report");
            check(vm.GapAt(0) is not null && vm.GapAt(0)!.Id == "gap_a", "evidencegap vm gap at index");
            check(vm.GapAt(1) is not null && vm.GapAt(1)!.Id == "gap_b", "evidencegap vm gap at second");
            check(vm.GapAt(-1) is null && vm.GapAt(2) is null, "evidencegap vm gap at out of range null");
        }
        var listing = EvidenceGapViewParser.Listing(Resp("{\"count\":1}"));
        check(listing is not null, "evidencegap vm listing fixture");
        if (listing is not null)
        {
            vm.AcceptListing(listing);
            check(ReferenceEquals(vm.Listing, listing), "evidencegap vm accepts listing");
        }
        var link = EvidenceGapViewParser.Link(Resp("{\"link_id\":\"link_vm\"}"));
        check(link is not null, "evidencegap vm link fixture");
        if (link is not null)
        {
            vm.AcceptLink(link);
            check(ReferenceEquals(vm.LinkResult, link), "evidencegap vm accepts link");
            check(vm.CurrentReport == report, "evidencegap vm accept link keeps current report");
        }
        vm.AcceptReport(null);
        check(vm.CurrentReport is null, "evidencegap vm accepts null report");
        check(vm.GapAt(0) is null, "evidencegap vm null report clears gaps");
        vm.AcceptReport(report);
        vm.Clear();
        check(vm.CurrentReport is null && vm.Listing is null && vm.LinkResult is null, "evidencegap vm clear resets state");
        check(vm.GapAt(0) is null, "evidencegap vm clear gaps null");
    }

    private static void BoundaryShape(Action<bool, string> check)
    {
        check(EvidenceGapViewParser.Report(ErrorResp()) is null, "evidencegap parser report error envelope null");
        check(EvidenceGapViewParser.Link(ErrorResp()) is null, "evidencegap parser link error envelope null");
        check(EvidenceGapViewParser.Listing(ErrorResp()) is null, "evidencegap parser listing error envelope null");
        var nullResult = new CoreResponse(true, 0, null, null);
        check(EvidenceGapViewParser.Report(nullResult) is null, "evidencegap parser report null result null");
        check(EvidenceGapViewParser.Link(nullResult) is null, "evidencegap parser link null result null");
        check(EvidenceGapViewParser.Listing(nullResult) is null, "evidencegap parser listing null result null");
        check(EvidenceGapViewParser.Report(Resp("[]")) is null, "evidencegap report non-object result null");
        check(EvidenceGapViewParser.Link(Resp("\"x\"")) is null, "evidencegap link non-object result null");
        check(EvidenceGapViewParser.Listing(Resp("7")) is null, "evidencegap listing non-object result null");
        check(EvidenceGapViewParser.Report(Resp("null")) is null, "evidencegap report json null result null");
    }
}
