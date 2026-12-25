using System.Text.Json;
using System.Text.Json.Nodes;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.CommandPalette;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>A-02：CommandPalettePage typed view / parser / plan payload / 文本语义 / ViewModel 单测（不依赖 core/UI）。</summary>
internal static class CommandPaletteViewTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            MyActionsViews(check);
            TextSemantics(check);
            PlanPayload(check);
            ViewModelState(check);
        }
        catch (Exception ex)
        {
            check(false, "CommandPaletteViewTests crashed: " + ex.Message);
        }
    }

    private static CoreResponse Resp(string resultJson) =>
        CoreResponse.Parse("{\"ok\":true,\"exit\":0,\"result\":" + resultJson + "}");

    private static void Eq(Action<bool, string> check, string actual, string expected, string label) =>
        check(actual == expected, label + (actual == expected ? "" : " | actual=" + actual.Replace("\n", "\\n")));

    private static string LegacyTrim(JsonNode? node) => (node?.ToJsonString() ?? "").Trim('"');
    private static string LegacyRaw(JsonNode? node, string fallback) => node?.ToJsonString() ?? fallback;

    private static string LegacyRow(JsonObject a) =>
        "[" + LegacyTrim(a["id"]) + "] " + LegacyTrim(a["name"])
        + " · v" + LegacyRaw(a["version"], "?") + " · 步骤 " + LegacyRaw(a["step_count"], "0")
        + " · 写步骤 " + LegacyRaw(a["write_step_count"], "0") + " · digest " + LegacyTrim(a["action_digest"]);

    private static string LegacyMeta(JsonObject res, int shown) =>
        "我的动作 " + shown + "/" + LegacyRaw(res["total"], "0")
        + " · invalid=" + LegacyRaw(res["invalid_count"], "0")
        + " · list_digest=" + LegacyTrim(res["list_digest"])
        + " · 点击条目进入我的动作页查看步骤与运行（写步骤必须逐个显式选中批准；不自动补 consent/confirm）";

    private static bool Throws<T>(Action action) where T : Exception
    {
        try { action(); return false; }
        catch (T) { return true; }
    }

    private const string MyActionsJson = """
        {
          "schema":"nf-my-action-list/1",
          "count":5,"total":5,"invalid_count":1,
          "list_digest":"listdigest-0123456789abcdef-ABCD",
          "actions":[
            {"id":"ma_0123456789abcdef","name":"daily-proof","version":1,"step_count":2,"write_step_count":0,"action_digest":"actdigest-0123456789abcdef","path":"my-actions/actions/x.json"},
            "skip",
            null,
            {"id":null,"name":7,"version":"2","step_count":null,"write_step_count":true,"action_digest":null},
            {"id":"ma_last","name":"q","version":null,"step_count":"3","write_step_count":{"a":1},"action_digest":123}
          ],
          "invalid":[{"id":"bad"}]
        }
        """;

    private static void MyActionsViews(Action<bool, string> check)
    {
        var response = Resp(MyActionsJson);
        var view = CommandPaletteViewParser.MyActions(response);
        check(view is not null, "my actions parsed");
        if (view is null) return;
        check(view.Actions.Count == 3 && view.Shown == 3, "my actions keep only object entries and shown count");
        check(view.Total == "5" && view.InvalidCount == "1" &&
              view.ListDigest == "listdigest-0123456789abcdef-ABCD", "my actions list-level fields");

        var legacy = response.Result as JsonObject;
        var legacyActions = legacy?["actions"] as JsonArray;
        check(legacy is not null && legacyActions is not null && legacyActions.Count == 5,
            "legacy action array available for comparison");
        if (legacy is not null && legacyActions is not null)
        {
            var legacyMeta = LegacyMeta(legacy, view.Shown);
            var typedMeta = "我的动作 " + view.Shown + "/" + view.Total + " · invalid=" + view.InvalidCount
                + " · list_digest=" + view.ListDigest
                + " · 点击条目进入我的动作页查看步骤与运行（写步骤必须逐个显式选中批准；不自动补 consent/confirm）";
            Eq(check, typedMeta, legacyMeta, "my actions meta equals legacy expression");
            var rows = new[] { 0, 3, 4 };
            for (var i = 0; i < rows.Length; i++)
            {
                var la = legacyActions[rows[i]] as JsonObject;
                check(la is not null, "legacy action row available " + i);
                if (la is null) continue;
                var a = view.Actions[i];
                var typedRow = "[" + a.Id + "] " + a.Name + " · v" + a.Version + " · 步骤 " + a.StepCount
                    + " · 写步骤 " + a.WriteStepCount + " · digest " + a.ActionDigest;
                Eq(check, typedRow, LegacyRow(la), "my action row equals legacy expression " + i);
            }
        }

        var a0 = view.Actions[0];
        check(a0.Id == "ma_0123456789abcdef" && a0.Name == "daily-proof" && a0.Version == "1" &&
              a0.StepCount == "2" && a0.WriteStepCount == "0" &&
              a0.ActionDigest == "actdigest-0123456789abcdef", "my action first fields");
        var a1 = view.Actions[1];
        check(a1.Id == "" && a1.Name == "7" && a1.Version == "\"2\"" && a1.StepCount == "0" &&
              a1.WriteStepCount == "true" && a1.ActionDigest == "", "my action null/string/number fallback semantics");
        var a2 = view.Actions[2];
        check(a2.Id == "ma_last" && a2.Name == "q" && a2.Version == "?" && a2.StepCount == "\"3\"" &&
              a2.WriteStepCount == "{\"a\":1}" && a2.ActionDigest == "123",
            "my action missing/object fallback semantics");

        var empty = CommandPaletteViewParser.MyActions(Resp("{}"));
        check(empty is not null && empty.Actions.Count == 0 && empty.Shown == 0 &&
              empty.Total == "0" && empty.InvalidCount == "0" && empty.ListDigest == "",
            "my actions missing fields default 0/empty");
        var nonArray = CommandPaletteViewParser.MyActions(Resp("{\"actions\":\"no\",\"total\":2}"));
        check(nonArray is not null && nonArray.Actions.Count == 0 && nonArray.Total == "2",
            "my actions non-array actions yields empty");
        var nullListDigest = CommandPaletteViewParser.MyActions(Resp("{\"list_digest\":null,\"total\":null,\"invalid_count\":null}"));
        check(nullListDigest is not null && nullListDigest.ListDigest == "" && nullListDigest.Total == "0" &&
              nullListDigest.InvalidCount == "0", "my actions null list fields fall back");
        check(CommandPaletteViewParser.MyActions(Resp("[]")) is null, "my actions non-object root returns null");
        check(CommandPaletteViewParser.MyActions(Resp("null")) is null, "my actions JSON null root returns null");
        check(CommandPaletteViewParser.MyActions(new CoreResponse(true, 0, null, null)) is null,
            "my actions null Result returns null");
        var fallback = new CommandPaletteMyActionsView();
        check(fallback.Actions.Count == 0 && fallback.Shown == 0 && fallback.Total == "0" &&
              fallback.InvalidCount == "0" && fallback.ListDigest == "", "my actions default view mirrors legacy null res");
    }

    private static void TextSemantics(Action<bool, string> check)
    {
        var response = Resp("""
            {"s":"hi","n":3,"b":true,"o":{"a":1},"a":[1,2],"z":null,"empty":""}
            """);
        var element = JsonSerializer.SerializeToElement(response.Result);
        var legacy = response.Result as JsonObject;
        foreach (var name in new[] { "s", "n", "b", "o", "a", "z", "empty", "missing" })
        {
            Eq(check, CommandPaletteText.Trimmed(element, name), LegacyTrim(legacy?[name]),
                "Trimmed equals legacy Trim(ToJsonString) for " + name);
            Eq(check, CommandPaletteText.RawOr(element, name, "FALLBACK"), LegacyRaw(legacy?[name], "FALLBACK"),
                "RawOr equals legacy ToJsonString fallback for " + name);
        }
        check(CommandPaletteText.Property(element, "missing") is null, "Property missing returns null");
        check(CommandPaletteText.ArrayItems(element, "a").Count == 2, "ArrayItems reads array elements");
        check(CommandPaletteText.ArrayItems(element, "o").Count == 0, "ArrayItems non-array empty");
        check(CommandPaletteText.Root(new CoreResponse(true, 0, null, null)) is null, "Root null Result returns null");
        check(CommandPaletteText.Root(Resp("[]")) is null, "Root non-object returns null");
    }

    private static void PlanPayload(Action<bool, string> check)
    {
        const string text = "{\"schema\":\"nf-agent-plan/1\",\"steps\":[{\"id\":\"s0\",\"tool\":\"ui.navigate\"}],\"goal\":\"g\"}";
        var draft = CommandPalettePlanJson.Parse(text);
        check(draft is not null, "plan object parsed");
        if (draft is not null)
        {
            var legacy = JsonNode.Parse(text) as JsonObject;
            check(legacy is not null, "legacy plan object parsed");
            var plan = CommandPalettePlanJson.PlanObject(draft);
            check(legacy is not null && JsonNode.DeepEquals(legacy, plan), "plan payload equals legacy JsonNode.Parse object");
            check(ReferenceEquals(draft.Node, plan), "plan payload returns parsed node without copy");
            var withSpace = CommandPalettePlanJson.Parse("  " + text + "\n");
            check(withSpace is not null && JsonNode.DeepEquals(plan, CommandPalettePlanJson.PlanObject(withSpace)),
                "plan parse tolerates surrounding whitespace");
        }
        var emptyObject = CommandPalettePlanJson.Parse("{}");
        check(emptyObject is not null, "plan empty object parsed");
        check(CommandPalettePlanJson.Parse("[]") is null, "plan array root returns null");
        check(CommandPalettePlanJson.Parse("null") is null, "plan JSON null root returns null");
        check(CommandPalettePlanJson.Parse("42") is null, "plan number root returns null");
        check(CommandPalettePlanJson.Parse("\"text\"") is null, "plan string root returns null");
        check(Throws<JsonException>(() => CommandPalettePlanJson.Parse("{bad")), "plan malformed JSON throws JsonException");
        check(Throws<JsonException>(() => CommandPalettePlanJson.Parse("")), "plan empty text throws JsonException");
        check(Throws<JsonException>(() => CommandPalettePlanJson.Parse("   ")), "plan whitespace text throws JsonException");
        check(Throws<JsonException>(() => CommandPalettePlanJson.Parse("[1,]")), "plan trailing comma throws JsonException");
        check(Throws<ArgumentNullException>(() => CommandPalettePlanJson.PlanObject(null!)), "plan object null draft throws");

        var compiled = CommandPlanCompiler.Compile(new[] { "library.home", "system.settings" });
        var planText = CommandPalettePlanJson.PlanText(compiled);
        Eq(check, planText, compiled.ToJsonString(), "plan text equals legacy Compile(routes).ToJsonString()");
        check(planText.Contains("nf-agent-plan/1") && planText.Contains("library.home") &&
              planText.Contains("system.settings"), "plan text keeps compiled route content");
        check(Throws<ArgumentNullException>(() => CommandPalettePlanJson.PlanText(null!)), "plan text null object throws");
    }

    private static void ViewModelState(Action<bool, string> check)
    {
        var vm = new CommandPalettePageViewModel();
        check(vm.Catalog is null && vm.ShownCapabilities.Count == 0 && !vm.FillingCapabilities,
            "command palette view model initial empty");
        check(Throws<ArgumentNullException>(() => vm.AcceptCatalog(null!)), "view model AcceptCatalog rejects null");
        var catalog = CapabilityCatalog.LoadDefault();
        vm.AcceptCatalog(catalog);
        check(ReferenceEquals(vm.Catalog, catalog), "view model AcceptCatalog stores catalog");

        vm.SearchCapabilities("");
        check(vm.ShownCapabilities.Count == catalog.Entries.Count, "view model empty query shows all entries");
        vm.SearchCapabilities("canonical");
        var expected = catalog.Search("canonical");
        check(vm.ShownCapabilities.Count == expected.Count && vm.ShownCapabilities.Count > 0,
            "view model search matches catalog Search count");
        if (vm.ShownCapabilities.Count > 0)
        {
            check(vm.CapabilityAt(0).Name == expected[0].Name && vm.CapabilityAt(0).Risk == expected[0].Risk,
                "view model CapabilityAt returns matching entry");
        }
        vm.SearchCapabilities("zzzz-no-such-capability-zzzz");
        check(vm.ShownCapabilities.Count == 0, "view model no-match search yields empty");

        vm.BeginCapabilities();
        check(vm.FillingCapabilities, "view model BeginCapabilities sets filling");
        vm.EndCapabilities();
        check(!vm.FillingCapabilities, "view model EndCapabilities clears filling");

        vm.ClearCatalog();
        check(vm.Catalog is null && vm.ShownCapabilities.Count == 0, "view model ClearCatalog clears catalog and shown");
        vm.SearchCapabilities("canonical");
        check(vm.ShownCapabilities.Count == 0, "view model search without catalog stays empty");
    }
}
