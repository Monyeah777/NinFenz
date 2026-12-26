using System.Text.Json;
using System.Text.Json.Nodes;
using NFStudio.App.Core.Domain.DeliveryForm;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>A-02：DeliveryFormPage typed view / parser / 校验草稿 / payload 边界 / 文案 / ViewModel 单测（不依赖 core/UI）。
/// 逐项核对旧页面 PageUi.S / 严格布尔判读 / as 对象 / is 数组 / ToString 缩进数组 / SplitCsv 的读取与请求语义。</summary>
internal static class DeliveryFormViewTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            CoreUxTextTestCatalog.InstallZh();
            JsonSemantics(check);
            RegistryViews(check);
            FormViews(check);
            CheckViews(check);
            DraftAndPayload(check);
            ViewModelState(check);
        }
        catch (Exception ex)
        {
            check(false, "DeliveryFormViewTests crashed: " + ex.Message);
        }
    }

    private static CoreResponse Resp(string resultJson) =>
        CoreResponse.Parse("{\"ok\":true,\"exit\":0,\"result\":" + resultJson + "}");

    private static JsonElement El(string json)
    {
        using var doc = JsonDocument.Parse(json);
        return doc.RootElement.Clone();
    }

    private static string LegacyS(JsonNode? node)
    {
        if (node is null) return "";
        try { return node.GetValue<string>() ?? ""; } catch { return node.ToJsonString(); }
    }

    private static string LegacyShort(string? v)
    {
        var s = v ?? "";
        return s.Length > 16 ? s.Substring(0, 16) + "…" : s;
    }

    private static JsonArray LegacySplitCsv(string s)
    {
        var arr = new JsonArray();
        foreach (var part in s.Replace('\n', ',').Replace('，', ',').Split(','))
        {
            var t = part.Trim();
            if (t.Length > 0) arr.Add(t);
        }
        return arr;
    }

    private static void JsonSemantics(Action<bool, string> check)
    {
        foreach (var json in new[] { "null", "\"hi\"", "12", "1.5", "true", "false", "{\"b\":2,\"a\":1}", "[1,true,\"x\"]", "\"中文\\n\"", "[\"中文\"]", "{\"k\":\"中文\"}" })
        {
            check(DeliveryFormJson.NodeText(El(json)) == LegacyS(JsonNode.Parse(json)), "deliveryform text matches legacy S: " + json);
        }
        check(DeliveryFormJson.NodeText(null) == "", "deliveryform text missing null empty");
        var parent = El("{\"a\":\"x\",\"n\":3,\"b\":false,\"o\":{\"k\":1},\"z\":null,\"arr\":[1,\"x\",null,{}]}");
        check(DeliveryFormJson.Text(parent, "a") == "x", "deliveryform field string raw");
        check(DeliveryFormJson.Text(parent, "n") == "3", "deliveryform field number text");
        check(DeliveryFormJson.Text(parent, "b") == "false", "deliveryform field bool text");
        check(DeliveryFormJson.Text(parent, "o") == "{\"k\":1}", "deliveryform field object compact");
        check(DeliveryFormJson.Text(parent, "z") == "", "deliveryform field json null empty");
        check(DeliveryFormJson.Text(parent, "missing") == "", "deliveryform field missing empty");
        check(DeliveryFormJson.Text(El("[]"), "a") == "", "deliveryform field non-object empty");

        check(DeliveryFormJson.IsTrue(El("{\"b\":true}"), "b"), "deliveryform strict bool true");
        foreach (var json in new[] { "false", "\"true\"", "\"TRUE\"", "1", "0", "null", "{}", "[]" })
        {
            check(!DeliveryFormJson.IsTrue(El("{\"b\":" + json + "}"), "b"), "deliveryform strict bool only JSON true: " + json);
        }
        check(!DeliveryFormJson.IsTrue(El("{}"), "b"), "deliveryform strict bool missing false");
        check(!DeliveryFormJson.IsTrue(El("[]"), "b"), "deliveryform strict bool non-object false");

        check(DeliveryFormJson.Object(parent, "o") is not null && DeliveryFormJson.Object(parent, "a") is null, "deliveryform object helper only objects");
        check(DeliveryFormJson.Object(parent, "missing") is null, "deliveryform object helper missing null");

        var items = DeliveryFormJson.ObjectItems(parent, "arr");
        check(items.Count == 1 && items[0].ValueKind == JsonValueKind.Object, "deliveryform ObjectItems only object entries");
        check(DeliveryFormJson.ObjectItems(El("{\"a\":[{\"x\":1},{\"y\":2}]}"), "a").Count == 2, "deliveryform ObjectItems keeps all object entries");
        check(DeliveryFormJson.ObjectItems(parent, "missing").Count == 0, "deliveryform ObjectItems missing empty");
        check(DeliveryFormJson.ObjectItems(parent, "a").Count == 0, "deliveryform ObjectItems non-array empty");
        check(DeliveryFormJson.ObjectItems(El("[]"), "arr").Count == 0, "deliveryform ObjectItems non-object parent empty");

        check(DeliveryFormJson.ArrayCount(parent, "arr") == 4, "deliveryform ArrayCount includes non-object entries");
        check(DeliveryFormJson.ArrayCount(parent, "a") == 0, "deliveryform ArrayCount non-array zero");
        check(DeliveryFormJson.ArrayCount(parent, "missing") == 0, "deliveryform ArrayCount missing zero");
        check(DeliveryFormJson.ArrayCount(El("[]"), "arr") == 0, "deliveryform ArrayCount non-object parent zero");

        foreach (var json in new[] { "[\"md\",\"html\"]", "[1,true,null,{\"k\":\"中文\"}]", "[]", "[{\"a\":[1,2]}]" })
        {
            var legacy = JsonNode.Parse(json)!.ToString();
            check(DeliveryFormJson.PrettyArray(El("{\"v\":" + json + "}"), "v") == legacy, "deliveryform PrettyArray matches legacy ToString: " + json);
        }
        foreach (var json in new[] { "\"a\"", "null", "{}", "3", "true" })
        {
            check(DeliveryFormJson.PrettyArray(El("{\"v\":" + json + "}"), "v") == "", "deliveryform PrettyArray non-array empty: " + json);
        }
        check(DeliveryFormJson.PrettyArray(parent, "missing") == "", "deliveryform PrettyArray missing empty");
        check(DeliveryFormJson.PrettyArray(El("[]"), "v") == "", "deliveryform PrettyArray non-object parent empty");

        check(DeliveryFormJson.Root(Resp("[]")) is null, "deliveryform root array null");
        check(DeliveryFormJson.Root(Resp("null")) is null, "deliveryform root json null null");
        check(DeliveryFormJson.Root(Resp("5")) is null, "deliveryform root scalar null");
        check(DeliveryFormJson.Root(Resp("{\"a\":1}")) is not null, "deliveryform root object present");
        check(DeliveryFormJson.Root(CoreResponse.Parse("{\"ok\":false,\"exit\":1}")) is null, "deliveryform root missing result null");
    }

    private const string RegistryJson = """
        {
          "registry_digest": "rd_reg_1",
          "counts": {"forms": 3, "conflicts": 1, "invalid": 1},
          "forms": [
            {"id":"longform","version":"1.0.0","title":"长文","form_digest":"abcdef0123456789abcdef","required_units":["title","lead","body","sources"],"order":["title","lead","body","sources"],"target_formats":["md","html"],"checks":["required_units","order","target_formats"],"source":{"kind":"builtin","pack_id":"builtin","path":"builtin:longform"}},
            {"id":"cards","version":"1.0.0","title":"卡片","form_digest":"shortdigest","required_units":["title","cards"],"order":"title,cards","target_formats":"md","checks":null,"source":{"kind":"domain","pack_id":"pack.x","path":"/p/forms/cards.json"}},
            {"id":"qa","version":2,"title":null,"form_digest":null,"required_units":"title,questions","target_formats":["md",{"k":"中文"}],"order":["title"],"checks":[],"source":"not-object"},
            "skip", null, 5
          ],
          "conflicts": [
            {"kind":"id","id":"x","message":"冲突","fix":"改 id"},
            "skip"
          ],
          "invalid": [
            {"path":"forms/bad.json","code":"NF-DF-002","message":"坏","fix":"修"},
            null
          ]
        }
        """;

    private static string LegacyFormLabel(JsonObject o)
    {
        var src = o["source"] as JsonObject;
        var kind = LegacyS(src?["kind"]);
        var pack = LegacyS(src?["pack_id"]);
        return LegacyS(o["id"]) + "@" + LegacyS(o["version"]) + " · " + LegacyS(o["title"]) +
            " · 来源=" + kind + (pack.Length > 0 && pack != "builtin" ? ":" + pack : "") +
            " · digest=" + LegacyShort(LegacyS(o["form_digest"])) +
            " · required=" + ((o["required_units"] as JsonArray)?.Count ?? 0) +
            " · formats=" + LegacyS(o["target_formats"] is JsonArray tf ? tf.ToString() : null);
    }

    private static void RegistryViews(Action<bool, string> check)
    {
        var raw = JsonNode.Parse(RegistryJson)!.AsObject();
        var reg = DeliveryFormViewParser.Registry(Resp(RegistryJson));
        check(reg is not null, "deliveryform registry parsed");
        if (reg is null) return;
        check(reg.RegistryDigest == "rd_reg_1", "deliveryform registry digest");
        check(reg.CountsForms == "3" && reg.CountsConflicts == "1" && reg.CountsInvalid == "1", "deliveryform counts text");
        check(reg.FormsCount == 6, "deliveryform FormsCount raw array length incl non-object entries");
        check(reg.Forms.Count == 3, "deliveryform Forms only object entries");
        check(reg.Conflicts.Count == 1 && reg.Conflicts[0].Kind == "id" && reg.Conflicts[0].Id == "x"
            && reg.Conflicts[0].Message == "冲突" && reg.Conflicts[0].Fix == "改 id", "deliveryform conflicts only object entries");
        check(reg.Invalids.Count == 1 && reg.Invalids[0].Path == "forms/bad.json" && reg.Invalids[0].Code == "NF-DF-002"
            && reg.Invalids[0].Message == "坏" && reg.Invalids[0].Fix == "修", "deliveryform invalid only object entries");

        var legacyForms = raw["forms"]!.AsArray();
        for (var i = 0; i < 3; i++)
        {
            var expected = LegacyFormLabel(legacyForms[i]!.AsObject());
            var actual = DeliveryFormPageText.FormLabel(reg.Forms[i]);
            check(actual == expected, "deliveryform form label matches legacy #" + i + (actual == expected ? "" : " | actual=" + actual.Replace("\n", "\\n") + " | expected=" + expected.Replace("\n", "\\n")));
        }
        check(reg.Forms[0].TargetFormatsPretty == raw["forms"]![0]!["target_formats"]!.ToString(), "deliveryform pretty target formats matches legacy ToString");
        check(reg.Forms[0].TargetFormatsPretty.Contains("\n  \"md\"") , "deliveryform pretty target formats has indented newlines");
        check(reg.Forms[0].TargetFormatsText == "[\"md\",\"html\"]", "deliveryform target formats compact text");
        check(reg.Forms[0].RequiredUnitsText == "[\"title\",\"lead\",\"body\",\"sources\"]", "deliveryform required units compact text");
        check(reg.Forms[0].OrderText == "[\"title\",\"lead\",\"body\",\"sources\"]", "deliveryform order compact text");
        check(reg.Forms[0].ChecksText == "[\"required_units\",\"order\",\"target_formats\"]", "deliveryform checks compact text");
        check(reg.Forms[0].RequiredUnitCount == 4 && reg.Forms[1].RequiredUnitCount == 2 && reg.Forms[2].RequiredUnitCount == 0, "deliveryform required count only arrays");
        check(reg.Forms[1].TargetFormatsPretty == "", "deliveryform non-array target formats pretty empty");
        check(reg.Forms[1].SourceKind == "domain" && reg.Forms[1].SourcePackId == "pack.x", "deliveryform object source fields");
        check(reg.Forms[2].SourceKind == "" && reg.Forms[2].SourcePackId == "" && reg.Forms[2].SourcePath == "", "deliveryform non-object source empty");
        check(reg.Forms[1].ChecksText == "", "deliveryform json null checks empty");
        check(reg.Forms[2].Version == "2" && reg.Forms[2].Title == "" && reg.Forms[2].FormDigest == "", "deliveryform number/null S semantics");
        check(reg.Forms[0].SourcePath == "builtin:longform" && reg.Forms[0].FormDigest == "abcdef0123456789abcdef", "deliveryform raw form fields");

        check(DeliveryFormPageText.RegistryDigest(reg) == "registry_digest=rd_reg_1 · forms=3 · conflicts=1 · invalid=1", "deliveryform registry digest text");
        check(DeliveryFormPageText.ConflictLine(reg.Conflicts[0]) == "CONFLICT [id] x · 冲突 → 修复：改 id", "deliveryform conflict line");
        check(DeliveryFormPageText.InvalidLine(reg.Invalids[0]) == "INVALID forms/bad.json · [NF-DF-002] 坏 → 修复：修", "deliveryform invalid line");
        check(DeliveryFormPageText.Loaded(reg.FormsCount) == "注册表已加载：forms=6（只读；选择 delivery_form 后填写交付单元再点「校验交付」）", "deliveryform loaded status text");
        check(DeliveryFormPageText.Short("0123456789abcdefX") == "0123456789abcdef…", "deliveryform Short truncates over 16");
        check(DeliveryFormPageText.Short("0123456789abcdef") == "0123456789abcdef", "deliveryform Short keeps exactly 16");
        check(DeliveryFormPageText.Short(null) == "", "deliveryform Short null empty");

        var missing = DeliveryFormViewParser.Registry(Resp("{\"registry_digest\":\"d\"}"))!;
        check(missing.FormsCount == 0 && missing.Forms.Count == 0 && missing.CountsForms == ""
            && missing.Conflicts.Count == 0 && missing.Invalids.Count == 0, "deliveryform registry missing collections tolerated");
        var bad = DeliveryFormViewParser.Registry(Resp("{\"forms\":\"x\",\"counts\":\"no\",\"conflicts\":{},\"invalid\":7}"))!;
        check(bad.FormsCount == 0 && bad.Forms.Count == 0 && bad.CountsForms == ""
            && bad.Conflicts.Count == 0 && bad.Invalids.Count == 0, "deliveryform registry non-array collections tolerated");
        check(DeliveryFormViewParser.Registry(Resp("[]")) is null, "deliveryform registry array result null");
        check(DeliveryFormViewParser.Registry(Resp("null")) is null, "deliveryform registry json null result null");
        check(DeliveryFormViewParser.Registry(CoreResponse.Parse("{\"ok\":false,\"exit\":1}")) is null, "deliveryform registry missing result null");
    }

    private const string ShowJson = """
        {
          "form": {
            "id":"longform","version":"1.0.0","title":"长文",
            "source":{"kind":"domain","pack_id":"pk","path":"forms/longform.json"},
            "form_digest":"d123",
            "required_units":["title","lead"],
            "order":["title","lead"],
            "target_formats":["md","html"],
            "checks":["required_units","order","target_formats"]
          },
          "extra": true
        }
        """;

    private static string LegacyDetail(JsonObject o)
    {
        var src = o["source"] as JsonObject;
        return "形态 " + LegacyS(o["id"]) + "@" + LegacyS(o["version"]) + " · " + LegacyS(o["title"]) +
            "\nsource=" + LegacyS(src?["kind"]) + ":" + LegacyS(src?["pack_id"]) + " · path=" + LegacyS(src?["path"]) +
            "\nform_digest=" + LegacyS(o["form_digest"]) +
            "\nrequired_units=" + LegacyS(o["required_units"]) + " · order=" + LegacyS(o["order"]) +
            "\ntarget_formats=" + LegacyS(o["target_formats"]) + " · checks=" + LegacyS(o["checks"]);
    }

    private static string LegacySelected(string id, JsonObject o) =>
        "已选 delivery_form=" + id + " · 必备单元=" + LegacyS(o["required_units"]) +
        " · 顺序=" + LegacyS(o["order"]) + " · 允许格式=" + LegacyS(o["target_formats"]) +
        "（建单时归档 id/version/form_digest/source/snapshot，之后改形态不静默改旧单）";

    private static void FormViews(Action<bool, string> check)
    {
        var raw = JsonNode.Parse(ShowJson)!.AsObject();
        var form = DeliveryFormViewParser.Form(Resp(ShowJson));
        check(form is not null, "deliveryform form parsed");
        if (form is null) return;
        var legacy = raw["form"]!.AsObject();
        var expectedDetail = LegacyDetail(legacy);
        var actualDetail = DeliveryFormPageText.Detail(form);
        check(actualDetail == expectedDetail, "deliveryform detail text matches legacy" + (actualDetail == expectedDetail ? "" : " | actual=" + actualDetail.Replace("\n", "\\n")));
        check(DeliveryFormPageText.Selected("longform", form) == LegacySelected("longform", legacy), "deliveryform selected text matches legacy");
        check(form.Id == "longform" && form.Version == "1.0.0" && form.Title == "长文", "deliveryform form header fields");
        check(form.SourceKind == "domain" && form.SourcePackId == "pk" && form.SourcePath == "forms/longform.json", "deliveryform form source fields");
        check(form.TargetFormatsPretty == legacy["target_formats"]!.ToString(), "deliveryform form pretty target formats");
        check(form.TargetFormatsText == "[\"md\",\"html\"]", "deliveryform form target formats compact text");
        check(form.RequiredUnitCount == 2, "deliveryform form required count");

        check(DeliveryFormViewParser.Form(Resp("{\"id\":\"x\"}")) is null, "deliveryform show missing form null");
        check(DeliveryFormViewParser.Form(Resp("{\"form\":[]}")) is null, "deliveryform show non-object form null");
        check(DeliveryFormViewParser.Form(Resp("{\"form\":null}")) is null, "deliveryform show json null form null");
        check(DeliveryFormViewParser.Form(Resp("null")) is null, "deliveryform show json null result null");
        check(DeliveryFormViewParser.Form(CoreResponse.Parse("{\"ok\":false,\"exit\":1}")) is null, "deliveryform show missing result null");
    }

    private const string CheckJson = """
        {
          "passed": false,
          "issues":[
            {"code":"NF-DF-008","path":"units[0]","unit_id":"title","message":"缺","fix":"补 title"},
            {"code":"NF-DF-009","path":"units[1]","unit_id":"body","message":"顺序","fix":"调"},
            "skip", null
          ],
          "check_digest":"cd1","form_digest":"fd1","form_id":"longform","form_version":"1.0.0"
        }
        """;

    private static string LegacyIssueLine(JsonObject io) =>
        "[" + LegacyS(io["code"]) + "] path=" + LegacyS(io["path"]) + " · unit=" + LegacyS(io["unit_id"]) +
        " · " + LegacyS(io["message"]) + " → 修复：" + LegacyS(io["fix"]);

    private static void CheckViews(Action<bool, string> check)
    {
        var raw = JsonNode.Parse(CheckJson)!.AsObject();
        var rep = DeliveryFormViewParser.Check(Resp(CheckJson));
        check(rep is not null, "deliveryform check parsed");
        if (rep is null) return;
        check(!rep.Passed, "deliveryform check passed false");
        check(rep.CheckDigest == "cd1" && rep.FormDigest == "fd1" && rep.FormId == "longform" && rep.FormVersion == "1.0.0", "deliveryform check digest fields");
        check(rep.Issues.Count == 2 && rep.IssueCount == 4, "deliveryform check issues object count vs raw count");
        var legacyIssues = raw["issues"]!.AsArray();
        for (var i = 0; i < 2; i++)
        {
            var expected = LegacyIssueLine(legacyIssues[i]!.AsObject());
            var actual = DeliveryFormPageText.IssueLine(rep.Issues[i]);
            check(actual == expected, "deliveryform issue line matches legacy #" + i);
        }
        check(DeliveryFormPageText.CheckStatus(rep, "longform") == "不通过：issues=4（按 issues 的 unit/path/fix 修后重新校验）", "deliveryform failed status text");
        check(DeliveryFormPageText.CheckDigest(rep) == "check_digest=cd1 · form_digest=fd1 · form=longform@1.0.0", "deliveryform check digest text");
        check(DeliveryFormPageText.CheckIssuesSummary(4) == "交付形态校验 issues=4（NF-DF-008 对应；逐条见列表）", "deliveryform issues summary text");

        var passed = DeliveryFormViewParser.Check(Resp("{\"passed\":true,\"issues\":[]}"));
        check(passed is not null && passed.Passed, "deliveryform check passed true");
        if (passed is not null)
        {
            check(DeliveryFormPageText.CheckStatus(passed, "longform") == "通过：交付单元满足形态 longform", "deliveryform passed status text");
            check(passed.IssueCount == 0 && passed.Issues.Count == 0, "deliveryform passed no issues");
        }
        foreach (var json in new[] { "\"true\"", "\"TRUE\"", "1", "0", "null", "{}", "[]" })
        {
            var notBool = DeliveryFormViewParser.Check(Resp("{\"passed\":" + json + "}"));
            check(notBool is not null && !notBool.Passed, "deliveryform passed strict bool only JSON true: " + json);
        }
        var missingIssues = DeliveryFormViewParser.Check(Resp("{\"passed\":false}"));
        check(missingIssues is not null && missingIssues.IssueCount == 0 && missingIssues.Issues.Count == 0, "deliveryform check missing issues zero");
        var nonArrayIssues = DeliveryFormViewParser.Check(Resp("{\"passed\":false,\"issues\":\"x\"}"));
        check(nonArrayIssues is not null && nonArrayIssues.IssueCount == 0 && nonArrayIssues.Issues.Count == 0, "deliveryform check non-array issues zero");
        var thinIssue = DeliveryFormViewParser.Check(Resp("{\"issues\":[{\"code\":\"c\"}]}"));
        check(thinIssue is not null && thinIssue.Issues.Count == 1 && thinIssue.Issues[0].Code == "c"
            && thinIssue.Issues[0].Path == "" && thinIssue.Issues[0].UnitId == "" && thinIssue.Issues[0].Message == "" && thinIssue.Issues[0].Fix == "",
            "deliveryform check missing issue fields empty");
        check(DeliveryFormViewParser.Check(Resp("[]")) is null, "deliveryform check array result null");
        check(DeliveryFormViewParser.Check(CoreResponse.Parse("{\"ok\":false,\"exit\":1}")) is null, "deliveryform check missing result null");
    }

    private static int ServiceShape(JsonArray units, JsonArray? formats, string? version) =>
        units.Count + (formats?.Count ?? 0) + (version is null ? 0 : 1);

    private static void DraftAndPayload(Action<bool, string> check)
    {
        var unitsText = " title\n lead,, body \n sources，extra ";
        var draft = DeliveryFormCheckDraft.FromInputs("longform", unitsText, " md, html ", "  1.0.0  ");
        check(draft.Id == "longform" && draft.Version == "1.0.0", "deliveryform draft id and trimmed version");
        check(draft.Units.SequenceEqual(new[] { "title", "lead", "body", "sources", "extra" }), "deliveryform draft units csv semantics");
        check(draft.Formats is not null && draft.Formats.SequenceEqual(new[] { "md", "html" }), "deliveryform draft formats csv semantics");
        check(DeliveryFormCheckDraft.SplitCsv("").Count == 0, "deliveryform SplitCsv empty");
        check(DeliveryFormCheckDraft.SplitCsv(" , ， \n ").Count == 0, "deliveryform SplitCsv only separators empty");

        var blank = DeliveryFormCheckDraft.FromInputs("qa", "  \n ， ", "   ", "   ");
        check(blank.Units.Count == 0 && blank.Formats is null && blank.Version is null, "deliveryform draft blank formats/version null");

        var payload = DeliveryFormPayload.Array(draft.Units);
        check(payload.ToJsonString() == LegacySplitCsv(unitsText).ToJsonString(), "deliveryform payload matches legacy SplitCsv array");
        check(payload.Count == 5 && payload[0]!.GetValue<string>() == "title" && payload[4]!.GetValue<string>() == "extra", "deliveryform payload values in order");
        check(DeliveryFormPayload.OptionalArray(null) is null, "deliveryform optional formats null stays null");
        var emptyFormats = DeliveryFormPayload.OptionalArray(Array.Empty<string>());
        check(emptyFormats is not null && emptyFormats.Count == 0, "deliveryform optional empty formats empty array");
        var formatsPayload = DeliveryFormPayload.OptionalArray(draft.Formats);
        check(formatsPayload is not null && formatsPayload.ToJsonString() == "[\"md\",\"html\"]", "deliveryform formats payload");
        check(ServiceShape(payload, formatsPayload, draft.Version) == 8, "deliveryform payload types match Check signature");
        check(ServiceShape(payload, null, null) == 5, "deliveryform payload optional null shape");
    }

    private static void ViewModelState(Action<bool, string> check)
    {
        var vm = new DeliveryFormPageViewModel();
        check(vm.Forms.Count == 0 && vm.FormsCount == 0 && vm.FindForm("longform") is null, "deliveryform vm initial empty");

        var reg = DeliveryFormViewParser.Registry(Resp(RegistryJson));
        check(reg is not null, "deliveryform vm registry fixture parsed");
        if (reg is null) return;
        vm.AcceptRegistry(reg);
        check(vm.FormsCount == 6 && vm.Forms.Count == 3, "deliveryform vm exposes raw count and typed forms");
        check(vm.FindForm("longform") is not null && vm.FindForm("longform")!.Title == "长文", "deliveryform vm finds longform");
        check(vm.FindForm("cards") is not null && vm.FindForm("cards")!.Title == "卡片", "deliveryform vm finds cards");
        check(vm.FindForm("qa") is not null && vm.FindForm("qa")!.Version == "2", "deliveryform vm finds qa");
        check(vm.FindForm("missing") is null && vm.FindForm("skip") is null && vm.FindForm("") is null, "deliveryform vm missing id null");

        var dup = new DeliveryFormRegistryView
        {
            FormsCount = 2,
            Forms = new[]
            {
                new DeliveryFormEntryView { Id = "dup", Title = "first" },
                new DeliveryFormEntryView { Id = "dup", Title = "second" },
            },
        };
        vm.AcceptRegistry(dup);
        check(vm.FormsCount == 2 && vm.Forms.Count == 2 && vm.FindForm("dup") is not null && vm.FindForm("dup")!.Title == "first", "deliveryform vm first matching id wins");
        check(vm.FindForm("longform") is null, "deliveryform vm accept replaces previous registry");

        var threw = false;
        try { vm.AcceptRegistry(null!); } catch (ArgumentNullException) { threw = true; }
        check(threw, "deliveryform vm AcceptRegistry rejects null");
    }
}
