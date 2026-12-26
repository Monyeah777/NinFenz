using System.Text.Json.Nodes;
using NFStudio.App.Core.Domain.Reflow;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>A-02：ReflowPage typed view / 边界解析 / decide 请求构造 / 旧文案逐字单测（不依赖 core/UI）。</summary>
internal static class ReflowViewTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            CoreUxTextTestCatalog.InstallZh();
            DraftParsing(check);
            CheckParsing(check);
            ApplyParsing(check);
            DecisionSlot(check);
            DecisionSelectorAndOtherRoles(check);
            DecisionRule(check);
            DecisionErrors(check);
        }
        catch (Exception ex)
        {
            check(false, "ReflowViewTests crashed: " + ex.Message);
        }
    }

    private static CoreResponse Resp(string resultJson) =>
        CoreResponse.Parse("{\"ok\":true,\"exit\":0,\"result\":" + resultJson + "}");

    private static string J(string? text) => text ?? "";

    private static void DraftParsing(Action<bool, string> check)
    {
        var draft = ReflowViewParser.Draft(Resp("""
        {"schema":"nf-recipe-reflow/1","id":"rfl_0123456789abcdef","state":"draft","reflow_digest":"digest-v1",
         "source":{"order_ref":{"order_id":"po_demo-1","revision":2},"run_ref":{"run_dir":"runs/r-abc"},"document_id":"doc-abc",
          "blocks":[
           {"block_id":"b1","block_type":"heading","block_hash":"h1","text":"短文本","text_digest":"td1","anchor":{"start":0,"end":3}},
           {"block_id":"b2","block_type":"paragraph","block_hash":"h2","text":"012345678901234567890123456789012345","text_digest":"td2","anchor":null}
          ]},
         "decisions":[
          {"id":"map-01","role":"slot","selector":{"kind":"block","block_id":"b1"},"slot":{"slot_id":"SLT-01","name":"标题"}},
          {"id":"map-02","role":"asset","selector":{"kind":"block","block_id":"b2"},"asset":{"id":"a_demo"}},
          {"id":"map-03","role":"rule","selector":{"kind":"block","block_id":"b1"},"rule":{"landing":"slot_constraint","applies_to":"SLT-01"}},
          {"id":"map-04","role":"omit","selector":{"kind":"block","block_id":"b2"},"reason":"重复"}
         ],
         "replay":{"compare_rule":"exact_bytes","expected_digest":"exp","actual_digest":null,"matched":false}}
        """));
        check(draft is not null && draft.Id == "rfl_0123456789abcdef" && draft.State == "draft", "draft typed parsed");
        check(draft?.Source?.OrderRef is { OrderId: "po_demo-1", Revision: 2 }, "draft order_ref typed");
        check(draft?.Source?.Blocks is { Count: 2 } && draft.Source.Blocks[0].Anchor is { Start: 0, End: 3 }, "draft blocks typed");
        check(draft?.Decisions is { Count: 4 } && draft.Decisions[0].Slot?.SlotId == "SLT-01", "draft decisions typed");
        if (draft is null) return;

        check(ReflowText.DigestLine(draft) ==
            "reflow_id=rfl_0123456789abcdef · state=draft · reflow_digest=digest-v1 · replay.matched=false",
            "digest line old text");
        check(ReflowText.BlockLine(draft.Source!.Blocks![0]) == "b1 · heading · @0..3 · 短文本", "block line anchored old text");
        check(ReflowText.BlockLine(draft.Source.Blocks[1]) ==
            "b2 · paragraph · 未锚定 · 01234567890123456789012345678901…", "block line unanchored truncated old text");
        check(ReflowText.DecisionLine(draft.Decisions![0]) == "map-01 · slot · block=b1 SLT-01=标题", "slot decision line old text");
        check(ReflowText.DecisionLine(draft.Decisions[1]) == "map-02 · asset · block=b2 a_demo", "asset decision line old text");
        check(ReflowText.DecisionLine(draft.Decisions[2]) == "map-03 · rule · block=b1 slot_constraint applies_to=SLT-01", "rule decision line old text");
        check(ReflowText.DecisionLine(draft.Decisions[3]) == "map-04 · omit · block=b2 reason=重复", "omit decision line old text");
        check(ReflowText.BlockDetail(draft.Source.Blocks[0]) ==
            "选中 b1 [heading] block_hash=h1 text_digest=td1 · text=短文本", "block detail old text");
        check(ReflowText.SourceAddress(draft.Source, draft.Source.Blocks[0]) ==
            "来源地址（V6-07）：nf://order/po_demo-1@2 · nf://order/po_demo-1@2/run/r-abc · nf://document/doc-abc/block/b1",
            "source address old text");
        check(ReflowText.StartStatus(draft, draft.Source.Blocks.Count) ==
            "已打开回槽草案（state=draft）· 源块 2 个 · 逐块定角色，每块恰好一次决定", "start status old text");
        check(ReflowText.StartStatus(null, 0) ==
            "已打开回槽草案（state=）· 源块 0 个 · 逐块定角色，每块恰好一次决定", "start status null draft old text");

        check(ReflowText.ArrayText(null) == "[]" && ReflowText.ArrayText(new List<string>()) == "[]", "array text empty");
        check(ReflowText.Bool(null) == "" && ReflowText.Bool(true) == "true" && ReflowText.Number(null) == "", "scalar text helpers");
        check(ReflowViewParser.Draft(Resp("[]")) is null, "draft non-object falls back");
        check(ReflowViewParser.Draft(new CoreResponse(true, 0, null, null)) is null, "draft null result falls back");
    }

    private static void CheckParsing(Action<bool, string> check)
    {
        var view = ReflowViewParser.Check(Resp("""
        {"report":{"schema":"nf-recipe-reflow-check/1","reflow_id":"rfl_x","reflow_digest":"digest-v2","state":"verified","ok":true,
          "verdict":"verified","issues":[{"code":"NF-RFL-007","path":"decisions[0]","message":"m","fix":"f"}],
          "coverage":{"total_blocks":2,"covered":2,"missing":[],"duplicate":[],"overlap":["b2"]},
          "replay":{"compare_rule":"exact_bytes","expected_digest":"exp","actual_digest":"act","matched":true,"inputs":{}}},
         "reflow":{"id":"rfl_x","state":"verified","reflow_digest":"digest-v2","source":{"blocks":[]},"decisions":[]}}
        """));
        check(view is not null && view.Report is not null && view.Reflow is not null, "check typed parsed");
        if (view?.Report is null) { check(false, "check report parsed"); return; }
        var report = view.Report;
        check(report.Ok == true && report.Verdict == "verified" && report.Coverage?.Covered == 2, "check report typed fields");
        check(ReflowText.CheckStatus(report) ==
            "verdict=verified · ok=true · state=verified · reflow_digest=digest-v2", "check status old text");
        check(ReflowText.ReplayLine(report.Replay) ==
            "回放 compare_rule=exact_bytes matched=true · expected=exp · actual=act", "replay line old text");
        check(ReflowText.CoverageLine(report.Coverage) == "覆盖 2/2 · missing=[] · overlap=[\"b2\"]", "coverage line old text");
        check(report.Issues is { Count: 1 } && ReflowText.IssueLine(report.Issues[0]) ==
            "NF-RFL-007 · decisions[0] · m · fix: f", "issue line old text");
        check(ReflowText.CoverageLine(null) == "覆盖 / · missing=[] · overlap=[]", "coverage line null old text");
        check(ReflowText.ReplayLine(null) == "回放 compare_rule= matched= · expected= · actual=", "replay line null old text");

        var empty = ReflowViewParser.Check(Resp("{\"report\":null,\"reflow\":null}"));
        check(empty is not null && empty.Report is null && empty.Reflow is null, "check null members stay typed null");
        check(ReflowViewParser.Check(Resp("{\"report\":{\"ok\":\"notbool\"}}")) is null, "check wrong shape falls back");
    }

    private static void ApplyParsing(Action<bool, string> check)
    {
        var apply = ReflowViewParser.Apply(Resp("""
        {"applied":true,"already_applied":false,"reflow_id":"rfl_x","reflow_digest":"digest-v3",
         "recipe":{"id":"rcp-rfl-1","path":"recipes/rcp.json","digest":"rd"},
         "spec":{"id":"rfl-spec-1","path":"specs/s.json","digest":"sd"},
         "template":{"id":"tpl-rfl-1","path":"templates/t.json","digest":"td","tree":"treehash"},
         "assets":[{"id":"a_1","kind":"text","digest":"ad","path":"assets/a_1.json"}],
         "rules":[{"id":"A-01","severity":"error","description":"规则一"}],
         "reflow":{"id":"rfl_x","state":"applied","reflow_digest":"digest-v3"}}
        """));
        check(apply is not null && apply.AlreadyApplied == false && apply.Reflow?.State == "applied", "apply typed parsed");
        if (apply is null) return;
        check(ReflowText.ApplyStatus(apply) ==
            "已入库新做法：recipe=rcp-rfl-1 · template=tpl-rfl-1 · spec=rfl-spec-1 · reflow_digest=digest-v3 · already_applied=false",
            "apply status old text");
        check(ReflowText.AppliedRecipeLine(apply) == "recipe recipes/rcp.json · rd", "applied recipe line old text");
        check(ReflowText.AppliedSpecLine(apply) == "spec specs/s.json · sd", "applied spec line old text");
        check(ReflowText.AppliedTemplateLine(apply) == "template templates/t.json · tree=treehash", "applied template line old text");
        check(apply.Assets is { Count: 1 } && ReflowText.AppliedAssetLine(apply.Assets[0]) ==
            "asset a_1 · text · ad · assets/a_1.json", "applied asset line old text");
        check(apply.Rules is { Count: 1 } && ReflowText.AppliedRuleLine(apply.Rules[0]) ==
            "rule A-01 · error · 规则一", "applied rule line old text");
        check(ReflowText.NextCommandLine(apply) == "下一单：recipe start rcp-rfl-1 --spec specs/s.json", "next command old text");

        var none = new ReflowApplyView();
        check(ReflowText.ApplyStatus(none) ==
            "已入库新做法：recipe= · template= · spec= · reflow_digest= · already_applied=", "apply status null old text");
        check(ReflowText.AppliedRecipeLine(none) == "recipe  · " && ReflowText.NextCommandLine(none) == "下一单：recipe start  --spec ",
            "applied null lines old text");
        check(ReflowViewParser.Apply(Resp("[]")) is null, "apply non-object falls back");
    }

    private static ReflowDecisionForm SlotForm(
        string? name = " 标题 ", string? kind = "text", bool required = true, string? slotId = " SLT-01 ",
        string? example = " 例 ", string? constraints = null, string? blockId = "b1") =>
        new("slot", blockId, null, null, name, kind, required, slotId, example, constraints,
            null, null, null, null, null, null, null, null, null, null);

    private static void DecisionSlot(Action<bool, string> check)
    {
        var built = ReflowDecisionBuilder.Build(SlotForm(constraints: " [{\"op\":\"non_empty\"}] "));
        check(built.Error is null && built.Decision is not null, "slot decision builds");
        if (built.Decision is null) { check(false, "slot decision built"); return; }
        var doc = built.Decision.Document;
        var slot = doc["slot"] as JsonObject;
        check((string?)doc["role"] == "slot" && (string?)doc["selector"]?["kind"] == "block" && (string?)doc["selector"]?["block_id"] == "b1",
            "slot decision role/selector");
        check(slot is not null && (string?)slot["name"] == "标题" && (string?)slot["kind"] == "text" && (bool?)slot["required"] == true,
            "slot decision trimmed name/kind/required");
        check(slot is not null && (string?)slot["slot_id"] == "SLT-01" && (string?)slot["example"] == "例", "slot decision optional trimmed fields");
        check(slot?["constraints"] is JsonArray cs && cs.Count == 1 && (string?)cs[0]?["op"] == "non_empty", "slot constraints parsed json");

        var minimal = ReflowDecisionBuilder.Build(SlotForm(slotId: " ", example: "", kind: null, required: false, constraints: " "));
        var minSlot = minimal.Decision is null ? null : minimal.Decision.Document["slot"] as JsonObject;
        check(minSlot is not null && (string?)minSlot["kind"] == "text" && (bool?)minSlot["required"] == false, "slot kind default + required false");
        check(minSlot is not null && !minSlot.ContainsKey("slot_id") && !minSlot.ContainsKey("example") && !minSlot.ContainsKey("constraints"),
            "slot empty optional fields omitted");

        var nullConstraints = ReflowDecisionBuilder.Build(SlotForm(constraints: "null"));
        var nullSlot = nullConstraints.Decision is null ? null : nullConstraints.Decision.Document["slot"] as JsonObject;
        check(nullSlot is not null && nullSlot.ContainsKey("constraints") && nullSlot["constraints"] is null, "slot json null constraints kept");
    }

    private static void DecisionSelectorAndOtherRoles(Action<bool, string> check)
    {
        var range = ReflowDecisionBuilder.Build(SlotForm() with { RangeStartText = " 0 ", RangeEndText = " 3 " });
        check(range.Decision is not null && (string?)range.Decision.Document["selector"]?["kind"] == "range" &&
            (int?)range.Decision.Document["selector"]?["start"] == 0 && (int?)range.Decision.Document["selector"]?["end"] == 3,
            "range selector int start/end");
        check((string?)range.Decision?.Document["selector"]?["block_id"] == "b1", "range selector block id");

        var asset = ReflowDecisionBuilder.Build(new ReflowDecisionForm("asset", "b2", null, null,
            null, null, false, null, null, null, null, " 名 ", null, "src", null, null, null, null, null, null));
        var assetDoc = asset.Decision?.Document["asset"] as JsonObject;
        check(assetDoc is not null && (string?)assetDoc["kind"] == "text" && (string?)assetDoc["name"] == "名" &&
            (string?)assetDoc["license"] == "" && (string?)assetDoc["source_label"] == "src", "asset decision shape");

        var omit = ReflowDecisionBuilder.Build(new ReflowDecisionForm("omit", "b2", null, null,
            null, null, false, null, null, null, null, null, null, null, null, null, null, null, null, "  重复 "));
        check((string?)omit.Decision?.Document["reason"] == "重复", "omit reason trimmed");
        check(omit.Decision?.Document.Count == 3, "omit decision keeps role/selector/reason");

        var fixedRole = ReflowDecisionBuilder.Build(new ReflowDecisionForm("fixed", "b1", null, null,
            null, null, false, null, null, null, null, null, null, null, null, null, null, null, null, null));
        check(fixedRole.Decision?.Document.Count == 2 && (string?)fixedRole.Decision.Document["role"] == "fixed", "fixed decision role/selector only");
    }

    private static ReflowDecisionForm RuleForm(string? landing = "slot_constraint", string? applies = " SLT-01 ",
        string? severity = "error", string? op = "non_empty", string? value = "") =>
        new("rule", "b1", null, null, null, null, false, null, null, null,
            null, null, null, null, landing, applies, severity, op, value, null);

    private static void DecisionRule(Action<bool, string> check)
    {
        var nonEmpty = ReflowDecisionBuilder.Build(RuleForm(value: "ignored"));
        var r1 = nonEmpty.Decision?.Document["rule"] as JsonObject;
        check(r1 is not null && (string?)r1["landing"] == "slot_constraint" && (string?)r1["applies_to"] == "SLT-01" &&
            (string?)r1["severity"] == "error", "rule decision landing/applies/severity");
        check(r1?["constraint"] is JsonObject c1 && (string?)c1["op"] == "non_empty" && !c1.ContainsKey("value"), "rule non_empty constraint");

        var numeric = ReflowDecisionBuilder.Build(RuleForm(severity: "warn", op: "min_chars", value: " 5 "));
        check(numeric.Decision?.Document["rule"]?["constraint"] is JsonObject c2 && (string?)c2["op"] == "min_chars" && (int?)c2["value"] == 5,
            "rule numeric constraint value");

        var pattern = ReflowDecisionBuilder.Build(RuleForm(op: "pattern", value: " ^a+$ "));
        check(pattern.Decision?.Document["rule"]?["constraint"] is JsonObject c3 && (string?)c3["op"] == "pattern" && (string?)c3["value"] == "^a+$",
            "rule string constraint value");

        var emptyValue = ReflowDecisionBuilder.Build(RuleForm(op: "min_chars", value: "   "));
        check(emptyValue.Decision?.Document["rule"]?["constraint"] is null, "rule non-non_empty empty value omits constraint");
        check(emptyValue.Decision?.Document["rule"] is JsonObject r4 && !r4.ContainsKey("constraint"), "rule constraint key omitted");

        var defaults = ReflowDecisionBuilder.Build(new ReflowDecisionForm("rule", "b1", null, null,
            null, null, false, null, null, null, null, null, null, null, null, null, null, null, null, null));
        var r5 = defaults.Decision?.Document["rule"] as JsonObject;
        check(r5 is not null && (string?)r5["landing"] == "slot_constraint" && (string?)r5["severity"] == "error" &&
            (string?)r5["constraint"]?["op"] == "non_empty", "rule defaults old builder");
    }

    private static void DecisionErrors(Action<bool, string> check)
    {
        var badStart = ReflowDecisionBuilder.Build(SlotForm() with { RangeStartText = "0", RangeEndText = "x" });
        check(badStart.Decision is null && badStart.Error == "范围选区需要同时给整数 start/end（UTF-16）", "range parse error old text");
        var missingEnd = ReflowDecisionBuilder.Build(SlotForm() with { RangeStartText = "0", RangeEndText = "" });
        check(missingEnd.Decision is null && missingEnd.Error == "范围选区需要同时给整数 start/end（UTF-16）", "range missing end error old text");

        var badJson = ReflowDecisionBuilder.Build(SlotForm(constraints: "{bad"));
        check(badJson.Decision is null && badJson.Error is not null && badJson.Error.StartsWith("constraints 不是合法 JSON："),
            "constraints invalid json old text");
        var both = ReflowDecisionBuilder.Build(SlotForm(constraints: "{bad") with { RangeStartText = "x", RangeEndText = "1" });
        check(both.Error == "范围选区需要同时给整数 start/end（UTF-16）", "range error before constraints error");
    }
}
