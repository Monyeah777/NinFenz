using System.Text.Json;
using System.Text.Json.Nodes;
using NFStudio.App.Core.Domain.Constraint;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>A-02：ConstraintPage typed view / parser / view model 单测（不依赖 core/UI）。
/// 逐项核对旧页面 PageUi.S / PageUi.Truth / as 对象 / is 数组 / Count / ToJsonString 的读取语义。</summary>
internal static class ConstraintViewTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            TextSemantics(check);
            ListShape(check);
            PackShape(check);
            ReportShape(check);
            AttachShape(check);
            ViewModelRules(check);
            BoundaryShape(check);
        }
        catch (Exception ex)
        {
            check(false, "ConstraintViewTests crashed: " + ex.Message);
        }
    }

    private static CoreResponse Resp(string resultJson) =>
        CoreResponse.Parse("{\"ok\":true,\"exit\":0,\"result\":" + resultJson + "}");

    private static CoreResponse ErrorResp() =>
        CoreResponse.Parse("{\"ok\":false,\"exit\":1,\"error\":{\"code\":\"NF-CPT-001\",\"message\":\"m\",\"fix\":\"f\",\"exit\":1}}");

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

    private static bool LegacyTruth(JsonNode? node)
    {
        if (node is null) return false;
        if (node is JsonValue v)
        {
            try { if (v.TryGetValue<bool>(out var b)) return b; } catch (InvalidOperationException) { }
            try { if (v.TryGetValue<string>(out var s)) return string.Equals(s, "true", StringComparison.OrdinalIgnoreCase); } catch (InvalidOperationException) { }
        }
        return false;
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
            check(ConstraintText.Text(El(json)) == legacy, "constraint text matches legacy S: " + json);
        }
        check(ConstraintText.Text((JsonElement?)null) == "", "constraint text missing null empty");
        check(ConstraintText.Text(El("null")) == "", "constraint text json null empty");
        check(ConstraintText.Text(El("\"hi\"")) == "hi", "constraint text string raw");
        check(ConstraintText.Text(El("12")) == "12", "constraint text number");
        check(ConstraintText.Text(El("true")) == "true", "constraint text bool");
        check(ConstraintText.Text(El("{\"b\":2,\"a\":1}")) == "{\"b\":2,\"a\":1}", "constraint text object compact json");
        check(ConstraintText.Text(El("[1,true,\"x\"]")) == "[1,true,\"x\"]", "constraint text array compact json");

        var obj = El("{\"a\":\"x\",\"n\":3,\"b\":false,\"o\":{\"k\":1}}");
        check(ConstraintText.Text(obj, "a") == "x", "constraint str string raw");
        check(ConstraintText.Text(obj, "n") == "3", "constraint str number text");
        check(ConstraintText.Text(obj, "b") == "false", "constraint str bool text");
        check(ConstraintText.Text(obj, "o") == "{\"k\":1}", "constraint str object compact");
        check(ConstraintText.Text(obj, "missing") == "", "constraint str missing empty");
        check(ConstraintText.Text(El("[]"), "a") == "", "constraint str non-object empty");

        foreach (var json in new[]
        {
            "null", "true", "false", "\"true\"", "\"TRUE\"", "\"True\"", "\"false\"",
            "\"yes\"", "1", "0", "{}", "[]", "\"\""
        })
        {
            check(ConstraintText.Truth(El(json)) == LegacyTruth(JsonNode.Parse(json)), "constraint truth matches legacy: " + json);
        }
        check(ConstraintText.Truth(obj, "missing") == false, "constraint truth missing false");
        check(ConstraintText.Truth(El("{\"b\":true}"), "b"), "constraint truth obj bool true");
        check(ConstraintText.Truth(El("{\"b\":\"true\"}"), "b"), "constraint truth obj string true");
        check(!ConstraintText.Truth(El("{\"b\":\"false\"}"), "b"), "constraint truth obj string false");

        foreach (var json in new[]
        {
            "{}", "{\"params\":null}", "{\"params\":{\"terms\":[\"a\",\"b\"]}}",
            "{\"params\":[1,2]}", "{\"params\":7}", "{\"params\":false}", "{\"params\":\"x\"}"
        })
        {
            var legacy = JsonNode.Parse(json)!["params"]?.ToJsonString() ?? "{}";
            check(ConstraintText.RawOr(El(json), "params", "{}") == legacy, "constraint raw or matches legacy: " + json);
        }

        foreach (var json in new[] { "null", "0", "false", "\"\"", "{}", "[]", "\"x\"" })
        {
            var legacy = JsonNode.Parse("{\"offset\":" + json + "}")!["offset"] is not null;
            check(ConstraintText.HasValue(El("{\"offset\":" + json + "}"), "offset") == legacy, "constraint has-value matches legacy: " + json);
        }
        check(!ConstraintText.HasValue(El("{}"), "offset"), "constraint has-value missing false");

        check(ConstraintText.Object(El("{\"counts\":{\"a\":1}}"), "counts") is not null, "constraint object helper");
        check(ConstraintText.Object(El("{\"counts\":[]}"), "counts") is null, "constraint object helper non-object null");
        check(ConstraintText.ArrayCount(El("{\"a\":[\"x\",1,null]}"), "a") == 3, "constraint array count raw");
        check(ConstraintText.ArrayCount(El("{\"a\":{}}"), "a") == 0, "constraint array count non-array zero");
        var textItems = ConstraintText.ArrayText(El("{\"a\":[\"x\",1,null,{\"k\":2}]}"), "a");
        check(textItems.Count == 4 && textItems[0] == "x" && textItems[1] == "1" && textItems[2] == "" && textItems[3] == "{\"k\":2}", "constraint array text maps every item");
        check(ConstraintText.ArrayText(El("{\"a\":\"x\"}"), "a").Count == 0, "constraint array text non-array empty");
        check(ConstraintText.ObjectItems(El("{\"a\":[{\"k\":1},\"x\",null]}"), "a").Count == 1, "constraint object items skips non-objects");
        check(ConstraintText.ObjectItems(El("{\"a\":[{\"k\":1}]}"), "a")[0].GetProperty("k").GetInt32() == 1, "constraint object items keeps object");
        check(ConstraintText.ObjectItems(El("{\"a\":{}}"), "a").Count == 0, "constraint object items non-array empty");
    }

    private static void ListShape(Action<bool, string> check)
    {
        const string json = """
            {"count": 2, "list_digest": "ld",
             "invalid": [
               {"path": "constraint-packs/cp_a/1.0.0.json", "code": "NF-CPT-014", "message": "被改", "fix": "重存"},
               "junk", 7, null
             ],
             "packs": [
               {"id": "cp_a", "version": "1.0.0", "title": "包一", "rule_count": 3,
                "enabled_rule_count": "2", "pack_digest": "pd_a"},
               {"id": "cp_b", "version": 2, "title": null, "rule_count": 0},
               "junk", 5
             ]}
            """;
        var r = ConstraintViewParser.List(Resp(json));
        check(r is not null, "constraint list parsed");
        if (r is null) return;
        check(r.Count == "2" && r.ListDigest == "ld", "constraint list header fields");
        check(r.InvalidCount == 4, "constraint list invalid count includes non-object entries");
        check(r.Invalid.Count == 1, "constraint list invalid skips non-object entries");
        var inv = r.Invalid[0];
        check(inv.Path == "constraint-packs/cp_a/1.0.0.json" && inv.Code == "NF-CPT-014" && inv.Message == "被改" && inv.Fix == "重存", "constraint invalid fields");
        check(r.Packs.Count == 2, "constraint list packs skips non-object entries");
        var a = r.Packs[0];
        check(a.Id == "cp_a" && a.Version == "1.0.0" && a.Title == "包一" && a.RuleCount == "3" && a.EnabledRuleCount == "2" && a.PackDigest == "pd_a", "constraint pack summary fields");
        var b = r.Packs[1];
        check(b.Id == "cp_b" && b.Version == "2" && b.Title == "" && b.RuleCount == "0" && b.EnabledRuleCount == "" && b.PackDigest == "", "constraint pack summary text fallbacks");

        var bare = ConstraintViewParser.List(Resp("{}"));
        check(bare is not null && bare.Count == "" && bare.ListDigest == "" && bare.InvalidCount == 0 && bare.Invalid.Count == 0 && bare.Packs.Count == 0, "constraint list empty object");
        var nonArrays = ConstraintViewParser.List(Resp("{\"packs\":{},\"invalid\":\"x\"}"));
        check(nonArrays is not null && nonArrays.Packs.Count == 0 && nonArrays.Invalid.Count == 0 && nonArrays.InvalidCount == 0, "constraint list non-array fields empty");
        var wrongCase = ConstraintViewParser.List(Resp("{\"Count\": 9, \"PACKS\": [{\"id\": \"cp_x\"}]}"));
        check(wrongCase is not null && wrongCase.Count == "" && wrongCase.Packs.Count == 0, "constraint list property names case sensitive");
    }

    private static void PackShape(Action<bool, string> check)
    {
        const string json = """
            {"id": "cp_demo", "version": "1.0.0", "title": "演示包", "pack_digest": "pd_demo",
             "rules": [
               {"id": "r1", "kind": "required_terms", "level": "must", "enabled": true,
                "message": "必含甲", "fix": "补甲", "params": {"terms": ["甲", "乙"]}},
               {"id": "r2", "kind": "length", "level": "should", "enabled": "TRUE",
                "message": null, "fix": 7, "params": null},
               {"id": "r3", "enabled": "true", "params": "x"},
               {"id": "r4", "enabled": 1, "params": [1, 2]},
               "junk", 9, null
             ]}
            """;
        var r = ConstraintViewParser.Pack(Resp(json));
        check(r is not null, "constraint pack parsed");
        if (r is null) return;
        check(r.Id == "cp_demo" && r.Version == "1.0.0" && r.Title == "演示包" && r.PackDigest == "pd_demo", "constraint pack header fields");
        check(r.RuleCount == 7, "constraint pack rule count includes non-object entries");
        check(r.Rules.Count == 4, "constraint pack rules skips non-object entries");
        var r1 = r.Rules[0];
        check(r1.Id == "r1" && r1.Kind == "required_terms" && r1.Level == "must" && r1.Enabled && r1.Message == "必含甲" && r1.Fix == "补甲", "constraint rule fields");
        var legacyParams = JsonNode.Parse(json)!["rules"]![0]!["params"]!.ToJsonString();
        check(r1.ParamsJson == legacyParams, "constraint rule params compact json matches legacy");
        check(r.Rules[1].Enabled && r.Rules[1].Message == "" && r.Rules[1].Fix == "7" && r.Rules[1].ParamsJson == "{}", "constraint rule string-true enabled and null params fallback");
        check(r.Rules[2].Enabled && r.Rules[2].ParamsJson == "\"x\"", "constraint rule string params text");
        check(!r.Rules[3].Enabled && r.Rules[3].ParamsJson == "[1,2]", "constraint rule numeric enabled false and array params text");
        check(r.Rules[2].Message == "" && r.Rules[2].Fix == "" && r.Rules[3].Kind == "" && r.Rules[3].Level == "", "constraint rule missing fields empty");

        var bare = ConstraintViewParser.Pack(Resp("{}"));
        check(bare is not null && bare.Id == "" && bare.RuleCount == 0 && bare.Rules.Count == 0, "constraint pack empty object");
        var nonArray = ConstraintViewParser.Pack(Resp("{\"rules\":{\"id\":\"r\"}}"));
        check(nonArray is not null && nonArray.Rules.Count == 0 && nonArray.RuleCount == 0, "constraint pack non-array rules empty");
        var wrongCase = ConstraintViewParser.Pack(Resp("{\"ID\":\"x\",\"Rules\":[{\"id\":\"r\"}]}"));
        check(wrongCase is not null && wrongCase.Id == "" && wrongCase.Rules.Count == 0, "constraint pack property names case sensitive");
    }

    private static void ReportShape(Action<bool, string> check)
    {
        const string json = """
            {"passed": true, "truncated": false, "report_digest": "rd",
             "counts": {"violations": 2, "errors": 1, "warnings": 1, "rules_checked": "3", "rules_disabled": 0},
             "packs": [{"id": "cp_demo", "version": "1.0.0", "pack_digest": "pd", "rule_count": 3, "enabled_rule_count": 2}, "junk"],
             "rules": [
               {"rule_id": "r1", "level": "must", "kind": "required_terms", "status": "violated", "violations": 1},
               {"rule_id": "r2", "level": "should", "kind": "tone", "status": "disabled", "violations": 0, "disabled_by": "user"},
               "junk"
             ],
             "target": {"kind": "output", "digest": "td", "extra": 1},
             "disabled_rules": ["r2", 5, null, "r3"],
             "violations": [
               {"severity": "error", "code": "missing_term", "rule_id": "r1", "rule_kind": "required_terms",
                "level": "must", "pack_id": "cp_demo", "pack_version": "1.0.0", "path": "text", "offset": null,
                "line": null, "expected": "甲", "found": "", "message": "缺失", "fix": "补"},
               {"severity": "warning", "code": "forbidden_term", "rule_id": "r4", "rule_kind": "forbidden_terms",
                "level": "must_not", "pack_id": "cp_demo", "pack_version": "1.0.0", "path": "text", "offset": 5,
                "line": 1, "column": 6, "match": "哈哈", "context": "x哈哈y", "expected": "", "found": "哈哈",
                "message": "禁止词", "fix": "删"},
               "junk", 7
             ]}
            """;
        var r = ConstraintViewParser.Report(Resp(json));
        check(r is not null, "constraint report parsed");
        if (r is null) return;
        check(r.Passed && r.Truncated == "false" && r.ReportDigest == "rd", "constraint report header fields");
        check(r.Counts is not null && r.Counts.Violations == "2" && r.Counts.Errors == "1" && r.Counts.Warnings == "1" && r.Counts.RulesChecked == "3" && r.Counts.RulesDisabled == "0", "constraint report counts");
        check(r.Packs.Count == 1, "constraint report packs skip non-objects");
        var rp = r.Packs[0];
        check(rp.Id == "cp_demo" && rp.Version == "1.0.0" && rp.PackDigest == "pd" && rp.RuleCount == "3" && rp.EnabledRuleCount == "2", "constraint report pack fields");
        check(r.Rules.Count == 2, "constraint report rules skip non-objects");
        var rr = r.Rules[0];
        check(rr.RuleId == "r1" && rr.Level == "must" && rr.Kind == "required_terms" && rr.Status == "violated" && rr.Violations == "1" && rr.DisabledBy == "", "constraint report rule fields");
        check(r.Rules[1].Status == "disabled" && r.Rules[1].DisabledBy == "user", "constraint report disabled rule disabled_by");
        check(r.Target is not null && r.Target.Kind == "output" && r.Target.Digest == "td", "constraint report target");
        check(r.DisabledRules.Count == 4 && r.DisabledRules[0] == "r2" && r.DisabledRules[1] == "5" && r.DisabledRules[2] == "" && r.DisabledRules[3] == "r3", "constraint report disabled_rules maps every item via S");
        check(r.RawViolationCount == 4, "constraint report raw violation count includes non-object entries");
        check(r.Violations.Count == 2, "constraint report violations skip non-object entries");
        var v0 = r.Violations[0];
        check(!v0.HasOffset && v0.Severity == "error" && v0.Code == "missing_term" && v0.RuleId == "r1" && v0.RuleKind == "required_terms" && v0.Level == "must", "constraint violation header fields");
        check(v0.PackId == "cp_demo" && v0.PackVersion == "1.0.0" && v0.Path == "text" && v0.Expected == "甲" && v0.Found == "" && v0.Message == "缺失" && v0.Fix == "补", "constraint violation location-free fields");
        var v1 = r.Violations[1];
        check(v1.HasOffset && v1.Offset == "5" && v1.Line == "1" && v1.Column == "6" && v1.Match == "哈哈" && v1.Context == "x哈哈y" && v1.Found == "哈哈" && v1.Message == "禁止词" && v1.Fix == "删", "constraint violation located fields");
        check(v1.Severity == "warning" && v1.Code == "forbidden_term" && v1.RuleId == "r4" && v1.RuleKind == "forbidden_terms" && v1.Level == "must_not" && v1.Expected == "", "constraint violation second fields");

        var stringPassed = ConstraintViewParser.Report(Resp("{\"passed\":\"TRUE\"}"));
        check(stringPassed is not null && stringPassed.Passed, "constraint report passed string true (legacy Truth)");
        var numberPassed = ConstraintViewParser.Report(Resp("{\"passed\":1}"));
        check(numberPassed is not null && !numberPassed.Passed, "constraint report passed number false");
        var bare = ConstraintViewParser.Report(Resp("{}"));
        check(bare is not null && !bare.Passed && bare.Counts is null && bare.Target is null && bare.Truncated == "" && bare.ReportDigest == "" && bare.Packs.Count == 0 && bare.Rules.Count == 0 && bare.DisabledRules.Count == 0 && bare.Violations.Count == 0 && bare.RawViolationCount == 0, "constraint report empty object");
        var oddShapes = ConstraintViewParser.Report(Resp("{\"counts\":\"x\",\"target\":[],\"disabled_rules\":\"r1\",\"violations\":{},\"packs\":{},\"rules\":5}"));
        check(oddShapes is not null && oddShapes.Counts is null && oddShapes.Target is null && oddShapes.DisabledRules.Count == 0 && oddShapes.Violations.Count == 0 && oddShapes.RawViolationCount == 0 && oddShapes.Packs.Count == 0 && oddShapes.Rules.Count == 0, "constraint report odd shapes fall back");
        var zeroOffset = ConstraintViewParser.Report(Resp("{\"violations\":[{\"offset\":0,\"line\":1,\"column\":1}]}"));
        check(zeroOffset is not null && zeroOffset.Violations.Count == 1 && zeroOffset.Violations[0].HasOffset && zeroOffset.Violations[0].Offset == "0", "constraint violation offset zero counts as located");
    }

    private static void AttachShape(Action<bool, string> check)
    {
        const string json = """
            {"target_kind": "task", "previous_target_id": "st_old", "target_id": "st_new",
             "already": false, "changed": true,
             "attachment": {"id": "cp_demo", "version": "1.0.0", "digest": "ad", "disabled_rules": ["r2", 3, null]},
             "target_path": "tasks/x.json", "target_digest": "td", "receipt_digest": "rd"}
            """;
        var r = ConstraintViewParser.Attach(Resp(json));
        check(r is not null, "constraint attach parsed");
        if (r is null) return;
        check(r.TargetKind == "task" && r.PreviousTargetId == "st_old" && r.TargetId == "st_new", "constraint attach target fields");
        check(r.Already == "false" && r.Changed == "true", "constraint attach bools as legacy S text");
        check(r.TargetPath == "tasks/x.json" && r.TargetDigest == "td" && r.ReceiptDigest == "rd", "constraint attach digest/path fields");
        check(r.TargetId != r.PreviousTargetId, "constraint attach new task version detection");
        check(r.Attachment is not null, "constraint attach attachment parsed");
        if (r.Attachment is null) return;
        check(r.Attachment.Id == "cp_demo" && r.Attachment.Version == "1.0.0" && r.Attachment.Digest == "ad", "constraint attachment fields");
        check(r.Attachment.DisabledRules.Count == 3 && r.Attachment.DisabledRules[0] == "r2" && r.Attachment.DisabledRules[1] == "3" && r.Attachment.DisabledRules[2] == "", "constraint attachment disabled_rules maps every item via S");

        var same = ConstraintViewParser.Attach(Resp("{\"previous_target_id\":\"st_same\",\"target_id\":\"st_same\",\"already\":true}"));
        check(same is not null && same.TargetId == same.PreviousTargetId && same.Already == "true" && same.Changed == "", "constraint attach same version and empty changed");
        var bare = ConstraintViewParser.Attach(Resp("{}"));
        check(bare is not null && bare.TargetKind == "" && bare.PreviousTargetId == "" && bare.TargetId == "" && bare.Already == "" && bare.Changed == "" && bare.Attachment is null && bare.TargetPath == "" && bare.TargetDigest == "" && bare.ReceiptDigest == "", "constraint attach empty object");
        var nullAttachment = ConstraintViewParser.Attach(Resp("{\"attachment\":null,\"already\":false}"));
        check(nullAttachment is not null && nullAttachment.Attachment is null && nullAttachment.Already == "false", "constraint attach null attachment");
        var stringAttachment = ConstraintViewParser.Attach(Resp("{\"attachment\":\"x\"}"));
        check(stringAttachment is not null && stringAttachment.Attachment is null, "constraint attach non-object attachment null");
    }

    private static void ViewModelRules(Action<bool, string> check)
    {
        var vm = new ConstraintPageViewModel();
        check(vm.Packs.Count == 0 && vm.Rules.Count == 0 && vm.PackAt(0) is null && vm.RuleAt(0) is null, "constraint vm starts empty");
        var list = ConstraintViewParser.List(Resp("{\"packs\":[{\"id\":\"cp_a\"},{\"id\":\"cp_b\"}]}"));
        check(list is not null, "constraint vm list parsed");
        if (list is null) return;
        vm.ApplyList(list);
        check(vm.Packs.Count == 2 && vm.PackAt(0) is not null && vm.PackAt(0)!.Id == "cp_a" && vm.PackAt(1) is not null && vm.PackAt(1)!.Id == "cp_b", "constraint vm apply list");
        check(vm.PackAt(-1) is null && vm.PackAt(2) is null, "constraint vm pack at bounds null");
        check(vm.Rules.Count == 0, "constraint vm apply list keeps rules empty");

        var pack = ConstraintViewParser.Pack(Resp("{\"rules\":[{\"id\":\"r1\"},{\"id\":\"r2\"}]}"));
        check(pack is not null, "constraint vm pack parsed");
        if (pack is null) return;
        vm.ApplyPack(pack);
        check(vm.Rules.Count == 2 && vm.RuleAt(0) is not null && vm.RuleAt(0)!.Id == "r1" && vm.RuleAt(1) is not null && vm.RuleAt(1)!.Id == "r2", "constraint vm apply pack");
        check(vm.RuleAt(-1) is null && vm.RuleAt(2) is null, "constraint vm rule at bounds null");
        check(vm.Packs.Count == 2, "constraint vm apply pack keeps packs");

        var second = ConstraintViewParser.List(Resp("{}"));
        check(second is not null, "constraint vm second list parsed");
        if (second is null) return;
        vm.ApplyList(second);
        check(vm.Packs.Count == 0 && vm.Rules.Count == 2, "constraint vm apply list replaces packs only");
        var emptyPack = ConstraintViewParser.Pack(Resp("{}"));
        check(emptyPack is not null, "constraint vm empty pack parsed");
        if (emptyPack is null) return;
        vm.ApplyPack(emptyPack);
        check(vm.Rules.Count == 0 && vm.Packs.Count == 0, "constraint vm apply pack replaces rules incl empty");
    }

    private static void BoundaryShape(Action<bool, string> check)
    {
        foreach (var raw in new[] { "[]", "\"text\"", "1", "true", "null" })
        {
            check(ConstraintViewParser.List(Resp(raw)) is null, "constraint list non-object result null: " + raw);
            check(ConstraintViewParser.Pack(Resp(raw)) is null, "constraint pack non-object result null: " + raw);
            check(ConstraintViewParser.Report(Resp(raw)) is null, "constraint report non-object result null: " + raw);
            check(ConstraintViewParser.Attach(Resp(raw)) is null, "constraint attach non-object result null: " + raw);
            check(ConstraintText.Root(Resp(raw)) is null, "constraint root non-object null: " + raw);
        }
        check(ConstraintViewParser.List(ErrorResp()) is null, "constraint list error envelope null");
        check(ConstraintViewParser.Pack(ErrorResp()) is null, "constraint pack error envelope null");
        check(ConstraintViewParser.Report(ErrorResp()) is null, "constraint report error envelope null");
        check(ConstraintViewParser.Attach(ErrorResp()) is null, "constraint attach error envelope null");
        check(ConstraintText.Root(ErrorResp()) is null, "constraint root error envelope null");
        check(ConstraintViewParser.List(new CoreResponse(true, 0, null, null)) is null, "constraint list null result null");
        var root = ConstraintText.Root(Resp("{\"a\":1}"));
        check(root is not null && root.Value.ValueKind == JsonValueKind.Object, "constraint root object element");
    }
}
