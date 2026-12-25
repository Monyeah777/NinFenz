using System.Text.Json.Nodes;
using NFStudio.App.Core;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>G-04：RecipeCardService 真实行为测试——真核心 recipe-card / order-new / canonical，临时数据根隔离。</summary>
internal static class RecipeCardServiceTests
{
    private static JsonObject Slot(string id, string kind) => new()
    {
        ["id"] = id, ["name"] = "槽 " + id, ["section"] = "SEC-01", ["kind"] = kind, ["required"] = true,
        ["constraints"] = new JsonArray(), ["examples"] = new JsonArray(), ["acceptance"] = new JsonArray(),
    };

    private static JsonObject Spec(string id, params (string Id, string Kind)[] slots)
    {
        var arr = new JsonArray();
        var ids = new JsonArray();
        foreach (var s in slots) { arr.Add(Slot(s.Id, s.Kind)); ids.Add(s.Id); }
        return new JsonObject
        {
            ["schema"] = "nf-md-spec/1", ["id"] = id, ["title"] = "演示规范", ["domain"] = "demo",
            ["version"] = "1.0.0", ["heading_level"] = 2,
            ["sections"] = new JsonArray(new JsonObject
            {
                ["id"] = "SEC-01", ["title"] = "开场", ["order"] = 1, ["required"] = true, ["slots"] = ids,
            }),
            ["slots"] = arr, ["constraints"] = new JsonArray(), ["acceptance"] = new JsonArray(), ["references"] = new JsonArray(),
        };
    }

    private static JsonObject Graph(string id) => new()
    {
        ["schema"] = "nf-pipeline-graph/2", ["id"] = id, ["version"] = "1.0.0", ["title"] = "demo graph",
        ["nodes"] = new JsonArray(), ["edges"] = new JsonArray(),
    };

    private static JsonObject Recipe(CoreNative client, string id, string title, string form, JsonObject? spec, JsonObject? graph)
    {
        var refs = new JsonObject
        {
            ["pack"] = new JsonObject { ["id"] = "demo-pack", ["version"] = "1.0.0", ["tree"] = CoreTestSupport.Hex('c') },
            ["graph"] = new JsonObject
            {
                ["id"] = graph?["id"]?.GetValue<string>() ?? "missing-graph", ["version"] = "1.0.0",
                ["digest"] = graph is null ? CoreTestSupport.Hex('b') : CoreTestSupport.CanonicalDigest(client, graph),
            },
            ["spec"] = new JsonObject
            {
                ["id"] = spec?["id"]?.GetValue<string>() ?? "missing-spec", ["version"] = "1.0.0",
                ["digest"] = spec is null ? CoreTestSupport.Hex('a') : CoreTestSupport.CanonicalDigest(client, spec),
            },
        };
        var r = new JsonObject
        {
            ["schema"] = "nf-recipe/1", ["id"] = id, ["version"] = "1.0.0", ["title"] = title,
            ["refs"] = refs, ["output_presets"] = new JsonArray("md-default"),
        };
        if (!string.IsNullOrEmpty(form)) r["form"] = form;
        return r;
    }

    private static string PathOf(JsonObject doc, string root) => System.IO.Path.Combine(root, doc["id"]!.GetValue<string>() + ".json");

