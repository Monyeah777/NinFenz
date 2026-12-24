using System.Security.Cryptography;
using System.Text;
using System.Text.Json.Nodes;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core;

/// <summary>V6-08 Studio 面：读 &lt;datahome&gt;/recipes/*.json，经核心 recipe-card 派生卡（只读）；「跑这个」只建 draft。</summary>
public sealed class RecipeCardService
{
    private readonly CoreNative _client;
    private readonly string _home;

    public RecipeCardService(CoreNative client, string? home = null)
    {
        _client = client;
        _home = home ?? HomePaths.DataHome();
    }

    private static string S(JsonNode? node)
    {
        if (node is null) return "";
        try { return node.GetValue<string>() ?? ""; } catch { return ""; }
    }

    private static JsonObject? FindDoc(string dir, string id)
    {
        if (id.Length == 0 || !Directory.Exists(dir)) return null;
        foreach (var f in Directory.EnumerateFiles(dir, "*.json").OrderBy(x => x))
        {
            try
            {
                var n = JsonNode.Parse(File.ReadAllText(f)) as JsonObject;
                if (n is not null && S(n["id"]) == id) return n;
            }
            catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
        }
        return null;
    }

    private JsonObject? LoadRecipe(string recipeId)
    {
        var dir = Path.Combine(_home, "recipes");
        if (!Directory.Exists(dir)) return null;
        foreach (var f in Directory.EnumerateFiles(dir, "*.json").OrderBy(x => x))
        {
            try
            {
                var n = JsonNode.Parse(File.ReadAllText(f)) as JsonObject;
                if (n is not null && S(n["id"]) == recipeId) return n;
            }
            catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
        }
        return null;
    }

    /// <summary>recipe id → core recipe-card（spec/graph 从 &lt;home&gt;/specs、&lt;home&gt;/graphs 按 id 解析；无证据 → blocked）。</summary>
    public CoreResponse CardForRecipe(string recipeId)
    {
        var recipe = LoadRecipe(recipeId);
        if (recipe is null)
            return new CoreResponse(false, 1, null, new CoreError("NF-CARD-008", "找不到 recipe: " + recipeId,
                "检查 <datahome>/recipes/*.json", 1));
        var req = new JsonObject { ["recipe"] = recipe.DeepClone() };
        var refs = recipe["refs"] as JsonObject;
        var specId = S(refs?["spec"]?["id"]);
        var graphId = S(refs?["graph"]?["id"]);
        var spec = FindDoc(Path.Combine(_home, "specs"), specId);
        var graph = FindDoc(Path.Combine(_home, "graphs"), graphId);
        if (spec is not null) req["spec"] = spec.DeepClone();
        if (graph is not null) req["graph"] = graph.DeepClone();
        // 可选 example 证据：<home>/recipe-examples/<recipe_id>.json {example, example_results}
        var evPath = Path.Combine(_home, "recipe-examples", recipeId + ".json");
        if (File.Exists(evPath))
        {
            try
            {
                var ev = JsonNode.Parse(File.ReadAllText(evPath)) as JsonObject;
                if (ev?["example"] is JsonObject e) req["example"] = e.DeepClone();
                if (ev?["example_results"] is JsonArray er) req["example_results"] = er.DeepClone();
            }
            catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
        }
        req["now"] = DateTimeOffset.UtcNow.ToString("O");
        return _client.Call(CoreOps.op_recipe_card, req);
    }

