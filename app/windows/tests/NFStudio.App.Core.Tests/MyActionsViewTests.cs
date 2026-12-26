using System.Text.Json;
using System.Text.Json.Nodes;
using NFStudio.App.Core.Domain.MyActions;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>A-02：MyActionsPage typed view / parser / payload / 文本语义单测（不依赖 core/UI）。</summary>
internal static class MyActionsViewTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            CoreUxTextTestCatalog.InstallZh();
            TextSemantics(check);
            PayloadBoundary(check);
            ListView(check);
            ShowView(check);
            OperationView(check);
            RunView(check);
            Defaults(check);
        }
        catch (Exception ex)
        {
            check(false, "MyActionsViewTests crashed: " + ex.Message);
        }
    }

    private static CoreResponse Resp(string resultJson) =>
        CoreResponse.Parse("{\"ok\":true,\"exit\":0,\"result\":" + resultJson + "}");

    private static void TextSemantics(Action<bool, string> check)
    {
        using var doc = JsonDocument.Parse("{\"s\":\"x\",\"n\":12,\"t\":true,\"f\":false,\"z\":null,\"o\":{\"a\":1},\"a\":[1,2],\"e\":\"a\\\"b\"}");
        var r = doc.RootElement;
        check(MyActionsText.Text(r, "s") == "x", "myactions S string");
        check(MyActionsText.Text(r, "n") == "12", "myactions S number");
        check(MyActionsText.Text(r, "t") == "true" && MyActionsText.Text(r, "f") == "false", "myactions S bool");
        check(MyActionsText.Text(r, "z") == "" && MyActionsText.Text(r, "missing") == "", "myactions S null/missing empty");
        check(MyActionsText.Text(r, "o") == "{\"a\":1}", "myactions S object compact");
        check(MyActionsText.Text(r, "a") == "[1,2]", "myactions S array compact");
        check(MyActionsText.Text(r, "e") == "a\"b", "myactions S unescaped string");
        check(MyActionsText.RawValue(r, "a") == "[1,2]" && MyActionsText.RawValue(r, "s") == "\"x\"", "myactions raw present");
        check(MyActionsText.RawValue(r, "z") == "" && MyActionsText.RawValue(r, "missing") == "", "myactions raw null/missing empty");
        check(MyActionsText.RawOr(r, "a", "FALLBACK") == "[1,2]", "myactions raw or present");
        check(MyActionsText.RawOr(r, "z", "FALLBACK") == "FALLBACK" && MyActionsText.RawOr(r, "missing", "FALLBACK") == "FALLBACK", "myactions raw or fallback");
        check(MyActionsText.RawOrNull(r, "z") == "null" && MyActionsText.RawOrNull(r, "missing") == "null" && MyActionsText.RawOrNull(r, "n") == "12", "myactions raw or null");
        using var junk = JsonDocument.Parse("{\"items\":[{\"id\":\"a\"},1,null,\"x\",[1],{}]}");
        var j = junk.RootElement;
        check(MyActionsText.ObjectItems(j, "items").Count == 2, "myactions ObjectItems skips non-object");
        check(MyActionsText.ObjectItems(j, "missing").Count == 0, "myactions ObjectItems missing empty");
        check(MyActionsText.HasNonEmptyArray(j, "items") && MyActionsText.HasNonEmptyArray(r, "a") && !MyActionsText.HasNonEmptyArray(r, "o") && !MyActionsText.HasNonEmptyArray(r, "missing"), "myactions HasNonEmptyArray");
        check(MyActionsText.Root(Resp("[]")) is null && MyActionsText.Root(Resp("null")) is null, "myactions root non-object null");
        var resp = CoreResponse.Parse("{\"ok\":true,\"exit\":0,\"result\":{\"u\":\"中文\",\"o\":{\"k\":\"中文\",\"q\":\"a\\\"b\"},\"n\":12.5,\"t\":true,\"z\":null,\"a\":[1,{\"x\":\"中\"}]}}");
        var root2 = MyActionsText.Root(resp);
        var old = resp.Result;
        if (root2 is { } rr && old is not null)
        {
            check(MyActionsText.Text(rr, "u") == "中文" && MyActionsText.Text(rr, "u") == old["u"]?.GetValue<string>(), "myactions S string matches old node semantics");
            check(MyActionsText.Text(rr, "o") == old["o"]?.ToJsonString(), "myactions S object matches old node ToJsonString");
            check(MyActionsText.Text(rr, "a") == old["a"]?.ToJsonString(), "myactions S array matches old node ToJsonString");
            check(MyActionsText.Text(rr, "n") == old["n"]?.ToJsonString() && MyActionsText.Text(rr, "t") == old["t"]?.ToJsonString(), "myactions S numbers/bools match old node ToJsonString");
            check(MyActionsText.RawOr(rr, "o", "{}") == old["o"]?.ToJsonString(), "myactions raw object matches old node ToJsonString");
            check(MyActionsText.RawValue(rr, "a") == old["a"]?.ToJsonString(), "myactions raw array matches old node ToJsonString");
            check(MyActionsText.RawOr(rr, "z", "F") == "F" && MyActionsText.RawOr(rr, "missing", "F") == "F", "myactions raw fallbacks match old null-coalesce");
        }
        else check(false, "myactions root for node semantics");
    }

    private static void PayloadBoundary(Action<bool, string> check)
    {
        var spec = MyActionSpecPayload.Parse("  {\"name\":\"a\",\"steps\":[]}  ", out var serr);
        check(spec is not null && serr == "", "spec payload ok");
        check(spec is not null && spec.Value.ToJsonString() == "{\"name\":\"a\",\"steps\":[]}", "spec payload holds object");
        check(MyActionSpecPayload.Parse("   ", out var eerr) is null &&
            eerr == "[NF-MA-010] 动作规格为空 · 修复：填写 {name,description?,params?,steps} JSON 后再保存/更新", "spec empty old copy");
        check(MyActionSpecPayload.Parse("[]", out var aerr) is null &&
            aerr == "[NF-MA-010] 动作规格顶层必须是 JSON object · 修复：{name,description?,params?,steps}", "spec array old copy");
        check(MyActionSpecPayload.Parse("null", out var nerr) is null && nerr.StartsWith("[NF-MA-010] 动作规格顶层必须是 JSON object", StringComparison.Ordinal), "spec null old copy");
        var perr = string.Empty;
        check(MyActionSpecPayload.Parse("{bad", out perr) is null &&
            perr.StartsWith("[NF-MA-010] 动作规格 JSON 解析失败：", StringComparison.Ordinal) &&
            perr.EndsWith(" · 修复：检查 JSON 语法", StringComparison.Ordinal), "spec parse error old copy");

        var emptyParams = MyActionParamsPayload.Parse("   ", out var peerr);
        check(emptyParams is not null && peerr == "" && emptyParams.Value.ToJsonString() == "{}", "params empty is empty object");
        var paramsPayload = MyActionParamsPayload.Parse("{\"topic\":\"hello\",\"limit\":3}", out var perr2);
        check(paramsPayload is not null && perr2 == "" && paramsPayload.Value.ToJsonString() == "{\"topic\":\"hello\",\"limit\":3}", "params payload holds object");
        check(MyActionParamsPayload.Parse("[]", out var paerr) is null &&
            paerr == "[NF-MA-001] 参数必须是 JSON object · 修复：给 {参数名: 值}（如 {\"topic\":\"hello\"}）", "params array old copy");
        var pperr = string.Empty;
        check(MyActionParamsPayload.Parse("{bad", out pperr) is null &&
            pperr.StartsWith("[NF-MA-001] 参数 JSON 解析失败：", StringComparison.Ordinal) &&
            pperr.EndsWith(" · 修复：检查 JSON 语法", StringComparison.Ordinal), "params parse error old copy");
    }

    private static void ListView(Action<bool, string> check)
    {
        var v = MyActionsViewParser.List(Resp("""
{"actions":[{"id":"ma_1","name":"A","version":2,"step_count":3,"write_step_count":1,"param_count":4,"action_digest":"ad"},"junk",5],
 "invalid":[{"path":"p","code":"c","message":"m"},null],
 "count":1,"total":2,"invalid_count":1,"list_digest":"ld"}
"""));
        check(v.Actions.Count == 1 && v.Actions[0].Id == "ma_1" && v.Actions[0].Name == "A", "list items parsed/skip junk");
        check(v.Actions[0].Version == "2" && v.Actions[0].StepCount == "3" && v.Actions[0].WriteStepCount == "1" &&
            v.Actions[0].ParamCount == "4" && v.Actions[0].ActionDigest == "ad", "list item text fields");
        check(v.Invalid.Count == 1 && v.Invalid[0].Path == "p" && v.Invalid[0].Code == "c" && v.Invalid[0].Message == "m", "list invalid parsed/skip null");
        check(v.Count == "1" && v.Total == "2" && v.InvalidCount == "1" && v.ListDigest == "ld", "list root text fields");
        var missingArray = MyActionsViewParser.List(Resp("{\"actions\":{},\"invalid\":\"x\"}"));
        check(missingArray.Actions.Count == 0 && missingArray.Invalid.Count == 0, "list non-array empty");
    }

    private static void ShowView(Action<bool, string> check)
    {
        var v = MyActionsViewParser.Show(Resp("""
{"action":{"id":"ma_1","name":"A","description":"D","params":[{"name":"p"}],"steps":[{"id":"s1"}],"by":"u","created_at":"t1","updated_at":"t2"},
 "version":2,"source":"latest","all_valid":true,"show_digest":"sd",
 "params":{"provided":{"topic":"hi"},"effective":{"topic":"hi"},"missing":["x"],"unknown":[],"issues":[{"code":"NF-MA-022","path":"params.topic","message":"bad"},"junk"]},
 "steps":[
  {"index":0,"id":"s1","op":"task-center","write":false,"capability":"read","valid":true,"label":"L1","args":{"topic":"{{topic}}"},"effective_args":{"topic":"hi"},"effective_args_digest":"ead1","unresolved":[],"issues":[]},
  {"index":1,"id":"s2","op":"write-op","write":"TRUE","capability":"edit","valid":"false","label":"","args":null,"effective_args":[1,2],"effective_args_digest":"ead2","unresolved":["u1",2],"issues":[{"code":"X","path":"p","message":"m"}]},
  "junk"
 ]}
"""));
        check(v.HasAction && v.ActionId == "ma_1" && v.ActionName == "A" && v.ActionDescription == "D" && v.ActionBy == "u" && v.ActionCreatedAt == "t1" && v.ActionUpdatedAt == "t2", "show action fields");
        check(v.ActionSpecJson == "{\"name\":\"A\",\"description\":\"D\",\"params\":[{\"name\":\"p\"}],\"steps\":[{\"id\":\"s1\"}]}", "show spec json order + fields");
        check(v.Version == "2" && v.Source == "latest" && v.AllValid == "true" && v.ShowDigest == "sd", "show root fields");
        check(v.HasParams && v.ParamsProvidedJson == "{\"topic\":\"hi\"}" && v.ParamsEffectiveJson == "{\"topic\":\"hi\"}" && v.ParamsMissingJson == "[\"x\"]" && v.ParamsUnknownJson == "[]", "show params raw");
        check(v.ParamIssues.Count == 1 && v.ParamIssues[0].Code == "NF-MA-022" && v.ParamIssues[0].Path == "params.topic" && v.ParamIssues[0].Message == "bad", "show param issues skip junk");
        check(v.Steps.Count == 2, "show steps skip junk");
        var s0 = v.Steps[0];
        check(s0.Index == "0" && s0.Id == "s1" && s0.Op == "task-center" && !s0.IsWrite && s0.WriteText == "false", "show step0 bool false");
        check(s0.Capability == "read" && s0.Valid == "true" && s0.Label == "L1", "show step0 text fields");
        check(s0.ArgsJson == "{\"topic\":\"{{topic}}\"}" && s0.EffectiveArgsJson == "{\"topic\":\"hi\"}" && s0.EffectiveArgsDigest == "ead1", "show step0 args raw");
        check(!s0.HasUnresolved && s0.UnresolvedJson == "[]" && s0.Issues.Count == 0, "show step0 unresolved empty");
        var s1 = v.Steps[1];
        check(s1.IsWrite && s1.WriteText == "TRUE", "show step1 string TRUE is write");
        check(s1.Label == "" && s1.Valid == "false" && s1.ArgsJson == "{}", "show step1 null args fallback and empty label");
        check(s1.EffectiveArgsJson == "[1,2]" && s1.EffectiveArgsDigest == "ead2", "show step1 effective args raw");
        check(s1.HasUnresolved && s1.UnresolvedJson == "[\"u1\",2]", "show step1 unresolved raw");
        check(s1.Issues.Count == 1 && s1.Issues[0].Code == "X" && s1.Issues[0].Path == "p" && s1.Issues[0].Message == "m", "show step1 issues");

        var nulls = MyActionsViewParser.Show(Resp("{\"action\":{\"id\":\"ma_2\",\"name\":\"N\"},\"steps\":\"x\",\"params\":null}"));
        check(nulls.ActionSpecJson == "{\"name\":\"N\",\"description\":null,\"params\":null,\"steps\":null}", "show spec json null placeholders");
        check(!nulls.HasParams && nulls.ParamsProvidedJson == "{}" && nulls.ParamsMissingJson == "[]" && nulls.ParamIssues.Count == 0, "show missing params defaults");
        check(nulls.Steps.Count == 0, "show non-array steps empty");
    }

    private static void OperationView(Action<bool, string> check)
    {
        var v = MyActionsViewParser.Operation(Resp("""
{"action":"save","action_id":"ma_1","name":"A","version":1,"previous_version":null,"already":false,"changed":true,
 "action_digest":"ad","receipt_digest":"rd","action_path":"p","history":[{"version":1}],
 "record":{"name":"A","description":"D","by":"studio","created_at":"c","updated_at":"u","steps":[{"id":"s1","op":"o","args":{"a":1}},{"id":"s2","op":"o2"},5]}}
"""));
        check(v.Action == "save" && v.ActionId == "ma_1" && v.Name == "A" && v.Version == "1" && v.PreviousVersion == "", "operation root fields");
        check(v.Already == "false" && v.Changed == "true" && v.ActionDigest == "ad" && v.ReceiptDigest == "rd" && v.ActionPath == "p", "operation digests");
        check(v.HistoryJson == "[{\"version\":1}]", "operation history raw");
        check(v.Record is not null && v.Record.Name == "A" && v.Record.Description == "D" && v.Record.By == "studio" && v.Record.CreatedAt == "c" && v.Record.UpdatedAt == "u", "operation record fields");
        check(v.Record is not null && v.Record.Steps.Count == 2 && v.Record.Steps[0].Id == "s1" && v.Record.Steps[0].Op == "o" && v.Record.Steps[0].ArgsJson == "{\"a\":1}", "operation record steps skip junk");
        check(v.Record is not null && v.Record.Steps[1].ArgsJson == "{}", "operation record missing args fallback");
        var v2 = MyActionsViewParser.Operation(Resp("{\"action\":\"update\",\"history\":null,\"record\":\"x\"}"));
        check(v2.Record is null && v2.HistoryJson == "[]" && v2.Name == "", "operation missing record/null history fallback");
    }

    private static void RunView(Action<bool, string> check)
    {
        var v = MyActionsViewParser.Run(Resp("""
{"status":"blocked","run_id":"r1","run_digest":"rd","action_id":"ma_1","action_version":2,"action_digest":"ad",
 "completed_steps":["s1"],"pending_steps":["s2"],"approve_steps":[],
 "error":{"step_id":"s2","step_index":1,"op":"write-op","code":"NF-MA-030","message":"need approve","fix":"select"},
 "steps":[{"index":0,"id":"s1","op":"read-op","write":false,"status":"completed","effective_args_digest":"e1","result_digest":"r1"},
  {"index":1,"id":"s2","op":"write-op","write":true,"status":"blocked","effective_args_digest":"e2","result_digest":"","error":{"code":"NF-MA-030","message":"no approve","fix":"re-run"}},
  "junk"]}
"""));
        check(v.Status == "blocked" && v.RunId == "r1" && v.RunDigest == "rd" && v.ActionId == "ma_1" && v.ActionVersion == "2" && v.ActionDigest == "ad", "run root fields");
        check(v.CompletedStepsJson == "[\"s1\"]" && v.PendingStepsJson == "[\"s2\"]" && v.ApproveStepsJson == "[]", "run step arrays raw");
        check(v.Error is not null && v.Error.StepId == "s2" && v.Error.StepIndex == "1" && v.Error.Op == "write-op" && v.Error.Code == "NF-MA-030" && v.Error.Message == "need approve" && v.Error.Fix == "select", "run error fields");
        check(v.Steps.Count == 2, "run steps skip junk");
        var s0 = v.Steps[0];
        check(s0.Index == "0" && s0.Id == "s1" && s0.Op == "read-op" && !s0.IsWrite && s0.Status == "completed" && s0.EffectiveArgsDigest == "e1" && s0.ResultDigest == "r1" && s0.Error is null, "run step0 fields");
        var s1 = v.Steps[1];
        check(s1.Index == "1" && s1.Id == "s2" && s1.Op == "write-op" && s1.IsWrite && s1.Status == "blocked" && s1.EffectiveArgsDigest == "e2" && s1.ResultDigest == "", "run step1 fields");
        check(s1.Error is not null && s1.Error.Code == "NF-MA-030" && s1.Error.Message == "no approve" && s1.Error.Fix == "re-run", "run step1 error fields");

        var ok = MyActionsViewParser.Run(Resp("{\"status\":\"SUCCEEDED\",\"steps\":\"x\",\"error\":null,\"completed_steps\":null}"));
        check(ok.Status.Equals("succeeded", StringComparison.OrdinalIgnoreCase), "run succeeded case-insensitive");
        check(ok.Steps.Count == 0 && ok.Error is null && ok.CompletedStepsJson == "[]" && ok.PendingStepsJson == "[]" && ok.ApproveStepsJson == "[]", "run missing arrays fallback");
    }

    private static void Defaults(Action<bool, string> check)
    {
        var nonObj = MyActionsText.Root(Resp("[]"));
        check(nonObj is null, "defaults root non-object");
        var l = MyActionsViewParser.List(Resp("[]"));
        check(l.Actions.Count == 0 && l.Invalid.Count == 0 && l.Count == "" && l.ListDigest == "", "defaults list view");
        var s = MyActionsViewParser.Show(Resp("null"));
        check(!s.HasAction && !s.HasParams && s.ActionSpecJson == "" && s.Steps.Count == 0 && s.ParamIssues.Count == 0, "defaults show view");
        var o = MyActionsViewParser.Operation(Resp("\"x\""));
        check(o.Record is null && o.Name == "" && o.HistoryJson == "[]", "defaults operation view");
        var r = MyActionsViewParser.Run(Resp("7"));
        check(r.Status == "" && r.Error is null && r.Steps.Count == 0, "defaults run view");
        var noResult = CoreResponse.Parse("{\"ok\":true,\"exit\":0}");
        check(MyActionsText.Root(noResult) is null && MyActionsViewParser.List(noResult).Actions.Count == 0, "defaults null result");
    }
}