    public static void Run(Action<bool, string> check)
    {
        var client = CoreTestSupport.TryLoad();
        if (client is null)
        {
            if (CoreTestSupport.LoadError is { } loadErr) check(false, "g04.recipe native core load: " + loadErr);
            var bareHome = CoreTestSupport.NewHome("recipe-bare");
            try
            {
                var bare = new RecipeCardService(null!, bareHome);
                var cm = bare.CardForRecipe("rcp-missing");
                check(!cm.Ok && cm.Error?.Code == "NF-CARD-008" && cm.Exit == 1, "g04.recipe missing recipe without core");
                var sm = bare.StartDraft("rcp-missing");
                check(!sm.Ok && sm.Error?.Code == "NF-CARD-008", "g04.recipe start missing recipe without core");
            }
            finally { CoreTestSupport.TryDelete(bareHome); }
            return;
        }

        // A. 没有 recipes 目录 / 空 id / 找不到 recipe
        var aHome = CoreTestSupport.NewHome("recipe-empty");
        try
        {
            var svc = new RecipeCardService(client, aHome);
            var missing = svc.CardForRecipe("rcp-nope");
            check(!missing.Ok && missing.Error?.Code == "NF-CARD-008" && missing.Exit == 1
                && (missing.Error?.Message.Contains("rcp-nope") ?? false), "g04.recipe missing recipe");
            var missingStart = svc.StartDraft("rcp-nope");
            check(!missingStart.Ok && missingStart.Error?.Code == "NF-CARD-008", "g04.recipe start missing recipe");
            var emptyId = svc.CardForRecipe("");
            check(!emptyId.Ok && emptyId.Error?.Code == "NF-CARD-008", "g04.recipe empty recipe id not found");
        }
        finally { CoreTestSupport.TryDelete(aHome); }

        // B. 坏 recipe 文件被跳过、非字符串 id 被跳过、缺 refs 的 recipe 由核心拒绝
        var bHome = CoreTestSupport.NewHome("recipe-corrupt");
        try
        {
            CoreTestSupport.WriteText(System.IO.Path.Combine(bHome, "recipes", "a-bad.json"), "{bad");
            CoreTestSupport.WriteJson(System.IO.Path.Combine(bHome, "recipes", "b-numeric.json"), JsonNode.Parse("""{"id":123,"title":"num"}""")!);
            CoreTestSupport.WriteJson(System.IO.Path.Combine(bHome, "recipes", "c-other.json"),
                new JsonObject { ["id"] = "rcp-other", ["title"] = "Other", ["version"] = 123 });
            var svc = new RecipeCardService(client, bHome);
            var res = svc.CardForRecipe("rcp-other");
            check(!res.Ok && res.Error?.Code == "NF-E-002", "g04.recipe invalid recipe rejected by core [" + res.Error?.Code + "]");
            var start = svc.StartDraft("rcp-other");
            check(!start.Ok && start.Error is not null, "g04.recipe start invalid recipe version rejected [" + start.Error?.Code + "]");
        }
        finally { CoreTestSupport.TryDelete(bHome); }

        // C. 有效 recipe + spec + graph：blocked(无 example) → ready(verified example) → blocked(坏 shape/corrupt)
        var cHome = CoreTestSupport.NewHome("recipe-full");
        try
        {
            var spec = Spec("demo-spec", ("SLT-01", "text"), ("SLT-02", "text"), ("SLT-03", "text"));
            var graph = Graph("demo-graph");
            var recipe = Recipe(client, "rcp-demo", "演示做法", "longform", spec, graph);
            CoreTestSupport.WriteJson(System.IO.Path.Combine(cHome, "recipes", "rcp-demo.json"), recipe);
            CoreTestSupport.WriteJson(System.IO.Path.Combine(cHome, "specs", "demo-spec.json"), spec);
            CoreTestSupport.WriteJson(System.IO.Path.Combine(cHome, "graphs", "demo-graph.json"), graph);
            var svc = new RecipeCardService(client, cHome);

            var card = svc.CardForRecipe("rcp-demo");
            check(card.Ok && card.Result?["schema"]?.GetValue<string>() == "nf-recipe-card/1", "g04.recipe card schema [" + card.Error?.Code + " " + card.Error?.Message + "]");
            check(card.Ok && card.Result?["status"]?.GetValue<string>() == "blocked", "g04.recipe card without example is blocked");
            check(card.Ok && (card.Result?["inputs"] as JsonArray)?.Count == 3, "g04.recipe card inputs from spec slots");
            check(card.Ok && card.Result?["purpose"]?.GetValue<string>() == "演示规范", "g04.recipe card purpose from spec.title");
            check(card.Ok && (card.Result?["gaps"] as JsonArray)?.Any(g => g?["code"]?.GetValue<string>() == "NF-CARD-005") == true,
                "g04.recipe card reports unverified example gap");

            var input = new JsonObject { ["SLT-01"] = "法师", ["SLT-02"] = "塔", ["SLT-03"] = "正文内容。" };
            var expected = CoreTestSupport.Hex('e');
            var inputDigest = CoreTestSupport.CanonicalDigest(client, input);
            var ev = new JsonObject
            {
                ["example"] = new JsonObject { ["name"] = "standard", ["input"] = input.DeepClone(), ["expected_output_digest"] = expected },
                ["example_results"] = new JsonArray(new JsonObject
                {
                    ["name"] = "standard", ["input_digest"] = inputDigest, ["output_digest"] = expected,
                    ["ok"] = true, ["run_ref"] = "nf://order/po_x@1/run/r1-01",
                }),
            };
            var evPath = System.IO.Path.Combine(cHome, "recipe-examples", "rcp-demo.json");
            CoreTestSupport.WriteJson(evPath, ev);
            var readyCard = svc.CardForRecipe("rcp-demo");
            check(readyCard.Ok && readyCard.Result?["status"]?.GetValue<string>() == "ready"
                && readyCard.Result?["runnable"]?.GetValue<bool>() == true, "g04.recipe verified example makes card ready");

            CoreTestSupport.WriteJson(evPath, new JsonObject { ["example"] = "not-object", ["example_results"] = new JsonObject() });
            var blockedAgain = svc.CardForRecipe("rcp-demo");
            check(blockedAgain.Ok && blockedAgain.Result?["status"]?.GetValue<string>() == "blocked",
                "g04.recipe non-object example evidence ignored");

            CoreTestSupport.WriteText(evPath, "{bad");
            var corruptEv = svc.CardForRecipe("rcp-demo");
            check(corruptEv.Ok && corruptEv.Result?["status"]?.GetValue<string>() == "blocked",
                "g04.recipe corrupt example evidence ignored");

            // FindDoc 跳过坏 spec/graph JSON 后仍能找到正确文档
            CoreTestSupport.WriteText(System.IO.Path.Combine(cHome, "specs", "a-bad.json"), "{bad");
            CoreTestSupport.WriteText(System.IO.Path.Combine(cHome, "graphs", "a-bad.json"), "{bad");
            var afterBadDocs = svc.CardForRecipe("rcp-demo");
            check(afterBadDocs.Ok && afterBadDocs.Result?["status"]?.GetValue<string>() == "blocked",
                "g04.recipe corrupt spec/graph files skipped while searching");

            // D. StartDraft 真实调 core order-new/canonical 落 draft
            var start = svc.StartDraft("rcp-demo");
            var startPath = start.Result?["path"]?.GetValue<string>() ?? "";
            check(start.Ok && startPath.Length > 0 && File.Exists(startPath), "g04.recipe start draft path [" + start.Error?.Code + " " + start.Error?.Message + "]");
            if (startPath.Length > 0 && File.Exists(startPath))
            {
                var doc = CoreTestSupport.ReadObject(startPath);
                check(doc["schema"]?.GetValue<string>() == "nf-production-order/1" && doc["state"]?.GetValue<string>() == "draft",
                    "g04.recipe started order is draft");
                check(doc["title"]?.GetValue<string>() == "演示做法", "g04.recipe start title from recipe.title");
                check(doc["recipe"]?["id"]?.GetValue<string>() == "rcp-demo", "g04.recipe order.recipe.id bound");
                check((doc["recipe"]?["digest"]?.GetValue<string>()?.Length ?? 0) == 64, "g04.recipe order.recipe.digest is sha256 hex");
                check(doc["targets"]?[0]?["form"]?.GetValue<string>() == "longform", "g04.recipe target form from recipe.form");
                var inArr = doc["inputs"] as JsonArray;
                check(inArr?.Count == 3, "g04.recipe start inputs count from spec slots");
                check(inArr?.Select(i => i?["slot"]?.GetValue<string>()).SequenceEqual(new[] { "SLT-01", "SLT-02", "SLT-03" }) == true,
                    "g04.recipe start input slots follow spec order");
                check(inArr?.All(i => i?["kind"]?.GetValue<string>() == "text") == true, "g04.recipe start input kinds text");
            }

            var titled = svc.StartDraft("rcp-demo", "自定义标题");
            var titledPath = titled.Result?["path"]?.GetValue<string>() ?? "";
            check(titled.Ok && titledPath.Length > 0 && titledPath != startPath && File.Exists(titledPath), "g04.recipe start ignores unused default title when given");
            if (titledPath.Length > 0 && File.Exists(titledPath))
                check(CoreTestSupport.ReadObject(titledPath)["title"]?.GetValue<string>() == "自定义标题", "g04.recipe start uses explicit title");

            var blank = svc.StartDraft("rcp-demo", "   ");
            var blankPath = blank.Result?["path"]?.GetValue<string>() ?? "";
            check(blank.Ok && blankPath.Length > 0 && blankPath != titledPath, "g04.recipe start whitespace title falls back");
            if (blankPath.Length > 0 && File.Exists(blankPath))
                check(CoreTestSupport.ReadObject(blankPath)["title"]?.GetValue<string>() == "演示做法", "g04.recipe start whitespace title uses recipe.title");
        }
        finally { CoreTestSupport.TryDelete(cHome); }

        // E. slot kind 映射/跳过非对象与空 id / 无 slots / 空 slots / 缺 form 缺省 / 未注册 form 失败
        var eHome = CoreTestSupport.NewHome("recipe-kinds");
        try
        {
            var graph = Graph("demo-graph");
            var kindsSpec = Spec("kinds-spec", ("SLT-F", "file"), ("SLT-T", "text"), ("SLT-D", "dataset"), ("SLT-U", "url"), ("SLT-C", "code"));
            var kindsSlots = kindsSpec["slots"]!.AsArray();
            kindsSlots.Add(JsonNode.Parse("\"junk\""));
            kindsSlots.Add(new JsonObject { ["id"] = "", ["kind"] = "text" });
            var kindsRecipe = Recipe(client, "rcp-kinds", "Kinds", "cards", kindsSpec, graph);
            CoreTestSupport.WriteJson(System.IO.Path.Combine(eHome, "recipes", "rcp-kinds.json"), kindsRecipe);
            CoreTestSupport.WriteJson(System.IO.Path.Combine(eHome, "specs", "kinds-spec.json"), kindsSpec);
            CoreTestSupport.WriteJson(System.IO.Path.Combine(eHome, "graphs", "demo-graph.json"), graph);

            var noForm = Recipe(client, "rcp-noform", "NoForm", "", null, null);
            CoreTestSupport.WriteJson(System.IO.Path.Combine(eHome, "recipes", "rcp-noform.json"), noForm);
            var noSlots = Spec("noslots-spec");
            noSlots.Remove("slots");
            noSlots["id"] = "noslots-spec";
            noSlots["title"] = "NoSlots";
            CoreTestSupport.WriteJson(System.IO.Path.Combine(eHome, "specs", "noslots-spec.json"), noSlots);
            CoreTestSupport.WriteJson(System.IO.Path.Combine(eHome, "recipes", "rcp-noslots.json"),
                Recipe(client, "rcp-noslots", "NoSlots Recipe", "longform", noSlots, graph));

            var emptySlots = Spec("empty-spec");
            emptySlots["slots"] = new JsonArray();
            emptySlots["sections"] = new JsonArray();
            CoreTestSupport.WriteJson(System.IO.Path.Combine(eHome, "specs", "empty-spec.json"), emptySlots);
            CoreTestSupport.WriteJson(System.IO.Path.Combine(eHome, "recipes", "rcp-emptyslots.json"),
                Recipe(client, "rcp-emptyslots", "EmptySlots Recipe", "longform", emptySlots, graph));

            CoreTestSupport.WriteJson(System.IO.Path.Combine(eHome, "recipes", "rcp-otherform.json"),
                Recipe(client, "rcp-otherform", "Other Form", "other", null, null));

            var svc = new RecipeCardService(client, eHome);
            var ks = svc.StartDraft("rcp-kinds");
            var ksPath = ks.Result?["path"]?.GetValue<string>() ?? "";
            check(ks.Ok && ksPath.Length > 0 && File.Exists(ksPath), "g04.recipe start kinds draft [" + ks.Error?.Code + " " + ks.Error?.Message + "]");
            if (ksPath.Length > 0 && File.Exists(ksPath))
            {
                var kdoc = CoreTestSupport.ReadObject(ksPath);
                check(kdoc["targets"]?[0]?["form"]?.GetValue<string>() == "cards", "g04.recipe recipe.form cards to target form");
                var kin = kdoc["inputs"] as JsonArray;
                check(kin?.Count == 5, "g04.recipe skipped non-object/empty-id slots");
                check(kin?.Select(i => i?["slot"]?.GetValue<string>()).SequenceEqual(new[] { "SLT-F", "SLT-T", "SLT-D", "SLT-U", "SLT-C" }) == true,
                    "g04.recipe kinds slots keep spec order");
                check(kin?.Select(i => i?["kind"]?.GetValue<string>()).SequenceEqual(new[] { "file", "text", "dataset", "url", "text" }) == true,
                    "g04.recipe slot kind mapping with unknown kind to text");
            }

            var nf = svc.StartDraft("rcp-noform");
            var nfPath = nf.Result?["path"]?.GetValue<string>() ?? "";
            check(nf.Ok && nfPath.Length > 0 && File.Exists(nfPath), "g04.recipe start missing form uses default [" + nf.Error?.Code + " " + nf.Error?.Message + "]");
            if (nfPath.Length > 0 && File.Exists(nfPath))
                check(CoreTestSupport.ReadObject(nfPath)["targets"]?[0]?["form"]?.GetValue<string>() == "longform",
                    "g04.recipe missing form defaults to longform");

            var ns = svc.StartDraft("rcp-noslots");
            var nsPath = ns.Result?["path"]?.GetValue<string>() ?? "";
            check(ns.Ok && nsPath.Length > 0 && File.Exists(nsPath), "g04.recipe start spec without slots [" + ns.Error?.Code + " " + ns.Error?.Message + "]");
            if (nsPath.Length > 0 && File.Exists(nsPath))
                check((CoreTestSupport.ReadObject(nsPath)["inputs"] as JsonArray)?.Count == 0, "g04.recipe spec without slots yields no inputs");

            var es = svc.StartDraft("rcp-emptyslots");
            var esPath = es.Result?["path"]?.GetValue<string>() ?? "";
            check(es.Ok && esPath.Length > 0 && File.Exists(esPath), "g04.recipe start spec with empty slots [" + es.Error?.Code + " " + es.Error?.Message + "]");
            if (esPath.Length > 0 && File.Exists(esPath))
                check((CoreTestSupport.ReadObject(esPath)["inputs"] as JsonArray)?.Count == 0, "g04.recipe empty slots yields no inputs");

            var of = svc.StartDraft("rcp-otherform");
            check(!of.Ok && of.Error?.Code == "NF-DF-001", "g04.recipe unregistered form fails order-new [" + of.Error?.Code + " " + of.Error?.Message + "]");
        }
        finally { CoreTestSupport.TryDelete(eHome); }

        // F. 引用文档缺失时：card blocked（NF-CARD-002/003），start draft 仍可建（spec 缺失 → 无 inputs）
        var fHome = CoreTestSupport.NewHome("recipe-norefs");
        try
        {
            var loose = new JsonObject
            {
                ["schema"] = "nf-recipe/1", ["id"] = "rcp-loose", ["version"] = "1.0.0", ["title"] = "Loose", ["form"] = "longform",
                ["refs"] = new JsonObject
                {
                    ["pack"] = new JsonObject { ["id"] = "demo-pack", ["version"] = "1.0.0", ["tree"] = CoreTestSupport.Hex('c') },
                    ["spec"] = new JsonObject { ["id"] = "absent-spec", ["version"] = "1.0.0", ["digest"] = CoreTestSupport.Hex('a') },
                    ["graph"] = new JsonObject { ["id"] = "absent-graph", ["version"] = "1.0.0", ["digest"] = CoreTestSupport.Hex('b') },
                },
                ["output_presets"] = new JsonArray("md-default"),
            };
            CoreTestSupport.WriteJson(System.IO.Path.Combine(fHome, "recipes", "rcp-loose.json"), loose);
            var svc = new RecipeCardService(client, fHome);
            var card = svc.CardForRecipe("rcp-loose");
            check(card.Ok && card.Result?["status"]?.GetValue<string>() == "blocked", "g04.recipe unresolved refs card blocked [" + card.Error?.Code + " " + card.Error?.Message + "]");
            check((card.Result?["gaps"] as JsonArray)?.Any(g => g?["code"]?.GetValue<string>() == "NF-CARD-002") == true
                || (card.Result?["gaps"] as JsonArray)?.Any(g => g?["code"]?.GetValue<string>() == "NF-CARD-003") == true,
                "g04.recipe unresolved refs gaps mention missing spec/graph");
            var start = svc.StartDraft("rcp-loose");
            var startPath = start.Result?["path"]?.GetValue<string>() ?? "";
            check(start.Ok && startPath.Length > 0 && File.Exists(startPath), "g04.recipe start without resolvable spec still drafts [" + start.Error?.Code + " " + start.Error?.Message + "]");
            if (startPath.Length > 0 && File.Exists(startPath))
                check((CoreTestSupport.ReadObject(startPath)["inputs"] as JsonArray)?.Count == 0, "g04.recipe start without spec has no inputs");
        }
        finally { CoreTestSupport.TryDelete(fHome); }
    }
}
