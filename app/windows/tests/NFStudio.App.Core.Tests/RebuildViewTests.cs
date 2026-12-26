using System.Text.Json.Nodes;
using NFStudio.App.Core.Domain.Rebuild;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>A-02：RebuildPage typed view / parser / payload / 文案 / ViewModel 边界单测（不依赖 core/UI）。</summary>
internal static class RebuildViewTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            CoreUxTextTestCatalog.InstallZh();
            ReportViews(check);
            ReportText(check);
            ListingViews(check);
            VerificationViews(check);
            SavedViews(check);
            TruthSemantics(check);
            TolerantShapes(check);
            ViewModelState(check);
        }
        catch (Exception ex)
        {
            check(false, "RebuildViewTests crashed: " + ex.Message);
        }
    }

    private static CoreResponse Resp(string resultJson) =>
        CoreResponse.Parse("{\"ok\":true,\"exit\":0,\"result\":" + resultJson + "}");

    private static void Eq(Action<bool, string> check, string actual, string expected, string label) =>
        check(actual == expected, label + (actual == expected ? "" : " | actual=" + actual.Replace("\n", "\\n")));

    private const string ReportJson = """
        {
          "schema":"nf-rebuild-report/1",
          "id":"rb_test",
          "verdict":"different",
          "report_digest":"rdig",
          "order_id":"po_x",
          "baseline_manifest_digest":"bdig",
          "rebuild_manifest_digest":"ndig",
          "created_at":"2026-12-25T00:00:00+08:00",
          "summary":{"total":3,"equal":1,"different":1,"missing":1,"extra":0,
                     "by_kind":{"slot":1,"file":1,"output":1}},
          "isolation":{"temp":true,"temp_root_cleaned":true,"original_unchanged":true},
          "run_ref":{"run_id":"run1","revision":2,"run_dir":"runs/po_x/r1-01"},
          "entries":[
            {"state":"equal","kind":"slot","key":"slot:SLT-01","slot":"SLT-01","path":"brief.txt","relative_path":null,
             "old":{"digest":"aaa","bytes":10},"new":{"digest":"aaa","bytes":10}},
            {"state":"different","kind":"output","key":"output:result.md","slot":"SLT-02","path":"result.md",
             "relative_path":"runs/po_x/r1-01/result.md",
             "old":{"digest":"bbb","bytes":3},"new":{"digest":"ccc","bytes":4},
             "first_diff":{"offset":2,"line":1,"encoding":"text","truncated":false,"old":"abc","new":"abX"}},
            {"state":"missing","kind":"file","key":"file:gone","slot":null,"path":"gone.txt",
             "old":{"digest":"ddd","bytes":0}},
            "skip",
            {"state":"weird state","kind":"output","key":"output:x","old":"not object",
             "new":{"digest":"eee","bytes":7,"extra":"kept"},"first_diff":null}
          ],
          "blockers":[
            {"code":"NF-RB-030","path":"result.md","slot":"SLT-02","message":"different","fix":"重新生成"},
            "skip"
          ],
          "runtime_variables":{"keep":[1,2,3]}
        }
        """;

    private static void ReportViews(Action<bool, string> check)
    {
        var r = RebuildViewParser.Report(Resp(ReportJson));
        check(r is not null, "report parsed");
        if (r is null) return;
        check(r.Id == "rb_test" && r.Verdict == "different" && r.ReportDigest == "rdig", "report header fields");
        check(r.OrderId == "po_x" && r.BaselineManifestDigest == "bdig" && r.RebuildManifestDigest == "ndig", "report manifest fields");
        check(r.Summary.Total == "3" && r.Summary.Equal == "1" && r.Summary.Different == "1" && r.Summary.Missing == "1" && r.Summary.Extra == "0", "report summary counts");
        check(r.Summary.Slot == "1" && r.Summary.File == "1" && r.Summary.Output == "1", "report summary by_kind");
        check(r.Isolation.Temp == "true" && r.Isolation.TempRootCleaned == "true" && r.Isolation.OriginalUnchanged == "true", "report isolation");
        check(r.RunRef.RunId == "run1" && r.RunRef.Revision == "2" && r.RunRef.RunDir == "runs/po_x/r1-01", "report run_ref");
        check(r.Entries.Count == 4 && r.Blockers.Count == 1, "report object entries and blockers only");

        var e0 = r.Entries[0];
        check(e0.State == "equal" && e0.Kind == "slot" && e0.Key == "slot:SLT-01" && e0.Slot == "SLT-01" && e0.Path == "brief.txt", "entry basic fields");
        check(e0.RelativePath == "" && e0.FirstDiff is null, "entry null relative_path and missing first_diff");
        check(e0.Old.IsObject && e0.Old.Digest == "aaa" && e0.Old.Bytes == "10", "entry old pair");
        check(e0.New.IsObject && e0.New.Digest == "aaa" && e0.New.Bytes == "10", "entry new pair");

        var e1 = r.Entries[1];
        check(e1.RelativePath == "runs/po_x/r1-01/result.md" && e1.FirstDiff is not null, "entry relative_path and first_diff");
        var fd = e1.FirstDiff;
        check(fd is not null && fd.Offset == "2" && fd.Line == "1" && fd.Encoding == "text" && fd.Truncated == "false", "first_diff scalar fields");
        check(fd is not null && fd.Old == "abc" && fd.New == "abX", "first_diff fragments");

        var e2 = r.Entries[2];
        check(e2.Old.IsObject && e2.Old.Digest == "ddd" && e2.Old.Bytes == "0", "entry old object");
        check(!e2.New.IsObject && e2.FirstDiff is null && e2.Slot == "" && e2.RelativePath == "", "entry missing new is non-object pair");

        var e3 = r.Entries[3];
        check(e3.State == "weird state" && !e3.Old.IsObject && e3.New.IsObject && e3.New.Digest == "eee" && e3.New.Bytes == "7", "entry non-object old and non-null first_diff");
        check(e3.FirstDiff is null, "non-object first_diff ignored");

        var b = r.Blockers[0];
        check(b.Code == "NF-RB-030" && b.Path == "result.md" && b.Slot == "SLT-02" && b.Message == "different" && b.Fix == "重新生成", "blocker fields");

        var original = JsonNode.Parse(ReportJson);
        check(original is not null && JsonNode.DeepEquals(original, r.Payload.Value), "payload roundtrips the exact core report object");
        check(r.Payload.Value["runtime_variables"] is not null, "payload keeps fields the page does not display");

        var emptyPayload = RebuildReportPayload.FromRaw("{}");
        check(emptyPayload.Value.Count == 0, "empty payload object");
    }

    private static void ReportText(Action<bool, string> check)
    {
        var r = RebuildViewParser.Report(Resp(ReportJson));
        check(r is not null, "report parsed for text");
        if (r is null) return;

        Eq(check, RebuildPageText.StateTag("equal"), "[EQUAL]", "state tag equal");
        Eq(check, RebuildPageText.StateTag("different"), "[DIFFERENT]", "state tag different");
        Eq(check, RebuildPageText.StateTag("missing"), "[MISSING]", "state tag missing");
        Eq(check, RebuildPageText.StateTag("extra"), "[EXTRA]", "state tag extra");
        Eq(check, RebuildPageText.StateTag("Weird"), "[WEIRD]", "state tag unknown uppercased");
        Eq(check, RebuildPageText.StateTag(""), "[]", "state tag empty");

        Eq(check, RebuildPageText.Pair(r.Entries[0].Old), "aaa (10B)", "pair object text");
        Eq(check, RebuildPageText.Pair(r.Entries[2].New), "∅", "pair non-object text");

        Eq(check,
            RebuildPageText.ReportVerdict(r),
            "verdict=different（不同：按条目 path / first_diff 定位） · summary: total=3 equal=1 different=1 missing=1 extra=0 · by_kind: slot=1 file=1 output=1",
            "report verdict text different");
        Eq(check,
            RebuildPageText.ReportVerdict(r with { Verdict = "identical" }),
            "verdict=identical（通过：同输入同字节，全部条目相等） · summary: total=3 equal=1 different=1 missing=1 extra=0 · by_kind: slot=1 file=1 output=1",
            "report verdict text identical");
        Eq(check,
            RebuildPageText.ReportVerdict(r with { Verdict = "blocked" }),
            "verdict=blocked（阻断：见 blockers，错误码与 fix，不假通过） · summary: total=3 equal=1 different=1 missing=1 extra=0 · by_kind: slot=1 file=1 output=1",
            "report verdict text blocked");

        Eq(check,
            RebuildPageText.ReportDigest(r),
            "报告 rb_test · report_digest=rdig · order=po_x run=run1@r2 run_dir=runs/po_x/r1-01 · baseline_manifest_digest=bdig rebuild_manifest_digest=ndig · isolation: temp=true temp_root_cleaned=true original_unchanged=true",
            "report digest text");

        Eq(check,
            RebuildPageText.EntryLine(r.Entries[0]),
            "[EQUAL] kind=slot key=slot:SLT-01 slot=SLT-01 path=brief.txt old=aaa (10B) → new=aaa (10B)",
            "entry line equal");
        Eq(check,
            RebuildPageText.EntryLine(r.Entries[2]),
            "[MISSING] kind=file key=file:gone slot= path=gone.txt old=ddd (0B) → new=∅",
            "entry line missing new");

        Eq(check,
            RebuildPageText.Blockers(r.Blockers),
            "[NF-RB-030] path=result.md slot=SLT-02 · different · fix: 重新生成",
            "blockers text");
        Eq(check, RebuildPageText.Blockers(Array.Empty<RebuildBlockerView>()), "", "empty blockers text");

        Eq(check,
            RebuildPageText.EntryDetail(r.Entries[1]),
            "[DIFFERENT] kind=output key=output:result.md slot=SLT-02 path=result.md relative_path=runs/po_x/r1-01/result.md\nold=bbb (3B) → new=ccc (4B)\nfirst_diff: offset=2 line=1 encoding=text truncated=false\n  old: abc\n  new: abX",
            "entry detail first_diff");
        Eq(check,
            RebuildPageText.EntryDetail(r.Entries[0]),
            "[EQUAL] kind=slot key=slot:SLT-01 slot=SLT-01 path=brief.txt relative_path=\nold=aaa (10B) → new=aaa (10B)\n（state=equal：old/new digest+bytes 相同，无差异）",
            "entry detail equal suffix");
        Eq(check,
            RebuildPageText.EntryDetail(r.Entries[2]),
            "[MISSING] kind=file key=file:gone slot= path=gone.txt relative_path=\nold=ddd (0B) → new=∅",
            "entry detail missing has no suffix");
        Eq(check,
            RebuildPageText.EntryDetail(r.Entries[3]),
            "[WEIRD STATE] kind=output key=output:x slot= path= relative_path=\nold=∅ → new=eee (7B)",
            "entry detail weird state has no suffix");

        Eq(check, RebuildPageText.VerifyStatus("identical"), "已重建：通过 identical（同输入同字节）", "verify status identical");
        Eq(check, RebuildPageText.VerifyStatus("different"), "已重建：不同 different（见 entries 与 first_diff）", "verify status different");
        Eq(check, RebuildPageText.VerifyStatus("blocked"), "已重建：阻断 blocked（见 blockers）", "verify status blocked");
        Eq(check, RebuildPageText.VerifyStatus("other"), "已重建：阻断 blocked（见 blockers）", "verify status fallback");
    }

    private const string ListingJson = """
        {
          "schema":"nf-rebuild-report-list/1","root":"/root","count":3,
          "reports":[
            {"id":"rb_a","verdict":"identical","valid":true,"issues_count":0,"order_id":"po_x","run_id":"run1",
             "report_digest":"rdig","path":"rebuild-reports/rb_a.json","extra":1},
            "skip",
            {"id":"rb_b","verdict":"different","valid":"false","issues_count":2,"order_id":"po_y","run_id":"run2",
             "report_digest":"rdig2","path":"rebuild-reports/rb_b.json"}
          ],
          "invalid":[
            {"id":"rb_c","code":"NF-RB-018","message":"坏文件"},
            "skip"
          ]
        }
        """;

    private static void ListingViews(Action<bool, string> check)
    {
        var l = RebuildViewParser.Listing(Resp(ListingJson));
        check(l is not null, "listing parsed");
        if (l is null) return;
        check(l.Count == "3" && l.Root == "/root", "listing header");
        check(l.Reports.Count == 2 && l.Invalid.Count == 1, "listing object rows only");
        var a = l.Reports[0];
        check(a.Id == "rb_a" && a.Verdict == "identical" && a.Valid == "true" && a.IssuesCount == "0", "listing report fields");
        check(a.OrderId == "po_x" && a.RunId == "run1" && a.ReportDigest == "rdig" && a.Path == "rebuild-reports/rb_a.json", "listing report extra fields");
        var b = l.Reports[1];
        check(b.Id == "rb_b" && b.Valid == "false" && b.IssuesCount == "2", "listing string valid/bool issues");
        var x = l.Invalid[0];
        check(x.Id == "rb_c" && x.Code == "NF-RB-018" && x.Message == "坏文件", "listing invalid fields");

        Eq(check,
            RebuildPageText.Listing(l),
            "已保存重建报告 3 份（root=/root；旧报告不覆盖）\n" +
            "rb_a · verdict=identical · valid=true issues=0 · order=po_x run=run1 · report_digest=rdig · rebuild-reports/rb_a.json\n" +
            "rb_b · verdict=different · valid=false issues=2 · order=po_y run=run2 · report_digest=rdig2 · rebuild-reports/rb_b.json\n" +
            "[INVALID] id=rb_c code=NF-RB-018 message=坏文件",
            "listing text");
    }

    private const string VerifyJson = """
        {
          "schema":"nf-rebuild-verify/1","ok":true,"valid":true,"report_id":"rb_a","report_verdict":"identical",
          "digest_match":true,"id_match":true,"schema_ok":true,"summary_ok":true,"verdict_ok":true,
          "entries_checked":14,"evidence_checked":false,
          "report_digest":"rdig","computed_digest":"rdig","verify_digest":"vdig",
          "issues":[
            {"code":"NF-RB-025","path":"result.md","message":"stale","fix":"重新 verify"},
            "skip",
            {"code":"NF-RB-019"}
          ]
        }
        """;

    private static void VerificationViews(Action<bool, string> check)
    {
        var v = RebuildViewParser.Verification(Resp(VerifyJson));
        check(v is not null, "verification parsed");
        if (v is null) return;
        check(v.Ok == "true" && v.IsOk && v.Valid == "true" && v.ReportId == "rb_a" && v.ReportVerdict == "identical", "verification header");
        check(v.DigestMatch == "true" && v.IdMatch == "true" && v.SchemaOk == "true" && v.SummaryOk == "true" && v.VerdictOk == "true", "verification booleans");
        check(v.EntriesChecked == "14" && v.EvidenceChecked == "false", "verification checked counts");
        check(v.ReportDigest == "rdig" && v.ComputedDigest == "rdig" && v.VerifyDigest == "vdig", "verification digests");
        check(v.Issues.Count == 2 && v.Issues[0].Code == "NF-RB-025" && v.Issues[0].Path == "result.md" && v.Issues[0].Message == "stale" && v.Issues[0].Fix == "重新 verify", "verification issue fields");
        check(v.Issues[1].Code == "NF-RB-019" && v.Issues[1].Path == "" && v.Issues[1].Message == "" && v.Issues[1].Fix == "", "verification issue missing fields empty");

        Eq(check,
            RebuildPageText.Verification(v),
            "ok=true valid=true report_id=rb_a report_verdict=identical\n" +
            "digest_match=true id_match=true schema_ok=true summary_ok=true verdict_ok=true entries_checked=14 evidence_checked=false\n" +
            "report_digest=rdig computed_digest=rdig verify_digest=vdig\n" +
            "问题 [NF-RB-025] result.md · stale · fix: 重新 verify\n" +
            "问题 [NF-RB-019]  ·  · fix: ",
            "verification text");
    }

    private static void SavedViews(Action<bool, string> check)
    {
        var s = RebuildViewParser.Saved(Resp("{\"path\":\"rebuild-reports/rb_test.json\",\"already\":false,\"report_digest\":\"rdig\",\"saved\":true}"));
        check(s is not null, "saved parsed");
        if (s is null) return;
        check(s.Path == "rebuild-reports/rb_test.json" && s.Already == "false" && s.ReportDigest == "rdig", "saved fields");
        Eq(check,
            RebuildPageText.SavedStatus(s),
            "已保存：rebuild-reports/rb_test.json（already=false，report_digest=rdig）",
            "saved status text");
    }

    private static void TruthSemantics(Action<bool, string> check)
    {
        var okTrue = RebuildViewParser.Verification(Resp("{\"ok\":true}"));
        check(okTrue is not null && okTrue.IsOk && okTrue.Ok == "true", "truth JSON true");
        var okString = RebuildViewParser.Verification(Resp("{\"ok\":\"TrUe\"}"));
        check(okString is not null && okString.IsOk && okString.Ok == "TrUe", "truth string true case-insensitive");
        var okFalse = RebuildViewParser.Verification(Resp("{\"ok\":false}"));
        check(okFalse is not null && !okFalse.IsOk && okFalse.Ok == "false", "truth JSON false");
        var okStringFalse = RebuildViewParser.Verification(Resp("{\"ok\":\"false\"}"));
        check(okStringFalse is not null && !okStringFalse.IsOk && okStringFalse.Ok == "false", "truth string false");
        var okNumber = RebuildViewParser.Verification(Resp("{\"ok\":1}"));
        check(okNumber is not null && !okNumber.IsOk && okNumber.Ok == "1", "truth number is not true");
        var okMissing = RebuildViewParser.Verification(Resp("{}"));
        check(okMissing is not null && !okMissing.IsOk && okMissing.Ok == "", "truth missing is false and empty text");
        var okNull = RebuildViewParser.Verification(Resp("{\"ok\":null}"));
        check(okNull is not null && !okNull.IsOk && okNull.Ok == "", "truth JSON null is false and empty text");

        var numberText = RebuildViewParser.Verification(Resp("{\"entries_checked\":14,\"report_id\":\"中文\\\"引号\",\"valid\":{\"a\":1}}"));
        check(numberText is not null && numberText.EntriesChecked == "14" && numberText.ReportId == "中文\"引号" && numberText.Valid == "{\"a\":1}", "S text semantics number/string/object");
    }

    private static void TolerantShapes(Action<bool, string> check)
    {
        check(RebuildViewParser.Report(CoreResponse.Parse("{\"ok\":false,\"exit\":1}")) is null, "missing result -> null report");
        check(RebuildViewParser.Report(Resp("[]")) is null, "array result -> null report");
        check(RebuildViewParser.Report(Resp("\"text\"")) is null, "string result -> null report");
        check(RebuildViewParser.Listing(Resp("null")) is null, "null result -> null listing");
        check(RebuildViewParser.Verification(Resp("5")) is null, "number result -> null verification");
        check(RebuildViewParser.Saved(Resp("true")) is null, "bool result -> null saved");

        var odd = RebuildViewParser.Report(Resp("{\"id\":\"rb_odd\",\"summary\":\"not object\",\"isolation\":5,\"run_ref\":[],\"entries\":{},\"blockers\":\"x\"}"));
        check(odd is not null, "odd report parsed");
        if (odd is not null)
        {
            check(odd.Id == "rb_odd" && odd.Verdict == "", "odd report header");
            check(odd.Summary.Total == "" && odd.Summary.Slot == "", "non-object summary defaults empty");
            check(odd.Isolation.Temp == "" && odd.RunRef.RunId == "", "non-object isolation/run_ref defaults empty");
            check(odd.Entries.Count == 0 && odd.Blockers.Count == 0, "non-array entries/blockers empty");
            check(odd.Payload.Value["id"]?.GetValue<string>() == "rb_odd", "odd report payload still roundtrips");
        }

        var oddSummary = RebuildViewParser.Report(Resp("{\"summary\":{\"total\":7,\"by_kind\":\"nope\"},\"entries\":[\"x\",\"y\"],\"blockers\":[null,1]}"));
        check(oddSummary is not null && oddSummary.Summary.Total == "7" && oddSummary.Summary.Slot == "", "by_kind non-object defaults empty");
        check(oddSummary is not null && oddSummary.Entries.Count == 0 && oddSummary.Blockers.Count == 0, "non-object array items skipped");

        var oddListing = RebuildViewParser.Listing(Resp("{\"count\":\"x\",\"reports\":\"nope\",\"invalid\":{}}"));
        check(oddListing is not null && oddListing.Count == "x" && oddListing.Reports.Count == 0 && oddListing.Invalid.Count == 0, "non-array listing rows empty");
    }

    private static void ViewModelState(Action<bool, string> check)
    {
        var vm = new RebuildPageViewModel();
        check(vm.Report is null && vm.EntryRows.Count == 0, "vm initially empty");
        var r = RebuildViewParser.Report(Resp(ReportJson));
        check(r is not null, "report parsed for vm");
        if (r is null) return;
        vm.AcceptReport(r);
        check(ReferenceEquals(vm.Report, r) && vm.EntryRows.Count == r.Entries.Count, "vm accepts report and entry rows");
        check(vm.EntryRows.Count == 4 && vm.EntryRows[1].Key == "output:result.md" && !ReferenceEquals(vm.EntryRows, r.Entries), "vm keeps entries aligned");
        vm.Clear();
        check(vm.Report is null && vm.EntryRows.Count == 0, "vm clear resets report and rows");
        var threw = false;
        try { vm.AcceptReport(null!); } catch (ArgumentNullException) { threw = true; }
        check(threw, "vm rejects null report");
    }
}
