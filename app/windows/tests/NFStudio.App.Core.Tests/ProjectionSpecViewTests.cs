using System.Text.Json;
using System.Text.Json.Nodes;
using NFStudio.App.Core.Domain.ProjectionSpec;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>A-02：ProjectionSpecPage typed view / parser / 文本输入与请求边界 / 文案 / ViewModel 单测（不依赖 core/UI）。</summary>
internal static class ProjectionSpecViewTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            CoreUxTextTestCatalog.InstallZh();
            ListingViews(check);
            DetailViews(check);
            ValidationViews(check);
            PreviewViews(check);
            ApplyViews(check);
            BoolAndShapeSemantics(check);
            InputParsing(check);
            TextHelpers(check);
            ViewModelState(check);
        }
        catch (Exception ex)
        {
            check(false, "ProjectionSpecViewTests crashed: " + ex.Message);
        }
    }

    private static CoreResponse Resp(string resultJson) =>
        CoreResponse.Parse("{\"ok\":true,\"exit\":0,\"result\":" + resultJson + "}");

    private static void Eq(Action<bool, string> check, string actual, string expected, string label) =>
        check(actual == expected, label + (actual == expected ? "" : " | actual=" + actual.Replace("\n", "\\n")));

    private const string ListingJson = """
        {
          "schema":"nf-projection-spec-list/1",
          "count":4,
          "invalid_count":1,
          "specs":[
            {"id":"spec_core_three","version":"1.0.0","title":"三形态核心投影","valid":true,"rules_count":5,"spec_digest":"abcdef0123456789abcdef0123456789","source":{"kind":"builtin","path":"builtin/projection-specs/spec_core_three.json"}},
            "skip",
            null,
            {"id":"spec_longform_compact","version":2,"title":null,"valid":false,"rules_count":3,"spec_digest":"short","source":{"kind":"project","path":"projection-specs/x.json","extra":1}},
            {"id":"spec_bad_valid","valid":"true","source":"not-object"},
            {"id":"spec_odd","rules_count":{"a":1},"valid":1,"source":{"kind":null,"path":7}}
          ],
          "invalid":[
            {"id":"spec_broken","code":"NF-PSPEC-019","message":"坏 JSON","fix":"修正 JSON"},
            "skip",
            null,
            {"id":"spec_mismatch"}
          ]
        }
        """;

    private const string DetailJson = """
        {
          "spec_id":"spec_core_three",
          "spec_version":"1.0.0",
          "spec_digest":"digest-0123456789abcdef-XYZ",
          "declared_spec_digest":"declared-0123456789abcdef-XYZ",
          "valid":true,
          "spec":{
            "schema":"nf-projection-spec/1",
            "id":"spec_core_three",
            "version":"1.0.0",
            "title":"三形态「核心」投影",
            "rules":[{"id":"r_long","template":"{statement}","order":"source_order"}],
            "index_base":1
          },
          "issues":[
            {"code":"NF-PSPEC-001","path":"$.rules[0]","message":"坏规则","fix":"修正规则"},
            "skip",
            null,
            {"code":"NF-PSPEC-002"}
          ]
        }
        """;

    private const string ValidationJson = """
        {
          "spec_id":"spec_core_three",
          "spec_version":"1.0.0",
          "spec_digest":"digest-0123456789abcdef-XYZ",
          "declared_spec_digest":"decl",
          "rules_count":5,
          "index_base":0,
          "valid":false,
          "error_count":2,
          "issues":[
            {"code":"NF-PSPEC-004","path":"$.rules[0].form_id","message":"未知 form","fix":"先注册或换 form"},
            "skip",
            null
          ]
        }
        """;

    private const string PreviewJson = """
        {
          "schema":"nf-projection-spec-preview/1",
          "spec_digest":"spec-digest-0123456789abcdef",
          "graph_id":"proj_v635preview01",
          "graph_digest":"graph-digest-0123456789abcdef",
          "preview_digest":"preview-digest-0123456789",
          "placement_count":2,
          "writes":0,
          "valid":true,
          "error_count":0,
          "issues":[],
          "placements":[
            {"id":"pl_r_long_1","form":"longform","unit_id":"body","path":"body.paragraph[1]","rendered":"采用批处理后，单件处理成本下降 32%。","render_digest":"rdig-longer-than-16","rule_id":"r_long","template":"{statement}"},
            "skip",
            null,
            {"id":"pl_r_card_1","form":"cards","unit_id":"cards","path":"cards[1].line","rendered":"成本结论：采用批处理后，单件处理成本下降 32%。","render_digest":"rdig-bbbb","rule_id":"r_card","template":"{title}：{statement}"}
          ],
          "warnings":["not-read"]
        }
        """;

    private const string ApplyJson = """
        {
          "schema":"nf-projection-spec-apply/1",
          "ok":true,
          "action":"apply",
          "already":false,
          "graph_id":"proj_apply_01",
          "projection_digest":"proj-digest-0123456789abcdef-ABCD",
          "graph_digest":"graph-digest-0123456789abcdef",
          "preview_digest":"preview-digest-0123456789",
          "spec_digest":"spec-digest-0123456789abcdef",
          "path":"projections/proj_apply_01.json",
          "placement_count":1,
          "graph":{
            "schema":"nf-projection-graph/1",
            "id":"proj_apply_01",
            "placements":[
              {"id":"pl_r_long_1","form":"longform","unit_id":"body","path":"body.paragraph[1]","rendered":"文本","render_digest":"rdig","rule_id":"r_long","template":"{statement}"},
              "skip"
            ]
          },
          "operation":{"action":"create"}
        }
        """;

    private static void ListingViews(Action<bool, string> check)
    {
        var list = ProjectionSpecViewParser.Listing(Resp(ListingJson));
        check(list is not null, "spec listing parsed");
        if (list is null) return;
        Eq(check, list.Count, "4", "listing count text");
        Eq(check, list.InvalidCount, "1", "listing invalid_count text");
        check(list.Specs.Count == 4 && list.Invalid.Count == 2, "listing keeps only object entries in specs/invalid");

        var s0 = list.Specs[0];
        check(s0.Id == "spec_core_three" && s0.Version == "1.0.0" && s0.Title == "三形态核心投影" &&
              s0.Valid && s0.RulesCount == "5" && s0.SpecDigest == "abcdef0123456789abcdef0123456789" &&
              s0.Source.Kind == "builtin" && s0.Source.Path == "builtin/projection-specs/spec_core_three.json",
            "listing first spec fields");
        Eq(check, ProjectionSpecPageText.SpecLine(s0),
            "spec_core_three@1.0.0 · 三形态核心投影 · valid=true · rules=5 · digest=abcdef0123456789… · source=builtin:builtin/projection-specs/spec_core_three.json",
            "spec line full fields");
        check(list.Specs[1].Id == "spec_longform_compact" && list.Specs[1].Version == "2" &&
              list.Specs[1].Title == "" && !list.Specs[1].Valid && list.Specs[1].RulesCount == "3" &&
              list.Specs[1].Source.Kind == "project" && list.Specs[1].Source.Path == "projection-specs/x.json",
            "listing number/null source fields S semantics");
        Eq(check, ProjectionSpecPageText.SpecLine(list.Specs[1]),
            "spec_longform_compact@2 ·  · valid=false · rules=3 · digest=short · source=project:projection-specs/x.json",
            "spec line empty title and short digest");
        check(list.Specs[2].Id == "spec_bad_valid" && !list.Specs[2].Valid &&
              list.Specs[2].Source.Kind == "" && list.Specs[2].Source.Path == "" && list.Specs[2].RulesCount == "",
            "listing string true and non-object source defaults");
        check(list.Specs[3].Valid == false && list.Specs[3].RulesCount == "{\"a\":1}" &&
              list.Specs[3].Source.Kind == "" && list.Specs[3].Source.Path == "7",
            "listing numbered boolean and object text fields");

        var iv0 = list.Invalid[0];
        check(iv0.Id == "spec_broken" && iv0.Code == "NF-PSPEC-019" && iv0.Message == "坏 JSON" && iv0.Fix == "修正 JSON",
            "listing invalid first fields");
        Eq(check, ProjectionSpecPageText.InvalidLine(iv0),
            "INVALID spec_broken [NF-PSPEC-019] 坏 JSON → 修：修正 JSON", "invalid line text");
        check(list.Invalid[1].Id == "spec_mismatch" && list.Invalid[1].Code == "" &&
              list.Invalid[1].Message == "" && list.Invalid[1].Fix == "", "listing invalid missing fields default empty");
        Eq(check, ProjectionSpecPageText.ListStatus(list),
            "投影声明列表已刷新：specs=4 · invalid=1（只读，未写盘）", "listing status text");
    }

    private static void DetailViews(Action<bool, string> check)
    {
        var response = Resp(DetailJson);
        var d = ProjectionSpecViewParser.Detail(response);
        check(d is not null, "detail parsed");
        if (d is null) return;
        var legacySpec = (response.Result as JsonObject)?["spec"]?.ToJsonString() ?? "";
        check(legacySpec.Length > 0, "legacy spec text available for comparison");
        Eq(check, d.SpecText, legacySpec, "detail spec text equals legacy compact JSON text");
        check(d.SpecId == "spec_core_three" && d.SpecVersion == "1.0.0" &&
              d.SpecDigest == "digest-0123456789abcdef-XYZ" &&
              d.DeclaredSpecDigest == "declared-0123456789abcdef-XYZ" && d.Valid,
            "detail summary fields");
        check(d.Issues.Count == 2, "detail issues keep object entries only");
        check(d.Issues[0].Code == "NF-PSPEC-001" && d.Issues[0].Path == "$.rules[0]" &&
              d.Issues[0].Message == "坏规则" && d.Issues[0].Fix == "修正规则", "detail issue fields");
        Eq(check, ProjectionSpecPageText.IssueLine(d.Issues[0]),
            "[NF-PSPEC-001] path=$.rules[0] · 坏规则 → 修：修正规则", "issue line text");
        check(d.Issues[1].Code == "NF-PSPEC-002" && d.Issues[1].Path == "" &&
              d.Issues[1].Message == "" && d.Issues[1].Fix == "", "detail issue missing fields default empty");
        Eq(check, ProjectionSpecPageText.DetailDigest(d),
            "spec_id=spec_core_three · spec_version=1.0.0 · spec_digest=digest-0123456789abcdef-XYZ · declared=declared-0123456…",
            "detail digest text");
        Eq(check, ProjectionSpecPageText.LoadedStatus("spec_core_three", d),
            "已加载声明 spec_core_three（valid=true；只读）", "detail loaded status text");
    }

    private static void ValidationViews(Action<bool, string> check)
    {
        var v = ProjectionSpecViewParser.Validation(Resp(ValidationJson));
        check(v is not null, "validation parsed");
        if (v is null) return;
        check(v.SpecId == "spec_core_three" && v.SpecVersion == "1.0.0" &&
              v.SpecDigest == "digest-0123456789abcdef-XYZ" && v.DeclaredSpecDigest == "decl" &&
              v.RulesCount == "5" && v.IndexBase == "0" && !v.Valid && v.ErrorCount == "2" && v.Issues.Count == 1,
            "validation fields and object issues");
        Eq(check, ProjectionSpecPageText.ValidationDigest(v),
            "spec_id=spec_core_three · spec_version=1.0.0 · spec_digest=digest-0123456789abcdef-XYZ · declared=decl · rules=5 · index_base=0",
            "validation digest text");
        Eq(check, ProjectionSpecPageText.ValidationStatus(v),
            "声明不合法：issues=2（未写盘，见问题列表）", "validation invalid status text");

        var ok = ProjectionSpecViewParser.Validation(Resp(
            "{\"spec_id\":\"spec_x\",\"valid\":true,\"rules_count\":7,\"index_base\":1,\"error_count\":0}"));
        check(ok is not null && ok.Valid && ok.ErrorCount == "0" && ok.RulesCount == "7" && ok.IndexBase == "1",
            "validation valid fields");
        if (ok is not null) Eq(check, ProjectionSpecPageText.ValidationStatus(ok), "声明合法（未写盘）", "validation legal status text");
    }

    private static void PreviewViews(Action<bool, string> check)
    {
        var p = ProjectionSpecViewParser.Preview(Resp(PreviewJson));
        check(p is not null, "preview parsed");
        if (p is null) return;
        check(p.SpecDigest == "spec-digest-0123456789abcdef" && p.GraphId == "proj_v635preview01" &&
              p.GraphDigest == "graph-digest-0123456789abcdef" && p.PreviewDigest == "preview-digest-0123456789" &&
              p.PlacementCount == "2" && p.Writes == "0" && p.Valid && p.ErrorCount == "0" && p.Issues.Count == 0,
            "preview summary fields");
        check(p.Placements.Count == 2, "preview placements keep object entries only");
        var p0 = p.Placements[0];
        check(p0.Id == "pl_r_long_1" && p0.Form == "longform" && p0.UnitId == "body" &&
              p0.Path == "body.paragraph[1]" && p0.Rendered == "采用批处理后，单件处理成本下降 32%。" &&
              p0.RenderDigest == "rdig-longer-than-16" && p0.RuleId == "r_long" && p0.Template == "{statement}",
            "preview placement fields");
        Eq(check, ProjectionSpecPageText.PlacementLine(p0),
            "pl_r_long_1 · longform/body · body.paragraph[1] → 采用批处理后，单件处理成本下降 32%。 · render_digest=rdig-longer-than… · rule=r_long · template={statement}",
            "placement line long digest");
        var p1 = p.Placements[1];
        check(p1.Id == "pl_r_card_1" && p1.Form == "cards" && p1.UnitId == "cards" &&
              p1.Rendered.StartsWith("成本结论：") && p1.Template == "{title}：{statement}",
            "preview second placement fields");
        Eq(check, ProjectionSpecPageText.PlacementLine(p1),
            "pl_r_card_1 · cards/cards · cards[1].line → 成本结论：采用批处理后，单件处理成本下降 32%。 · render_digest=rdig-bbbb · rule=r_card · template={title}：{statement}",
            "placement line short digest");
        Eq(check, ProjectionSpecPageText.PreviewDigest(p),
            "spec_digest=spec-digest-0123456789abcdef · graph_id=proj_v635preview01 · graph_digest=graph-digest-0123456789abcdef · preview_digest=preview-digest-0123456789 · placements=2 · writes=0",
            "preview digest text");
        Eq(check, ProjectionSpecPageText.PreviewStatus(p),
            "预览通过：将生成 2 个放置（只读零写盘；确认后点应用）", "preview ok status text");

        var bad = ProjectionSpecViewParser.Preview(Resp(
            "{\"valid\":false,\"error_count\":3,\"placement_count\":0,\"writes\":0,\"issues\":[{\"code\":\"NF-PSPEC-004\",\"path\":\"$.rules[0].form_id\",\"message\":\"未知 form\",\"fix\":\"修\"}]}"));
        check(bad is not null && !bad.Valid && bad.ErrorCount == "3" && bad.Issues.Count == 1 && bad.Placements.Count == 0,
            "preview invalid fields");
        if (bad is not null)
            Eq(check, ProjectionSpecPageText.PreviewStatus(bad),
                "预览不通过：issues=3（只读零写盘；见问题列表）", "preview invalid status text");
    }

    private static void ApplyViews(Action<bool, string> check)
    {
        var a = ProjectionSpecViewParser.Apply(Resp(ApplyJson));
        check(a is not null, "apply parsed");
        if (a is null) return;
        check(a.GraphId == "proj_apply_01" &&
              a.ProjectionDigest == "proj-digest-0123456789abcdef-ABCD" &&
              a.GraphDigest == "graph-digest-0123456789abcdef" &&
              a.PreviewDigest == "preview-digest-0123456789" &&
              a.SpecDigest == "spec-digest-0123456789abcdef" &&
              a.Path == "projections/proj_apply_01.json" && !a.Already && a.PlacementCount == "1",
            "apply fields");
        check(a.Placements.Count == 1 && a.Placements[0].Id == "pl_r_long_1" &&
              a.Placements[0].Rendered == "文本" && a.Placements[0].RuleId == "r_long",
            "apply placements from graph object only");
        Eq(check, ProjectionSpecPageText.ApplyDigest(a),
            "graph_id=proj_apply_01 · projection_digest=proj-digest-0123456789abcdef-ABCD · graph_digest=graph-digest-0123456789abcdef · preview_digest=preview-digest-0123456789 · spec_digest=spec-digest-0123456789abcdef · path=projections/proj_apply_01.json",
            "apply digest text");
        Eq(check, ProjectionSpecPageText.ApplyStatus(a),
            "已应用：生成 graph proj_apply_01 · placements=1（旧 graph 不重写）", "apply new status text");

        var already = ProjectionSpecViewParser.Apply(Resp(
            "{\"already\":true,\"graph_id\":\"g1\",\"placement_count\":0}"));
        check(already is not null && already.Already && already.Placements.Count == 0, "apply already true and missing graph");
        if (already is not null)
            Eq(check, ProjectionSpecPageText.ApplyStatus(already),
                "已存在同内容 graph（幂等，未重写）：g1", "apply already status text");
    }

    private static void BoolAndShapeSemantics(Action<bool, string> check)
    {
        check(ProjectionSpecViewParser.Listing(CoreResponse.Parse("{\"ok\":false,\"exit\":1}")) is null,
            "missing result -> null listing");
        foreach (var body in new[] { "[]", "null", "5", "\"text\"", "true" })
        {
            var res = Resp(body);
            check(ProjectionSpecViewParser.Listing(res) is null && ProjectionSpecViewParser.Detail(res) is null &&
                  ProjectionSpecViewParser.Validation(res) is null && ProjectionSpecViewParser.Preview(res) is null &&
                  ProjectionSpecViewParser.Apply(res) is null,
                "non-object result -> all parsers null: " + body);
        }

        var empty = Resp("{}");
        var el = ProjectionSpecViewParser.Listing(empty);
        var ed = ProjectionSpecViewParser.Detail(empty);
        var ev = ProjectionSpecViewParser.Validation(empty);
        var ep = ProjectionSpecViewParser.Preview(empty);
        var ea = ProjectionSpecViewParser.Apply(empty);
        check(el is not null && el.Count == "" && el.InvalidCount == "" && el.Specs.Count == 0 && el.Invalid.Count == 0,
            "empty object listing defaults");
        check(ed is null, "detail without object spec -> null like legacy guard");
        check(ev is not null && ev.SpecId == "" && ev.RulesCount == "" && ev.IndexBase == "" && !ev.Valid &&
              ev.ErrorCount == "" && ev.Issues.Count == 0, "empty object validation defaults");
        check(ep is not null && ep.SpecDigest == "" && ep.GraphId == "" && ep.PlacementCount == "" &&
              ep.Writes == "" && !ep.Valid && ep.Issues.Count == 0 && ep.Placements.Count == 0,
            "empty object preview defaults");
        check(ea is not null && ea.GraphId == "" && ea.ProjectionDigest == "" && ea.Path == "" &&
              !ea.Already && ea.Placements.Count == 0, "empty object apply defaults");
        check(ProjectionSpecViewParser.Detail(Resp("{\"spec\":[]}")) is null &&
              ProjectionSpecViewParser.Detail(Resp("{\"spec\":\"x\"}")) is null,
            "detail spec non-object -> null like legacy guard");
        var specOnly = ProjectionSpecViewParser.Detail(Resp("{\"spec\":{\"a\":1}}"));
        check(specOnly is not null && specOnly.SpecText == "{\"a\":1}", "detail minimal spec text");
        var odd = ProjectionSpecViewParser.Listing(Resp(
            "{\"specs\":\"x\",\"invalid\":{},\"count\":\"?\",\"issues\":{}}"));
        check(odd is not null && odd.Specs.Count == 0 && odd.Invalid.Count == 0 && odd.Count == "?", "non-array lists -> empty");
        var oddGraph = ProjectionSpecViewParser.Apply(Resp(
            "{\"graph\":\"nope\",\"placement_count\":0,\"already\":null}"));
        check(oddGraph is not null && oddGraph.Placements.Count == 0 && !oddGraph.Already, "non-object graph -> empty placements");
        var oddPlacements = ProjectionSpecViewParser.Apply(Resp("{\"graph\":{\"placements\":\"x\"}}"));
        check(oddPlacements is not null && oddPlacements.Placements.Count == 0, "non-array graph placements -> empty");

        var sv = ProjectionSpecViewParser.Listing(Resp(
            "{\"specs\":[{\"valid\":\"true\"},{\"valid\":1},{\"valid\":null},{\"valid\":true},{}]}"));
        check(sv is not null && sv.Specs.Count == 5 && !sv.Specs[0].Valid && !sv.Specs[1].Valid &&
              !sv.Specs[2].Valid && sv.Specs[3].Valid && !sv.Specs[4].Valid,
            "listing valid only JSON true (string/null/number false)");
        foreach (var raw in new[] { "\"true\"", "1", "null", "false", "0" })
        {
            var d = ProjectionSpecViewParser.Detail(Resp("{\"spec\":{},\"valid\":" + raw + "}"));
            var v = ProjectionSpecViewParser.Validation(Resp("{\"valid\":" + raw + "}"));
            var p = ProjectionSpecViewParser.Preview(Resp("{\"valid\":" + raw + "}"));
            check(d is not null && !d.Valid && v is not null && !v.Valid && p is not null && !p.Valid,
                "detail/validation/preview valid only JSON true: " + raw);
        }
        foreach (var raw in new[] { "\"true\"", "1", "null", "false", "0" })
        {
            var a = ProjectionSpecViewParser.Apply(Resp("{\"already\":" + raw + "}"));
            check(a is not null && !a.Already, "apply already only JSON true: " + raw);
        }
        var dt = ProjectionSpecViewParser.Detail(Resp("{\"spec\":{},\"valid\":true}"));
        var vt = ProjectionSpecViewParser.Validation(Resp("{\"valid\":true}"));
        var pt = ProjectionSpecViewParser.Preview(Resp("{\"valid\":true}"));
        check(dt is not null && dt.Valid && vt is not null && vt.Valid && pt is not null && pt.Valid,
            "detail/validation/preview valid JSON true");

        var text = ProjectionSpecViewParser.Validation(Resp(
            "{\"spec_id\":14,\"spec_version\":true,\"spec_digest\":{\"a\":1},\"declared_spec_digest\":null,\"rules_count\":5.5,\"index_base\":false}"));
        check(text is not null && text.SpecId == "14" && text.SpecVersion == "true" &&
              text.SpecDigest == "{\"a\":1}" && text.DeclaredSpecDigest == "" &&
              text.RulesCount == "5.5" && text.IndexBase == "false",
            "S text semantics number/string/bool/object/null");
        var quoted = ProjectionSpecViewParser.Listing(Resp(
            "{\"specs\":[{\"title\":\"中文\\\"引号\",\"rules_count\":7}]}"));
        check(quoted is not null && quoted.Specs[0].Title == "中文\"引号" && quoted.Specs[0].RulesCount == "7",
            "S text string raw value");
    }

    private static string LegacyParseMessage(string? text)
    {
        try { JsonNode.Parse(text ?? ""); return ""; }
        catch (JsonException ex) { return ex.Message; }
    }

    private static void InputParsing(Action<bool, string> check)
    {
        const string specText = "  {\n  \"schema\": \"nf-projection-spec/1\", \"id\": \"spec_x\", \"version\": \"1.0.0\", \"index_base\": 0, \"rules\": [{\"id\": \"r1\", \"template\": \"{statement}\"}]\n}  ";
        check(ProjectionSpecRequestJson.TryReadSpec(specText, out var specDraft, out var specError),
            "spec text object parsed");
        check(specDraft is not null && specError == "", "spec draft/error on success");
        if (specDraft is not null)
        {
            var req = ProjectionSpecRequestJson.Spec(specDraft);
            var expected = JsonNode.Parse(specText) as JsonObject;
            check(expected is not null && JsonNode.DeepEquals(req, expected), "spec request matches legacy JsonNode.Parse");
            check(expected is not null && req.ToJsonString() == expected.ToJsonString(),
                "spec request keeps compact text order/values");
        }
        foreach (var raw in new[] { "[]", "null", "5", "\"x\"", "true" })
        {
            check(!ProjectionSpecRequestJson.TryReadSpec(raw, out var d, out var err) && d is null,
                "spec non-object rejected: " + raw);
            Eq(check, err, "[NF-E-002] 声明不是 JSON 对象 · 修复：nf-projection-spec/1 顶层必须是 {schema,id,version,rules,...}",
                "spec non-object error text: " + raw);
        }
        foreach (var bad in new string?[] { "{not json", "", null })
        {
            var expected = "[NF-E-002] 声明 JSON 解析失败：" + LegacyParseMessage(bad) + " · 修复：检查 JSON 语法（UTF-8、无尾逗号）";
            check(!ProjectionSpecRequestJson.TryReadSpec(bad, out var badDraft, out var badErr) && badDraft is null,
                "spec malformed rejected: " + (bad ?? "null"));
            Eq(check, badErr, expected, "spec parse failure legacy exception message: " + (bad ?? "null"));
        }

        check(ProjectionSpecRequestJson.TryReadSources("  \t ", out var emptySources, out var emptyError) &&
              emptySources is null && emptyError == "", "blank sources -> null draft without error");
        check(ProjectionSpecRequestJson.Sources(emptySources) is null, "null sources draft maps to null request");
        check(ProjectionSpecRequestJson.TryReadSources(null, out var nullSources, out _) && nullSources is null,
            "null sources text -> null draft");

        const string arrayText = "[{\"id\":\"src_cost\",\"kind\":\"point_unit\",\"ref\":\"pt_1\"}]";
        check(ProjectionSpecRequestJson.TryReadSources("  " + arrayText + "  ", out var arrDraft, out var arrError),
            "sources array parsed");
        check(arrDraft is not null && arrError == "", "sources array draft/error");
        if (arrDraft is not null)
        {
            var req = ProjectionSpecRequestJson.Sources(arrDraft);
            check(req is not null && JsonNode.DeepEquals(req, JsonNode.Parse(arrayText)),
                "sources array request matches legacy");
        }
        const string wrappedText = "{\"sources\":[{\"kind\":\"quantity\",\"ref\":\"n1\"}],\"extra\":true}";
        check(ProjectionSpecRequestJson.TryReadSources(wrappedText, out var wrappedDraft, out _) && wrappedDraft is not null,
            "sources wrapper parsed");
        if (wrappedDraft is not null)
        {
            var req = ProjectionSpecRequestJson.Sources(wrappedDraft);
            check(req is not null && JsonNode.DeepEquals(req, JsonNode.Parse(wrappedText)?["sources"]),
                "sources wrapper returns inner array only");
        }
        const string singleText = "{\"id\":\"src_x\",\"kind\":\"point_unit\",\"ref\":\"pt_1\",\"order\":1}";
        check(ProjectionSpecRequestJson.TryReadSources(singleText, out var singleDraft, out _) && singleDraft is not null,
            "sources single kind/ref object parsed");
        if (singleDraft is not null)
        {
            var expected = new JsonArray(JsonNode.Parse(singleText)?.DeepClone());
            var req = ProjectionSpecRequestJson.Sources(singleDraft);
            check(req is not null && req.Count == 1 && JsonNode.DeepEquals(req, expected),
                "sources single object wrapped as one-element array");
        }
        const string bothText = "{\"sources\":\"nope\",\"kind\":\"point_unit\",\"ref\":\"pt_1\"}";
        check(ProjectionSpecRequestJson.TryReadSources(bothText, out var bothDraft, out _) && bothDraft is not null,
            "sources non-array sources key falls back to kind/ref object");
        if (bothDraft is not null)
        {
            var expected = new JsonArray(JsonNode.Parse(bothText)?.DeepClone());
            check(JsonNode.DeepEquals(ProjectionSpecRequestJson.Sources(bothDraft), expected),
                "sources kind/ref wraps whole object");
        }
        const string emptyInner = "{\"sources\":[]}";
        check(ProjectionSpecRequestJson.TryReadSources(emptyInner, out var innerDraft, out _) &&
              innerDraft is not null && ProjectionSpecRequestJson.Sources(innerDraft)?.Count == 0,
            "sources empty inner array parsed");
        const string wrongShape = "[NF-E-003] sources 需是数组或 {sources:[...]} 或 {kind,ref} · 修复：按 CLI.md V6-35 的 sources 形状给";
        foreach (var raw in new[] { "{\"sources\":\"nope\"}", "{\"kind\":null,\"ref\":\"x\"}", "\"str\"", "5", "true", "null", "{}" })
        {
            check(!ProjectionSpecRequestJson.TryReadSources(raw, out var d, out var err) && d is null,
                "sources wrong shape rejected: " + raw);
            Eq(check, err, wrongShape, "sources wrong-shape legacy error text: " + raw);
        }
        const string brokenSources = "[not json";
        var badSourcesErr = "[NF-E-002] sources JSON 解析失败：" + LegacyParseMessage(brokenSources) + " · 修复：检查 JSON 语法";
        check(!ProjectionSpecRequestJson.TryReadSources("  " + brokenSources, out var brokenDraft, out var brokenErr) && brokenDraft is null,
            "sources malformed rejected");
        Eq(check, brokenErr, badSourcesErr, "sources parse failure legacy exception message");

        var threw = false;
        try { ProjectionSpecRequestJson.Spec(null!); } catch (ArgumentNullException) { threw = true; }
        check(threw, "spec request rejects null draft");
    }

    private static void TextHelpers(Action<bool, string> check)
    {
        Eq(check, ProjectionSpecPageText.Short(null), "", "short null");
        Eq(check, ProjectionSpecPageText.Short(""), "", "short empty");
        Eq(check, ProjectionSpecPageText.Short("0123456789abcdef"), "0123456789abcdef", "short 16 unchanged");
        Eq(check, ProjectionSpecPageText.Short("0123456789abcdefX"), "0123456789abcdef…", "short 17 ellipsis");
    }

    private static void ViewModelState(Action<bool, string> check)
    {
        var vm = new ProjectionSpecPageViewModel();
        check(!vm.Loading && vm.Count == 0 && vm.Ids.Count == 0 && vm.IdAt(-1) == "" && vm.IdAt(0) == "",
            "vm initially empty not loading");
        vm.BeginRefresh();
        check(vm.Loading && vm.Count == 0, "vm begin refresh sets loading");
        vm.AddId("spec_a");
        vm.AddId(null!);
        vm.AddId("spec_c");
        check(vm.Loading && vm.Count == 3 && vm.Ids.Count == 3 && vm.IdAt(0) == "spec_a" &&
              vm.IdAt(1) == "" && vm.IdAt(2) == "spec_c" && vm.IdAt(-1) == "" && vm.IdAt(3) == "",
            "vm keeps id order incl missing id empty, bounds return empty");
        vm.EndRefresh();
        check(!vm.Loading && vm.Count == 3 && vm.IdAt(0) == "spec_a", "vm end refresh clears loading and keeps ids");
        vm.BeginRefresh();
        check(vm.Loading && vm.Count == 0 && vm.IdAt(0) == "", "vm begin refresh clears previous ids");
        vm.AddId("spec_b");
        vm.EndRefresh();
        check(!vm.Loading && vm.Count == 1 && vm.IdAt(0) == "spec_b", "vm refresh replaces ids");
    }
}
