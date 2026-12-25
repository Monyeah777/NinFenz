using System.Text.Json;
using System.Text.Json.Nodes;
using NFStudio.App.Core.Domain.Regression;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>A-02：RegressionPage typed view / parser / 文本语义 / 原样回传单测（不依赖 core/UI）。</summary>
internal static class RegressionViewTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            TextSemantics(check);
            ReportShape(check);
            ReportListShape(check);
            SuiteListShape(check);
            SuiteShapeAndFile(check);
            DeliverableAndVerify(check);
            SaveShapes(check);
            FallbackShapes(check);
            ViewModelState(check);
        }
        catch (Exception ex)
        {
            check(false, "RegressionViewTests crashed: " + ex.Message);
        }
    }

    private static CoreResponse Resp(string resultJson) =>
        CoreResponse.Parse("{\"ok\":true,\"exit\":0,\"result\":" + resultJson + "}");

    private static CoreResponse Failed() => new(false, 1, null, null);

    private static JsonElement? E(string json) => JsonDocument.Parse(json).RootElement.Clone();

    private static readonly string ReportJson = """
    {
      "schema": "nf-regression-report/1",
      "id": "rr_0123456789abcdef",
      "suite_id": "rs_demo",
      "suite_version": "1.2.0",
      "suite_digest": "suite-digest-64",
      "created_at": "2026-12-25T10:00:00+08:00",
      "selection": {
        "mode": "changed",
        "changed": ["asset:cost_summary", "app/x.rs"],
        "policy": "uncovered_cases_rerun",
        "affected": ["case_a"],
        "unaffected": ["case_b"],
        "unknown": ["case_c"]
      },
      "cases": [
        {"case_id": "case_a", "kind": "contract", "status": "pass", "selection": {"case_id": "case_a", "selected": true},
         "expected": {"exit": 0}, "actual": {"exit": 0, "digest": "sha256:ok", "executed": true},
         "assertions": [{"kind": "exit", "path": "$.expected.exit", "op": "eq", "expected": 0, "actual": 0, "state": "pass"}],
         "issues": [], "diff": null, "first_diff": null},
        {"case_id": "case_b", "kind": "op", "status": "fail",
         "expected": {"exit": 0}, "actual": {"exit": 1, "digest": null},
         "assertions": [
           {"kind": "digest", "path": "$.expected.digest", "op": "eq", "expected": "aaa", "actual": null, "state": "fail"},
           {"kind": "exit", "path": "$.expected.exit", "op": "eq", "expected": 0, "actual": 1, "state": "pass"}
         ],
         "issues": [{"code": "digest_path_missing", "path": "$.expected.digest_path", "message": "缺摘要", "fix": "补 expected.digest_path"}],
         "diff": {"kind": "digest", "path": "$.expected.digest", "expected": "aaa", "actual": "bbb", "message": "摘要不符"},
         "first_diff": {"path": "$.a", "kind": "value_diff", "expected": 5, "actual": true, "char_offset": 3,
                        "expected_context": "上下文", "actual_context": null}},
        {"case_id": "case_c", "kind": "rebuild", "status": "skipped", "skip_reason": "unaffected",
         "expected": {}, "actual": null, "assertions": [], "issues": [], "diff": null, "first_diff": null}
      ],
      "summary": {"total": 3, "selected": 2, "executed": 2, "passed": 1, "failed": 1, "skipped": 1, "errors": 0,
                  "assertions_total": 3, "assertions_failed": 1, "verdict": "failed"},
      "warnings": [
        {"code": "uncovered_case_rerun", "case_id": "case_c", "path": "$.cases[2].covers", "message": "没有 covers"},
        {"code": "no_affected_cases", "path": "$.changed", "message": "未匹配任何 case"}
      ],
      "report_digest": "report-digest-64",
      "future_field": {"keep": true}
    }
    """;

    private static void TextSemantics(Action<bool, string> check)
    {
        check(RegressionText.NodeText(null) == "", "regression text missing null empty");
        check(RegressionText.NodeText(E("null")) == "", "regression text json null empty");
        check(RegressionText.NodeText(E("\"raw\"")) == "raw", "regression text string raw");
        check(RegressionText.NodeText(E("12")) == "12", "regression text number");
        check(RegressionText.NodeText(E("5.5")) == "5.5", "regression text decimal");
        check(RegressionText.NodeText(E("true")) == "true", "regression text bool lowercase");
        check(RegressionText.NodeText(E("false")) == "false", "regression text false lowercase");
        check(RegressionText.NodeText(E("{\"a\":1}")) == "{\"a\":1}", "regression text object compact json");
        check(RegressionText.NodeText(E("[1,\"x\"]")) == "[1,\"x\"]", "regression text array compact json");
        check(RegressionText.Truth(E("true")), "regression truth bool true");
        check(!RegressionText.Truth(E("false")), "regression truth bool false");
        check(RegressionText.Truth(E("\"TRUE\"")), "regression truth string case-insensitive");
        check(!RegressionText.Truth(E("\"yes\"")), "regression truth string other false");
        check(!RegressionText.Truth(null), "regression truth missing false");
        check(!RegressionText.Truth(E("1")), "regression truth number false");
        check(!RegressionText.Truth(E("null")), "regression truth json null false");
        check(RegressionText.Long(0) == "0" && RegressionText.Long(1234567890123) == "1234567890123", "regression long number text");
        check(RegressionText.Long(null) == "", "regression long missing empty");
        check(!RegressionText.Present(null) && !RegressionText.Present(E("null")), "regression present missing/json null false");
        check(RegressionText.Present(E("\"\"")) && RegressionText.Present(E("0")) && RegressionText.Present(E("false")), "regression present empty string/zero/false true");
    }

    private static void ReportShape(Action<bool, string> check)
    {
        var res = Resp(ReportJson);
        var snapshot = RegressionViewParser.Report(res);
        check(snapshot is not null, "regression report parsed");
        if (snapshot is null) return;
        var rep = snapshot.View;
        check(rep.Id == "rr_0123456789abcdef" && rep.ReportDigest == "report-digest-64", "regression report id/digest");
        check(rep.SuiteId == "rs_demo" && rep.SuiteVersion == "1.2.0" && rep.SuiteDigest == "suite-digest-64" && rep.CreatedAt == "2026-12-25T10:00:00+08:00", "regression report suite binding fields");
        var sm = rep.Summary;
        check(sm is not null && sm.Verdict == "failed", "regression report summary verdict");
        check(sm?.Total == 3 && sm.Selected == 2 && sm.Passed == 1 && sm.Failed == 1 && sm.Skipped == 1 && sm.Errors == 0 && sm.AssertionsTotal == 3 && sm.AssertionsFailed == 1, "regression report summary counts");
        check(RegressionText.Long(sm?.Passed) == "1" && RegressionText.Long(sm?.AssertionsFailed) == "1", "regression report summary count text");
        var sel = rep.Selection;
        check(sel?.Mode == "changed" && sel.Policy == "uncovered_cases_rerun", "regression report selection mode/policy");
        check(RegressionText.NodeText(sel?.Changed) == "[\"asset:cost_summary\",\"app/x.rs\"]", "regression report selection changed array text");
        check(RegressionText.NodeText(sel?.Affected) == "[\"case_a\"]" && RegressionText.NodeText(sel?.Unaffected) == "[\"case_b\"]" && RegressionText.NodeText(sel?.Unknown) == "[\"case_c\"]", "regression report selection affected/unaffected/unknown");
        check(rep.Cases is not null && rep.Cases.Count == 3, "regression report cases count");
        if (rep.Cases is null || rep.Cases.Count != 3) return;
        var pass = rep.Cases[0];
        check(pass?.CaseId == "case_a" && pass.Status == "pass" && pass.Kind == "contract", "regression case pass fields");
        check(RegressionText.NodeText(pass?.Actual?.Exit) == "0" && RegressionText.NodeText(pass?.Actual?.Digest) == "sha256:ok", "regression case pass actual exit/digest");
        var fail = rep.Cases[1];
        check(fail?.CaseId == "case_b" && fail.Status == "fail" && fail.Kind == "op", "regression case fail fields");
        check(RegressionText.NodeText(fail?.Actual?.Exit) == "1" && RegressionText.NodeText(fail?.Actual?.Digest) == "", "regression case fail actual exit/digest");
        check(fail?.Assertions is not null && fail.Assertions.Count == 2, "regression case fail assertions count");
        var chk = fail?.Assertions?[0];
        check(chk?.Kind == "digest" && chk.Path == "$.expected.digest" && chk.Op == "eq" && chk.State == "fail", "regression assertion identity fields");
        check(RegressionText.NodeText(chk?.Expected) == "aaa" && RegressionText.NodeText(chk?.Actual) == "" && RegressionText.NodeText(fail?.Assertions?[1]?.Actual) == "1", "regression assertion expected/actual text");
        var diff = fail?.Diff;
        check(diff?.Kind == "digest" && diff.Path == "$.expected.digest" && diff.Message == "摘要不符", "regression diff fields");
        check(RegressionText.NodeText(diff?.Expected) == "aaa" && RegressionText.NodeText(diff?.Actual) == "bbb", "regression diff expected/actual text");
        var fd = fail?.FirstDiff;
        check(fd?.Path == "$.a" && RegressionText.NodeText(fd.Expected) == "5" && RegressionText.NodeText(fd.Actual) == "true", "regression first_diff path/expected/actual text");
        check(RegressionText.NodeText(fd?.CharOffset) == "3", "regression first_diff char_offset");
        check(fd is not null && RegressionText.Present(fd.ExpectedContext) && RegressionText.NodeText(fd.ExpectedContext) == "上下文", "regression first_diff expected_context present");
        check(fd is not null && !RegressionText.Present(fd.ActualContext), "regression first_diff actual_context null omitted");
        var issue = fail?.Issues?[0];
        check(issue?.Code == "digest_path_missing" && issue.Path == "$.expected.digest_path" && issue.Message == "缺摘要" && issue.Fix == "补 expected.digest_path", "regression case issue fields");
        var skip = rep.Cases[2];
        check(skip?.CaseId == "case_c" && skip.Status == "skipped" && skip.SkipReason == "unaffected" && skip.Actual is null && skip.Diff is null && skip.FirstDiff is null, "regression skipped case fields");
        check(rep.Warnings is not null && rep.Warnings.Count == 2, "regression report warnings count");
        check(rep.Warnings?[0]?.Code == "uncovered_case_rerun" && rep.Warnings[0]?.CaseId == "case_c" && rep.Warnings[0]?.Message == "没有 covers", "regression warning with case_id");
        check(rep.Warnings?[1]?.Code == "no_affected_cases" && rep.Warnings[1]?.CaseId is null && rep.Warnings[1]?.Message == "未匹配任何 case", "regression warning without case_id tolerates missing");
        var doc = RegressionJson.ReportObject(snapshot);
        check(ReferenceEquals(doc, res.Result), "regression report snapshot keeps raw report document");
        check(doc["report_digest"]?.GetValue<string>() == "report-digest-64" && doc["future_field"] is JsonObject, "regression report raw document preserves unknown fields");
        var shown = RegressionViewParser.Report(Resp(ReportJson));
        check(shown is not null && shown.View.ReportDigest == "report-digest-64" && !ReferenceEquals(RegressionJson.ReportObject(shown), doc), "regression report-show parses same shape as run");
    }

    private static void ReportListShape(Action<bool, string> check)
    {
        var json = """
        {"schema":"nf-regression-report-list/1","root":"/tmp/root","count":1,
         "reports":[{"id":"rr_0123456789abcdef","path":"regression-reports/rr_0123456789abcdef.json","valid":false,"issues_count":2,
           "suite_id":"rs_demo","suite_digest":"sd","verdict":"failed","passed":1,"failed":1,"skipped":1,"total":3,
           "report_digest":"rd","created_at":"2026-12-25T10:00:00+08:00"}],
         "invalid":[{"path":"regression-reports/bad.json","code":"bad_json","message":"不是 JSON object"}]}
        """;
        var doc = RegressionViewParser.ReportList(Resp(json));
        check(doc is not null && doc.Count == 1, "regression report list count");
        check(doc?.Invalid is not null && doc.Invalid.Count == 1 && doc.Invalid[0]?.Code == "bad_json" && doc.Invalid[0]?.Path == "regression-reports/bad.json", "regression report list invalid entries");
        var r = doc?.Reports?[0];
        check(r?.Id == "rr_0123456789abcdef" && r.Verdict == "failed" && r.SuiteId == "rs_demo" && r.ReportDigest == "rd" && r.Path == "regression-reports/rr_0123456789abcdef.json", "regression report list item fields");
        check(RegressionText.NodeText(r?.Valid) == "false" && RegressionText.Truth(r?.Valid) == false, "regression report list item valid false text");
        check(RegressionText.Long(r?.Passed) == "1" && RegressionText.Long(r?.Failed) == "1" && RegressionText.Long(r?.Skipped) == "1", "regression report list item counts");
        var empty = RegressionViewParser.ReportList(Resp("{}"));
        check(empty is not null && empty.Count is null && empty.Reports is null && empty.Invalid is null, "regression report list empty object tolerated");
    }

    private static void SuiteListShape(Action<bool, string> check)
    {
        var json = """
        {"schema":"nf-regression-suite-list/1","root":"/tmp/root","count":2,
         "suites":[
           {"id":"rs_a","path":"regression-suites/rs_a.json","valid":true,"issues_count":0,"case_count":2,"version":"1.0.0",
            "pack_id":"pack_x","pack_version":"2.0.0","recipe_id":null,"recipe_version":null,"suite_digest":"sd_a","computed_suite_digest":"sd_a"},
           {"id":"rs_b","path":"regression-suites/rs_b.json","valid":false,"issues_count":3,"case_count":0,"version":"0.1.0",
            "pack_id":null,"pack_version":null,"recipe_id":"recipe_y","recipe_version":"1.1.1","suite_digest":"sd_b","computed_suite_digest":"sd_b2"}
         ],
         "invalid":[{"path":"regression-suites/x.json","code":"bad_suite_id","message":"suite 文件名不是合法 suite id：x"}]}
        """;
        var doc = RegressionViewParser.SuiteList(Resp(json));
        check(doc is not null && doc.Count == 2, "regression suite list count");
        check(doc?.Invalid is not null && doc.Invalid.Count == 1 && doc.Invalid[0]?.Code == "bad_suite_id", "regression suite list invalid entries");
        var a = doc?.Suites?[0];
        check(a?.Id == "rs_a" && a.Version == "1.0.0" && a.PackId == "pack_x" && a.PackVersion == "2.0.0" && a.RecipeId is null, "regression suite list item fields");
        check(RegressionText.NodeText(a?.Valid) == "true" && RegressionText.Long(a?.IssuesCount) == "0" && RegressionText.Long(a?.CaseCount) == "2", "regression suite list item valid/issues/cases text");
        check(a?.SuiteDigest == "sd_a" && a.Path == "regression-suites/rs_a.json", "regression suite list digest/path");
        var b = doc?.Suites?[1];
        check(b?.Id == "rs_b" && RegressionText.NodeText(b?.Valid) == "false" && RegressionText.Long(b?.IssuesCount) == "3" && b?.RecipeId == "recipe_y" && b?.RecipeVersion == "1.1.1", "regression suite list second row");
        var empty = RegressionViewParser.SuiteList(Resp("{}"));
        check(empty is not null && empty.Count is null && empty.Suites is null && empty.Invalid is null, "regression suite list empty object tolerated");
    }

    private static void SuiteShapeAndFile(Action<bool, string> check)
    {
        var res = Resp("{\"id\":\"rs_file\",\"version\":\"1.0.0\",\"cases\":[],\"suite_digest\":\"sd\",\"extra\":1}");
        var snapshot = RegressionViewParser.Suite(res);
        check(snapshot is not null && ReferenceEquals(RegressionJson.SuiteObject(snapshot), res.Result), "regression suite snapshot keeps raw suite document");
        check(RegressionJson.SuiteObject(snapshot!)["extra"]?.GetValue<int>() == 1, "regression suite snapshot preserves unknown fields");
        check(RegressionViewParser.Suite(Resp("[]")) is null && RegressionViewParser.Suite(Failed()) is null, "regression suite non-object null");

        var dir = Path.Combine(AppContext.BaseDirectory, "regression-tests-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(dir);
        try
        {
            var good = Path.Combine(dir, "suite.json");
            File.WriteAllText(good, "{\"id\":\"rs_good\",\"extra\":2}");
            var loaded = RegressionViewParser.SuiteFile(good, out var goodError);
            check(goodError is null && loaded is not null && RegressionJson.SuiteObject(loaded)["id"]?.GetValue<string>() == "rs_good", "regression suite file parse object");
            check(loaded is not null && RegressionJson.SuiteObject(loaded)["extra"]?.GetValue<int>() == 2, "regression suite file preserves fields");
            var arrayFile = Path.Combine(dir, "array.json");
            File.WriteAllText(arrayFile, "[1,2]");
            var arrayLoaded = RegressionViewParser.SuiteFile(arrayFile, out var arrayError);
            check(arrayLoaded is null && arrayError is null, "regression suite file non-object returns null without error");
            var badFile = Path.Combine(dir, "bad.json");
            File.WriteAllText(badFile, "{bad");
            var badLoaded = RegressionViewParser.SuiteFile(badFile, out var badError);
            check(badLoaded is null && !string.IsNullOrEmpty(badError), "regression suite file bad json returns exception message");
            var missing = RegressionViewParser.SuiteFile(Path.Combine(dir, "missing.json"), out var missingError);
            check(missing is null && !string.IsNullOrEmpty(missingError), "regression suite file missing returns exception message");
        }
        finally { try { Directory.Delete(dir, true); } catch { } }
    }

    private static void DeliverableAndVerify(Action<bool, string> check)
    {
        var json = """
        {"schema":"nf-regression-deliverable/1","deliverable":false,"target_type":"pack","target_id":"pack_x","target_version":null,
         "version_source":"none","suite_id":null,"suite_version":null,"suite_digest":null,"suite_bound_version":null,
         "cases_total":0,"cases_executable":0,"reason":"没有绑定 suite","fix":"写 suite 并 save",
         "reasons":[{"code":"no_suite","path":"$.suite_id","message":"没有 suite","fix":"写 suite"}],
         "checked_at":"2026-12-25T10:00:00+08:00"}
        """;
        var o = RegressionViewParser.Deliverable(Resp(json));
        check(o is not null && RegressionText.NodeText(o.Deliverable) == "false" && RegressionText.Truth(o.Deliverable) == false, "regression deliverable false text/truth");
        check(o?.TargetType == "pack" && o.TargetId == "pack_x" && o.TargetVersion is null && o.VersionSource == "none", "regression deliverable target fields");
        check(o?.CasesTotal == 0 && o.CasesExecutable == 0 && o.Reason == "没有绑定 suite" && o.Fix == "写 suite 并 save", "regression deliverable counts/reason/fix");
        check(o?.Reasons is not null && o.Reasons.Count == 1 && o.Reasons[0]?.Code == "no_suite" && o.Reasons[0]?.Path == "$.suite_id" && o.Reasons[0]?.Fix == "写 suite", "regression deliverable reasons");
        var ok = RegressionViewParser.Deliverable(Resp("{\"deliverable\":true,\"target_type\":\"pack\",\"target_id\":\"p\",\"target_version\":\"1.0.0\",\"cases_total\":2,\"cases_executable\":2,\"reasons\":[]}"));
        check(ok is not null && RegressionText.NodeText(ok.Deliverable) == "true" && RegressionText.Truth(ok.Deliverable) && ok.Reasons is not null && ok.Reasons.Count == 0, "regression deliverable true with empty reasons");

        var verifyJson = """
        {"schema":"nf-regression-report-verify/1","ok":true,"valid":true,"report_id":"rr_0123456789abcdef",
         "report_digest":"rd","recomputed_digest":"rd","computed_id":"rr_0123456789abcdef","current":true,"stale":false,
         "suite_found":true,"suite_digest_matches":true,
         "issues":[{"code":"report_digest_mismatch","path":"$.report_digest","message":"不一致","fix":"重跑"}],
         "verify_digest":"vd"}
        """;
        var v = RegressionViewParser.ReportVerify(Resp(verifyJson));
        check(v is not null && RegressionText.NodeText(v.Valid) == "true" && RegressionText.Truth(v.Valid), "regression verify valid true");
        check(v?.Current is not null && RegressionText.NodeText(v.Current) == "true" && RegressionText.Truth(v.Current), "regression verify current true");
        check(v?.Stale is not null && RegressionText.NodeText(v.Stale) == "false" && !RegressionText.Truth(v.Stale), "regression verify stale false");
        check(v?.SuiteFound is not null && RegressionText.NodeText(v.SuiteFound) == "true" && RegressionText.NodeText(v.SuiteDigestMatches) == "true", "regression verify suite_found/suite_digest_matches");
        check(v?.ReportId == "rr_0123456789abcdef" && v.ReportDigest == "rd" && v.RecomputedDigest == "rd" && v.VerifyDigest == "vd", "regression verify digests");
        check(v?.Issues is not null && v.Issues.Count == 1 && v.Issues[0]?.Code == "report_digest_mismatch" && v.Issues[0]?.Path == "$.report_digest", "regression verify issues");
        var stale = RegressionViewParser.ReportVerify(Resp("{\"valid\":\"true\",\"stale\":\"TRUE\",\"current\":null,\"suite_found\":false,\"suite_digest_matches\":false}"));
        check(stale is not null && RegressionText.Truth(stale.Valid) && RegressionText.Truth(stale.Stale), "regression verify truth accepts string booleans");
        check(stale is not null && RegressionText.NodeText(stale.Current) == "" && RegressionText.NodeText(stale.SuiteFound) == "false", "regression verify null current empty, false suite_found text");
    }

    private static void SaveShapes(Action<bool, string> check)
    {
        var suiteSave = RegressionViewParser.SuiteSave(Resp("{\"schema\":\"nf-regression-suite-save/1\",\"saved\":true,\"already\":false,\"suite_id\":\"rs_a\",\"version\":\"1.0.0\",\"suite_digest\":\"sd\",\"case_count\":1,\"path\":\"regression-suites/rs_a.json\",\"confirm\":true}"));
        check(suiteSave is not null && suiteSave.Path == "regression-suites/rs_a.json" && suiteSave.SuiteId == "rs_a" && suiteSave.SuiteDigest == "sd", "regression suite save receipt fields");
        check(suiteSave is not null && RegressionText.NodeText(suiteSave.Already) == "false", "regression suite save already false text");
        var suiteAlready = RegressionViewParser.SuiteSave(Resp("{\"already\":true,\"path\":\"p\",\"suite_id\":\"rs_a\",\"suite_digest\":\"sd\"}"));
        check(suiteAlready is not null && RegressionText.NodeText(suiteAlready.Already) == "true" && RegressionText.Truth(suiteAlready.Already), "regression suite save already true");
        var reportSave = RegressionViewParser.ReportSave(Resp("{\"saved\":true,\"already\":true,\"report_id\":\"rr_0123456789abcdef\",\"report_digest\":\"rd\",\"verdict\":\"passed\",\"path\":\"regression-reports/rr_0123456789abcdef.json\"}"));
        check(reportSave is not null && reportSave.Path == "regression-reports/rr_0123456789abcdef.json" && reportSave.ReportId == "rr_0123456789abcdef" && reportSave.Verdict == "passed", "regression report save receipt fields");
        check(reportSave is not null && RegressionText.NodeText(reportSave.Already) == "true", "regression report save already text");
        var emptySave = RegressionViewParser.SuiteSave(Resp("{}"));
        check(emptySave is not null && emptySave.Path is null && emptySave.Already is null, "regression suite save empty object tolerated");
    }

    private static void FallbackShapes(Action<bool, string> check)
    {
        check(RegressionViewParser.Report(Failed()) is null, "regression report failed envelope null");
        check(RegressionViewParser.SuiteList(Failed()) is null && RegressionViewParser.ReportList(Failed()) is null && RegressionViewParser.Deliverable(Failed()) is null, "regression list/deliverable failed envelope null");
        check(RegressionViewParser.ReportVerify(Failed()) is null && RegressionViewParser.SuiteSave(Failed()) is null && RegressionViewParser.ReportSave(Failed()) is null, "regression verify/save failed envelope null");
        foreach (var shape in new[] { "[]", "null", "\"text\"", "12", "true" })
        {
            check(RegressionViewParser.Report(Resp(shape)) is null, "regression report non-object null: " + shape);
            check(RegressionViewParser.SuiteList(Resp(shape)) is null, "regression suite list non-object null: " + shape);
            check(RegressionViewParser.ReportList(Resp(shape)) is null, "regression report list non-object null: " + shape);
            check(RegressionViewParser.Deliverable(Resp(shape)) is null, "regression deliverable non-object null: " + shape);
            check(RegressionViewParser.ReportVerify(Resp(shape)) is null, "regression verify non-object null: " + shape);
            check(RegressionViewParser.SuiteSave(Resp(shape)) is null && RegressionViewParser.ReportSave(Resp(shape)) is null, "regression save non-object null: " + shape);
        }
        var emptyReport = RegressionViewParser.Report(Resp("{}"));
        check(emptyReport is not null && emptyReport.View.Id is null && emptyReport.View.Cases is null && emptyReport.View.Summary is null, "regression report empty object tolerated");
        check(RegressionViewParser.Report(Resp("{\"cases\":[1]}")) is null, "regression report malformed nested case returns null");
        var scalarSelection = RegressionViewParser.Report(Resp("{\"selection\":{\"changed\":\"x\"}}"));
        check(scalarSelection is not null && RegressionText.NodeText(scalarSelection.View.Selection?.Changed) == "x", "regression report scalar selection.changed tolerated as text");
    }

    private static void ViewModelState(Action<bool, string> check)
    {
        var vm = new RegressionPageViewModel();
        check(vm.CurrentReport is null, "regression vm starts without current report");
        var snapshot = RegressionViewParser.Report(Resp(ReportJson));
        check(snapshot is not null, "regression vm snapshot available");
        if (snapshot is null) return;
        vm.ApplyReport(snapshot);
        check(ReferenceEquals(vm.CurrentReport, snapshot), "regression vm apply report");
        vm.Reset();
        check(vm.CurrentReport is null, "regression vm reset clears report");
    }
}