    /// <summary>「跑这个」正门：recipe → core order-new 建 draft（不 release / 不 run；缺输入留给 can-build）。</summary>
    public CoreResponse StartDraft(string recipeId, string? title = null)
    {
        var recipe = LoadRecipe(recipeId);
        if (recipe is null)
            return new CoreResponse(false, 1, null, new CoreError("NF-CARD-008", "找不到 recipe: " + recipeId,
                "检查 <datahome>/recipes/*.json", 1));
        var refs = recipe["refs"] as JsonObject;
        var spec = FindDoc(Path.Combine(_home, "specs"), S(refs?["spec"]?["id"]));
        var canon = _client.Call(CoreOps.op_canonical, new JsonObject { ["value"] = recipe.DeepClone() });
        var recipeDigest = canon.Ok ? S(canon.Result?["canonical"]) : "";
        // canonical 文本不是 digest；用 canonical 内容 sha256（与 Python/C# 侧 canonical digest 无关，recipe_ref 只要求稳定摘要）。
        if (canon.Ok) recipeDigest = Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(recipeDigest))).ToLowerInvariant();
        var form = S(recipe["form"]); if (form.Length == 0) form = "longform";
        var patch = new JsonObject
        {
            ["recipe"] = new JsonObject { ["id"] = S(recipe["id"]), ["version"] = S(recipe["version"]), ["digest"] = recipeDigest },
            ["targets"] = new JsonArray { new JsonObject { ["form"] = form, ["format"] = "md", ["profile"] = "default", ["required"] = true } },
        };
        if (spec is not null && spec["slots"] is JsonArray slots)
        {
            var inputs = new JsonArray();
            foreach (var sn in slots)
            {
                if (sn is not JsonObject s) continue;
                var sid = S(s["id"]); if (sid.Length == 0) continue;
                var k = S(s["kind"]); if (k != "file" && k != "text" && k != "dataset" && k != "url") k = "text";
                inputs.Add(new JsonObject { ["slot"] = sid, ["uri"] = null, ["digest"] = null, ["kind"] = k });
            }
            if (inputs.Count > 0) patch["inputs"] = inputs;
        }
        var ordersDir = Path.Combine(_home, "orders");
        Directory.CreateDirectory(ordersDir);
        string id = "";
        for (var attempt = 0; attempt < 8; attempt++)
        {
            var stamp = DateTimeOffset.UtcNow.ToString("yyyyMMdd-HHmmss");
            var hex = Convert.ToHexString(RandomNumberGenerator.GetBytes(3)).ToLowerInvariant();
            id = $"po_{stamp}-{hex}";
            if (!File.Exists(Path.Combine(ordersDir, id + ".json"))) break;
        }
        if (File.Exists(Path.Combine(ordersDir, id + ".json")))
            return new CoreResponse(false, 2, null, new CoreError("NF-E-004", "无法生成唯一生产单 id", "稍后重试", 2));
        var req = new JsonObject
        {
            ["id"] = id, ["title"] = string.IsNullOrWhiteSpace(title) ? S(recipe["title"]) : title,
            ["at"] = DateTimeOffset.UtcNow.ToString("O"), ["actor"] = "user", ["patch"] = patch,
            // V6-29：order-new 必选已注册 delivery_form（recipe.form 是形态 id；缺省 longform）。
            ["delivery_form"] = form,
        };
        var made = _client.Call(CoreOps.op_order_new, req);
        if (!made.Ok) return made;
        var madeResult = made.Result.Require();
        var order = made.Result?["order"] as JsonObject;
        if (order is null)
            return new CoreResponse(false, 4, null, new CoreError("NF-E-002", "order-new 未返回 order", "检查核心版本", 4));
        var canon2 = _client.Call(CoreOps.op_canonical, new JsonObject { ["value"] = order.DeepClone() });
        if (!canon2.Ok) return canon2;
        var text = S(canon2.Result?["canonical"]);
        if (text.Length == 0)
            return new CoreResponse(false, 4, null, new CoreError("NF-E-002", "canonical 未返回 canonical", "检查核心版本", 4));
        var path = Path.Combine(ordersDir, id + ".json");
        AtomicFile.WriteAllText(path, text, new UTF8Encoding(false));
        var result = madeResult.DeepClone() as JsonObject ?? new JsonObject();
        result["path"] = path;
        return new CoreResponse(true, 0, result, null);
    }
}
