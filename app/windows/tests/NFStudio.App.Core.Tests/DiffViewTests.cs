using System.Text.Json.Nodes;
using NFStudio.App.Core.Domain.Diff;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>A-02：DiffPage typed view / parser / view model 单测（不依赖 core/UI）。
/// 逐项核对旧页面 S / as JsonObject / is JsonArray 的读取语义与 diff-save 原样回传。</summary>
internal static class DiffViewTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            ReportShape(check);
            ScalarTextSemantics(check);
            ChangeArrayShapes(check);
            ReportListAndInvalid(check);
            VerifyAndSave(check);
            AcceptAndAcceptanceList(check);
            SourceResult(check);
            SaveRoundTrip(check);
            ViewModelState(check);
        }
        catch (Exception ex)
        {
            check(false, "DiffViewTests crashed: " + ex.Message);
        }
    }

    private static CoreResponse Resp(string resultJson) =>
        CoreResponse.Parse("{\"ok\":true,\"exit\":0,\"result\":" + resultJson + "}");

    private const string FullReport = """
        {
          "schema": "nf-assembly-diff/1",
          "id": "ad_0123456789abcdef",
          "report_digest": "sha256:abc",
          "created_at": "2026-12-24T10:00:00Z",
          "summary": {"changed": 1, "added": 2, "removed": 0, "identical": 1, "total_changes": 3,
            "line_stats": {"added": 5, "removed": 3, "equal": 7}, "units_from": 4, "units_to": 6, "first_change": "chg_001"},
          "inputs": {"from": {"kind": "run", "ref": "runs/r1", "form": "blocks", "units": 4, "digest": "sha256:in1"},
                     "to": {"kind": "run", "ref": "runs/r2", "form": "blocks", "units": 6, "digest": "sha256:in2"}},
          "align": {"strategy": "section_block", "key": "id", "note": "按 id 对齐"},
          "changes": [
            {"id": "chg_001", "kind": "block", "path": "blocks/0", "state": "changed",
             "before": {"digest": "sha256:b1", "key": "k1", "ordinal": 1, "text": "旧文本",
                        "source_refs": [{"kind": "run_fragment", "ref": "runs/r1", "path": "blocks/0", "locator": "L1-L2"},
                                        {"kind": "output_file", "ref": "out/a.md", "path": "a.md", "locator": "p1"},
                                        42]},
             "after": {"digest": "sha256:a1", "key": "k1", "ordinal": 2, "text": "新文本",
                       "source_refs": [{"kind": "run_fragment", "ref": "runs/r2", "path": "blocks/0", "locator": "L3-L4"}]},
             "line_diff": {"algorithm": "myers", "exact": true, "context": 3, "stats": {"added": 2, "removed": 1},
                           "hunks": [{"a_start": 1, "a_count": 2, "b_start": 1, "b_count": 3,
                                      "lines": [{"op": "-", "text": "旧文本"}, {"op": "+", "text": "新文本"}, {"op": "+", "text": "新增"}, 7]},
                                     "bad"]}},
            {"id": "chg_002", "kind": "card", "path": "cards/1", "state": "added",
             "before": null, "after": {"digest": "sha256:a2", "key": "", "ordinal": "x", "text": "新增卡", "source_refs": "not-an-array"},
             "line_diff": {"algorithm": "myers", "exact": "false", "context": "0", "stats": "plain-stats"}},
            {"id": "chg_003", "kind": "qa", "path": "qa/2", "state": "removed",
             "before": {"digest": "sha256:b3", "key": "k3", "ordinal": 3, "text": "移除"}, "after": null},
            "not-a-change"
          ],
          "future_field": {"keep": true}
        }
        """;

    private static void ReportShape(Action<bool, string> check)
    {
        var rep = DiffViewParser.Report(Resp(FullReport));
        check(rep is not null, "report parsed");
        if (rep is null) return;
        check(rep.Id == "ad_0123456789abcdef" && rep.ReportDigest == "sha256:abc" && rep.CreatedAt == "2026-12-24T10:00:00Z", "report header fields");
        check(rep.Summary?.Changed == "1" && rep.Summary?.Added == "2" && rep.Summary?.Removed == "0" &&
              rep.Summary?.Identical == "1" && rep.Summary?.TotalChanges == "3", "summary count texts");
        check(rep.Summary?.LineStatsAdded == "5" && rep.Summary?.LineStatsRemoved == "3" && rep.Summary?.LineStatsEqual == "7", "summary line_stats texts");
        check(rep.Summary?.UnitsFrom == "4" && rep.Summary?.UnitsTo == "6" && rep.Summary?.FirstChange == "chg_001", "summary units/first_change texts");
        check(rep.Inputs?.From?.Kind == "run" && rep.Inputs?.From?.Ref == "runs/r1" && rep.Inputs?.From?.Form == "blocks" &&
              rep.Inputs?.From?.Units == "4" && rep.Inputs?.From?.Digest == "sha256:in1", "inputs.from fields");
        check(rep.Inputs?.To?.Kind == "run" && rep.Inputs?.To?.Ref == "runs/r2" && rep.Inputs?.To?.Units == "6" &&
              rep.Inputs?.To?.Digest == "sha256:in2", "inputs.to fields");
        check(rep.Align?.Strategy == "section_block" && rep.Align?.Key == "id" && rep.Align?.Note == "按 id 对齐", "align fields");
        check(rep.HasChangeEntries && rep.FirstChangeId == "chg_001", "changes entries + first change id");
        check(rep.Changes.Count == 3, "only object entries become typed changes");

        var c0 = rep.Changes[0];
        check(c0.Id == "chg_001" && c0.Kind == "block" && c0.Path == "blocks/0" && c0.State == "changed", "change 0 identity");
        check(c0.Before?.Digest == "sha256:b1" && c0.Before?.Key == "k1" && c0.Before?.Ordinal == "1" && c0.Before?.Text == "旧文本", "change 0 before fields");
        check(c0.Before?.SourceRefs.Count == 2, "source_refs skips non-object entries");
        check(c0.Before?.SourceRefsBrief == "run_fragment:runs/r1 @ blocks/0 L1-L2 | output_file:out/a.md @ a.md p1", "RefsBrief old format");
        check(c0.After?.Digest == "sha256:a1" && c0.After?.Ordinal == "2" && c0.After?.Text == "新文本", "change 0 after fields");
        check(c0.After?.SourceRefsBrief == "run_fragment:runs/r2 @ blocks/0 L3-L4", "after RefsBrief old format");
        var ld = c0.LineDiff;
        check(ld?.Algorithm == "myers" && ld.Exact == "true" && ld.Context == "3", "line_diff header as S text");
        check(ld?.Stats is not null && ld.Stats.Added == "2" && ld.Stats.Removed == "1", "line_diff stats typed");
        check(ld?.StatsText == "{\"added\":2,\"removed\":1}", "line_diff stats text compact json like S(object)");
        check(ld?.Hunks.Count == 1, "hunks skip non-object entries");
        var h = ld?.Hunks[0];
        check(h?.AStart == "1" && h.ACount == "2" && h.BStart == "1" && h.BCount == "3", "hunk ranges as text");
        check(h?.Lines.Count == 3 && h.Lines[0].Op == "-" && h.Lines[0].Text == "旧文本" &&
              h.Lines[1].Op == "+" && h.Lines[1].Text == "新文本" && h.Lines[2].Text == "新增", "hunk lines skip non-object entries");

        var c1 = rep.Changes[1];
        check(c1.Before is null && c1.After is not null, "null before stays null; after present");
        check(c1.After?.Ordinal == "x" && c1.After?.SourceRefs.Count == 0 && c1.After?.SourceRefsBrief == "", "non-array source_refs means empty brief");
        check(c1.LineDiff?.Exact == "false" && c1.LineDiff?.Context == "0", "exact/context string/bool/number as S text");
        check(c1.LineDiff?.Stats is null && c1.LineDiff?.StatsText == "plain-stats", "string stats: no typed stats, raw S text kept");
        check(c1.StatsAdded == "" && c1.StatsRemoved == "" && c1.LineDiff?.Hunks.Count == 0, "missing stats typed fields empty");
        var c2 = rep.Changes[2];
        check(c2.Before is not null && c2.After is null && c2.LineDiff is null, "missing line_diff stays null");
        check(c2.StatsAdded == "" && c2.StatsRemoved == "", "missing line_diff stats are empty text");
    }

    private static void ScalarTextSemantics(Action<bool, string> check)
    {
        const string edge = """
            {"id": 7, "report_digest": null,
             "created_at": {"z":1,"a":true,"m":[2,"x"]},
             "summary": {"changed": "string-value", "added": false, "line_stats": "not-object"},
             "changes": [{"id": "c", "kind": 9, "before": "not-object", "after": 5,
                          "line_diff": {"stats": null, "exact": false, "context": 2, "hunks": "not-array"}}]}
            """;
        var rep = DiffViewParser.Report(Resp(edge));
        check(rep is not null, "edge report parsed");
        if (rep is null) return;
        check(rep.Id == "7", "S(number) -> compact number text");
        check(rep.ReportDigest == "", "S(null) -> empty");
        check(rep.CreatedAt == "{\"z\":1,\"a\":true,\"m\":[2,\"x\"]}", "S(object) -> compact json");
        check(rep.Summary?.Changed == "string-value" && rep.Summary?.Added == "false", "S(string) keeps raw text; S(bool) lower-case");
        check(rep.Summary?.LineStatsAdded == "" && rep.Summary?.LineStatsRemoved == "" && rep.Summary?.LineStatsEqual == "", "non-object line_stats -> empty fields");
        var c = rep.Changes[0];
        check(c.Before is null && c.After is null, "non-object before/after treated as absent like old as JsonObject");
        check(c.Kind == "9", "change kind number as text");
        check(c.LineDiff is not null && c.LineDiff.Stats is null && c.LineDiff.StatsText == "", "null stats -> no typed stats, empty text");
        check(c.LineDiff?.Exact == "false" && c.LineDiff?.Context == "2", "bool false / number context as text");
        check(c.LineDiff?.Hunks.Count == 0, "non-array hunks -> empty");

        var bare = DiffViewParser.Report(Resp("{}"));
        check(bare is not null && bare.Id == "" && bare.Summary is null && bare.Inputs is null && bare.Align is null, "{} is an object; missing parts null/empty");
        check(bare is not null && !bare.HasChangeEntries && bare.FirstChangeId == "" && bare.Changes.Count == 0, "missing changes is identical branch");

        check(DiffViewParser.Report(Resp("[]")) is null, "array result -> null (old Result is not JsonObject)");
        check(DiffViewParser.Report(Resp("\"text\"")) is null, "string result -> null");
        check(DiffViewParser.Report(Resp("null")) is null, "null result -> null");
        check(DiffViewParser.Report(CoreResponse.Parse("{\"ok\":false,\"exit\":1,\"error\":{\"code\":\"NF-AD-005\",\"message\":\"m\",\"fix\":\"f\",\"exit\":1}}")) is null,
            "error envelope without result -> null");
    }

    private static void ChangeArrayShapes(Action<bool, string> check)
    {
        var empty = DiffViewParser.Report(Resp("{\"id\":\"a\",\"changes\":[]}"));
        check(empty is not null && !empty.HasChangeEntries && empty.FirstChangeId == "", "empty changes array is identical branch");
        var nonArray = DiffViewParser.Report(Resp("{\"changes\":{\"id\":\"c\"}}"));
        check(nonArray is not null && !nonArray.HasChangeEntries && nonArray.Changes.Count == 0, "object changes is identical branch");
        var junk = DiffViewParser.Report(Resp("{\"changes\":[42,{\"id\":\"c2\"}]}"));
        check(junk is not null && junk.HasChangeEntries && junk.Changes.Count == 1, "non-object entries count toward HasChangeEntries");
        check(junk is not null && junk.FirstChangeId == "" && junk.Changes[0].Id == "c2", "first change id only from changes[0] object");
        var two = DiffViewParser.Report(Resp("{\"changes\":[{\"id\":\"c1\"},{\"id\":\"c2\"}]}"));
        check(two is not null && two.FirstChangeId == "c1" && two.Changes.Count == 2, "first change id from first object");
        var noRefs = DiffViewParser.Report(Resp("{\"changes\":[{\"before\":{\"source_refs\":[1,2]}}]}"));
        check(noRefs is not null && noRefs.Changes[0].Before is not null && noRefs.Changes[0].Before?.SourceRefs.Count == 0 &&
              noRefs.Changes[0].Before?.SourceRefsBrief == "", "only non-object source_refs -> empty brief");
    }

    private static void ReportListAndInvalid(Action<bool, string> check)
    {
        const string doc = """
            {"count": 2, "invalid": [{"path":"assembly-diffs/a.json","code":"bad","message":"坏了"}, 5, "x"],
             "reports": [
               {"id": "ad_1", "valid": true, "issues_count": 0,
                "from": {"kind":"run","ref":"runs/r1"}, "to": {"kind":"output","ref":"out/b.md"},
                "summary": {"changed": 1, "added": 0, "removed": 0, "identical": 0},
                "report_digest": "sha256:d1", "created_at": "2026-12-24T10:00:00Z", "path": "assembly-diffs/ad_1.json"},
               {"id": "ad_2", "valid": "false", "issues_count": "2"},
               7
             ]}
            """;
        var list = DiffViewParser.ReportList(Resp(doc));
        check(list is not null, "report list parsed");
        if (list is null) return;
        check(list.Count == "2" && list.InvalidCount == 3, "count text + raw invalid array length");
        check(list.Reports.Count == 2, "only object report rows");
        var r0 = list.Reports[0];
        check(r0.Id == "ad_1" && r0.Valid == "true" && r0.IssuesCount == "0", "report row header");
        check(r0.From?.Kind == "run" && r0.From?.Ref == "runs/r1" && r0.To?.Kind == "output" && r0.To?.Ref == "out/b.md", "report row from/to");
        check(r0.Summary?.Changed == "1" && r0.Summary?.Added == "0" && r0.Summary?.Identical == "0", "report row summary");
        check(r0.ReportDigest == "sha256:d1" && r0.CreatedAt == "2026-12-24T10:00:00Z" && r0.Path == "assembly-diffs/ad_1.json", "report row digest/created/path");
        var r1 = list.Reports[1];
        check(r1.Valid == "false" && r1.IssuesCount == "2" && r1.From is null && r1.To is null && r1.Summary is null, "missing row parts null; string bool kept");
        check(list.Invalid.Count == 1 && list.Invalid[0].Path == "assembly-diffs/a.json" && list.Invalid[0].Code == "bad" &&
              list.Invalid[0].Message == "坏了", "invalid skips non-object entries");

        var bare = DiffViewParser.ReportList(Resp("{}"));
        check(bare is not null && bare.Count == "" && bare.InvalidCount == 0 && bare.Reports.Count == 0 && bare.Invalid.Count == 0,
            "bare list defaults");
        check(DiffViewParser.ReportList(Resp("[]")) is null, "array list result -> null");
    }

    private static void VerifyAndSave(Action<bool, string> check)
    {
        const string verify = """
            {"report_id":"ad_1","valid":true,"current":false,"stale":true,"report_digest":"sha256:d1",
             "recomputed_digest":"sha256:d2","verify_digest":"sha256:v1",
             "inputs_checked":[{"side":"from","resolved":true,"match":true,"recorded":"sha256:i1","current":"sha256:i1","error":""},
                               {"side":"to","resolved":false,"match":false,"recorded":"sha256:i2","current":"sha256:i3","error":"NF-AD-013 stale"}, 3],
             "issues":[{"path":"$.inputs.to","code":"stale","message":"to 输入已变","fix":"重新 build"}, 9]}
            """;
        var v = DiffViewParser.Verify(Resp(verify));
        check(v is not null, "verify parsed");
        if (v is null) return;
        check(v.ReportId == "ad_1" && v.Valid == "true" && v.Current == "false" && v.Stale == "true", "verify flags");
        check(v.ReportDigest == "sha256:d1" && v.RecomputedDigest == "sha256:d2" && v.VerifyDigest == "sha256:v1", "verify digests");
        check(v.InputsChecked.Count == 2, "inputs_checked skip non-object");
        var i0 = v.InputsChecked[0];
        check(i0.Side == "from" && i0.Resolved == "true" && i0.Match == "true" && i0.Recorded == "sha256:i1" &&
              i0.Current == "sha256:i1" && i0.Error == "", "inputs_checked fields");
        check(v.InputsChecked[1].Side == "to" && v.InputsChecked[1].Resolved == "false" && v.InputsChecked[1].Error == "NF-AD-013 stale", "inputs_checked second");
        check(v.Issues.Count == 1 && v.Issues[0].Path == "$.inputs.to" && v.Issues[0].Code == "stale" &&
              v.Issues[0].Message == "to 输入已变" && v.Issues[0].Fix == "重新 build", "verify issues include fix");
        check(DiffViewParser.Verify(Resp("[]")) is null, "verify array result -> null");

        const string save = """
            {"path":"assembly-diffs/ad_1.json","report_id":"ad_1","already":false,"report_digest":"sha256:d1"}
            """;
        var s = DiffViewParser.Save(Resp(save));
        check(s is not null && s.Path == "assembly-diffs/ad_1.json" && s.ReportId == "ad_1" &&
              s.Already == "false" && s.ReportDigest == "sha256:d1", "save fields");
        check(DiffViewParser.Save(Resp("{}")) is not null, "save {} parses with empty fields");
    }

    private static void AcceptAndAcceptanceList(Action<bool, string> check)
    {
        const string rec = """
            {"id":"ac_1","report_id":"ad_1","report_digest":"sha256:d1","side":"from",
             "chosen":{"kind":"run","ref":"runs/r1"},"accepted_by":"studio","at":"2026-12-24T10:05:00Z",
             "accept_digest":"sha256:a"}
            """;
        var a = DiffViewParser.Accept(Resp(rec));
        check(a is not null && a.Id == "ac_1" && a.ReportId == "ad_1" && a.ReportDigest == "sha256:d1" && a.Side == "from", "accept identity");
        check(a?.Chosen?.Kind == "run" && a?.Chosen?.Ref == "runs/r1", "accept chosen");
        check(a?.AcceptedBy == "studio" && a?.At == "2026-12-24T10:05:00Z" && a?.AcceptDigest == "sha256:a", "accept audit fields");
        var noChosen = DiffViewParser.Accept(Resp("{\"id\":\"ac_2\",\"chosen\":\"not-object\"}"));
        check(noChosen is not null && noChosen.Chosen is null && noChosen.Id == "ac_2", "non-object chosen is null");
        check(DiffViewParser.Accept(Resp("[]")) is null, "accept array result -> null");

        const string doc = """
            {"count":1,
             "current":{"valid":true,"pointer":{"acceptance_id":"ac_1","side":"from","report_id":"ad_1",
                        "chosen":{"kind":"run","ref":"runs/r1"},"at":"2026-12-24T10:05:00Z","accepted_by":"studio"}},
             "acceptances":[{"id":"ac_1","valid":true,"issues_count":0,"report_id":"ad_1","side":"from",
                             "accepted_by":"studio","at":"2026-12-24T10:05:00Z","path":"delivery-acceptances/ac_1.json"}, 1],
             "invalid":[{"path":"x","code":"c","message":"m"}, 2, {"path":"y"}]}
            """;
        var list = DiffViewParser.AcceptanceList(Resp(doc));
        check(list is not null, "acceptance list parsed");
        if (list is null) return;
        check(list.Count == "1" && list.InvalidCount == 3 && list.Acceptances.Count == 1 && list.Invalid.Count == 2, "acceptance counts + raw invalid length");
        var cur = list.Current;
        check(cur?.Valid == "true" && cur.Pointer is not null, "current + pointer typed");
        var p = cur?.Pointer;
        check(p?.AcceptanceId == "ac_1" && p.Side == "from" && p.ReportId == "ad_1", "pointer identity");
        check(p?.Chosen?.Kind == "run" && p?.Chosen?.Ref == "runs/r1" && p?.At == "2026-12-24T10:05:00Z" && p?.AcceptedBy == "studio", "pointer chosen/audit");
        var row = list.Acceptances[0];
        check(row.Id == "ac_1" && row.Valid == "true" && row.IssuesCount == "0" && row.ReportId == "ad_1" && row.Side == "from" &&
              row.AcceptedBy == "studio" && row.At == "2026-12-24T10:05:00Z" && row.Path == "delivery-acceptances/ac_1.json", "acceptance row fields");
        check(list.Invalid[1].Path == "y" && list.Invalid[1].Code == "" && list.Invalid[1].Message == "", "invalid object without fields yields empty texts");

        var pointerBad = DiffViewParser.AcceptanceList(Resp("{\"current\":{\"valid\":true,\"pointer\":\"x\"}}"));
        check(pointerBad is not null && pointerBad.Current is not null && pointerBad.Current.Pointer is null, "non-object pointer stays null");
        var currentBad = DiffViewParser.AcceptanceList(Resp("{\"current\":\"x\"}"));
        check(currentBad is not null && currentBad.Current is null, "non-object current is null");
        var bare = DiffViewParser.AcceptanceList(Resp("{}"));
        check(bare is not null && bare.Count == "" && bare.InvalidCount == 0 && bare.Current is null &&
              bare.Acceptances.Count == 0 && bare.Invalid.Count == 0, "bare acceptance list defaults");
    }

    private static void SourceResult(Action<bool, string> check)
    {
        const string src = """
            {"change_id":"chg_001","kind":"block","path":"blocks/0","state":"changed","source_digest":"sha256:s1",
             "summary":{"total":3,"fresh":1,"stale":1,"missing":1},
             "sources":[
               {"state":"fresh","side":"before","kind":"run_fragment","ref":"runs/r1","path":"blocks/0",
                "locator":"L1-L2","digest":"sha256:b1","actual":"sha256:b1","excerpt":"旧文本"},
               {"state":"stale","side":"after","kind":"output_file","ref":"out/b.md","path":"b.md","locator":"p2",
                "digest":"sha256:a2","actual":"sha256:a3"},
               9],
             "issues":[{"path":"$.sources[1]","code":"NEED_READ","message":"过期"}, 7]}
            """;
        var o = DiffViewParser.Source(Resp(src));
        check(o is not null, "source parsed");
        if (o is null) return;
        check(o.ChangeId == "chg_001" && o.Kind == "block" && o.Path == "blocks/0" && o.State == "changed" && o.SourceDigest == "sha256:s1", "source header fields");
        check(o.Summary?.Total == "3" && o.Summary?.Fresh == "1" && o.Summary?.Stale == "1" && o.Summary?.Missing == "1", "source summary");
        check(o.Sources.Count == 2, "sources skip non-object entries");
        var s0 = o.Sources[0];
        check(s0.State == "fresh" && s0.Side == "before" && s0.Kind == "run_fragment" && s0.Ref == "runs/r1" &&
              s0.Path == "blocks/0" && s0.Locator == "L1-L2" && s0.Digest == "sha256:b1" && s0.Actual == "sha256:b1" &&
              s0.Excerpt == "旧文本", "source item full fields");
        check(o.Sources[1].State == "stale" && o.Sources[1].Excerpt == "", "missing excerpt is empty");
        check(o.Issues.Count == 1 && o.Issues[0].Path == "$.sources[1]" && o.Issues[0].Code == "NEED_READ" &&
              o.Issues[0].Message == "过期" && o.Issues[0].Fix == "", "source issues; fix absent");
        var bare = DiffViewParser.Source(Resp("{}"));
        check(bare is not null && bare.Summary is null && bare.Sources.Count == 0 && bare.Issues.Count == 0, "source missing summary/arrays");
        check(DiffViewParser.Source(Resp("[]")) is null, "source array result -> null");
    }

    private static void SaveRoundTrip(Action<bool, string> check)
    {
        var rep = DiffViewParser.Report(Resp(FullReport));
        check(rep is not null, "roundtrip report parsed");
        if (rep is null) return;
        var obj = DiffJson.ReportObject(rep);
        var original = JsonNode.Parse(FullReport);
        check(JsonNode.DeepEquals(obj, original), "save report object roundtrips original report exactly");
        check(obj["future_field"]?["keep"]?.GetValue<bool>() == true, "unmodeled fields preserved for diff-save");
        check(JsonNode.DeepEquals(obj["changes"]?[0], original?["changes"]?[0]), "change sub-object (incl. line_diff/hunks) untouched by parser");
        check(JsonNode.DeepEquals(obj["summary"], original?["summary"]), "summary untouched by typed string projection");
    }

    private static void ViewModelState(Action<bool, string> check)
    {
        var vm = new DiffPageViewModel();
        check(vm.CurrentReport is null && vm.Changes.Count == 0, "fresh VM empty");
        check(vm.CurrentReportId("  ad_box  ") == "ad_box", "typed report id trimmed wins over state");
        check(vm.CurrentReportId(null) == "" && vm.CurrentReportId("   ") == "", "no box + no report -> empty");
        check(vm.ResolveChangeId(" chg_box ") == "chg_box", "typed change id trimmed wins");
        check(vm.ResolveChangeId("") == "", "no typed change + no report -> empty");
        var rep = DiffViewParser.Report(Resp(FullReport));
        if (rep is null) { check(false, "viewmodel fixture parsed"); return; }
        vm.ApplyReport(rep);
        check(ReferenceEquals(vm.CurrentReport, rep), "ApplyReport stores typed report");
        check(vm.Changes.Count == 3 && ReferenceEquals(vm.Changes[0], rep.Changes[0]), "Changes mirrors report object entries");
        check(vm.CurrentReportId("") == "ad_0123456789abcdef" && vm.CurrentReportId("  ") == "ad_0123456789abcdef", "empty box falls back to current report id");
        check(vm.CurrentReportId("  ad_override ") == "ad_override", "filled box still wins when report loaded");
        check(vm.ResolveChangeId("") == "chg_001" && vm.ResolveChangeId("   ") == "chg_001", "empty change box falls back to first change id");
        check(vm.ResolveChangeId("chg_typed") == "chg_typed", "typed change still wins when report loaded");
        vm.Reset();
        check(vm.CurrentReport is null && vm.Changes.Count == 0, "Reset clears report and changes");
        check(vm.CurrentReportId("  ") == "" && vm.ResolveChangeId(" ") == "", "Reset clears fallback ids");
        var junk = DiffViewParser.Report(Resp("{\"id\":\"ad_junk\",\"changes\":[1,{\"id\":\"c2\"}]}"));
        if (junk is not null) vm.ApplyReport(junk);
        check(vm.ResolveChangeId("") == "", "first change non-object -> no default change id");
        check(vm.CurrentReportId("") == "ad_junk", "report id still fallback for junk changes");
        var other = DiffViewParser.Report(Resp("{\"id\":\"ad_other\",\"changes\":[]}"));
        if (other is not null) vm.ApplyReport(other);
        check(vm.Changes.Count == 0 && !(vm.CurrentReport?.HasChangeEntries ?? true), "ApplyReport replaces changes with new report");
    }
}
