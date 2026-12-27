using System.Security.Cryptography;
using System.Text;
using System.Text.Json.Nodes;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;
using JObj = System.Text.Json.Nodes.JsonObject;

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

    private static JObj? FindDoc(string dir, string id)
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

    private JObj? LoadRecipe(string recipeId)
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
            return new CoreResponse(false, 1, null, new CoreError("NF-CARD-008", CoreUxText.Get("UxCode_CoreB_RecipeCard_001") + recipeId,
                CoreUxText.Get("UxCode_CoreB_RecipeCard_002"), 1));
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
            return new CoreResponse(false, 1, null, new CoreError("NF-CARD-008", CoreUxText.Get("UxCode_CoreB_RecipeCard_001") + recipeId,
                CoreUxText.Get("UxCode_CoreB_RecipeCard_002"), 1));
        var (patch, form) = BuildDraftPatch(recipe);
        var ordersDir = Path.Combine(_home, "orders");
        Directory.CreateDirectory(ordersDir);
        string id = "";
        for (var attempt = 0; attempt < 8; attempt++)
        {
            id = NewOrderId();
            if (!File.Exists(Path.Combine(ordersDir, id + ".json"))) break;
        }
        if (File.Exists(Path.Combine(ordersDir, id + ".json")))
            return new CoreResponse(false, 2, null, new CoreError("NF-E-004", CoreUxText.Get("UxCode_CoreB_RecipeCard_003"), CoreUxText.Get("UxCode_CoreB_RecipeCard_004"), 2));
        var req = new JObj
        {
            ["id"] = id, ["title"] = string.IsNullOrWhiteSpace(title) ? S(recipe["title"]) : title,
            ["at"] = DateTimeOffset.UtcNow.ToString("O"), ["actor"] = "user", ["patch"] = patch,
            // V6-29：order-new 必选已注册 delivery_form（recipe.form 是形态 id；缺省 longform）。
            ["delivery_form"] = form,
        };
        var made = _client.Call(CoreOps.op_order_new, req);
        if (!made.Ok) return made;
        var madeResult = made.Result.Require();
        var order = made.Result?["order"] as JObj;
        if (order is null)
            return new CoreResponse(false, 4, null, new CoreError("NF-E-002", CoreUxText.Get("UxCode_CoreB_RecipeCard_005"), CoreUxText.Get("UxCode_CoreB_RecipeCard_006"), 4));
        var path = Path.Combine(ordersDir, id + ".json");
        var writeErr = WriteOrderCanonical(order, path);
        if (writeErr is not null) return writeErr;
        var result = madeResult.DeepClone() as JObj ?? new JObj();
        result["path"] = path;
        return new CoreResponse(true, 0, result, null);
    }

    private (JObj Patch, string Form) BuildDraftPatch(JObj recipe)
    {
        var refs = recipe["refs"] as JsonObject;
        var spec = FindDoc(Path.Combine(_home, "specs"), S(refs?["spec"]?["id"]));
        var canon = _client.Call(CoreOps.op_canonical, new JObj { ["value"] = recipe.DeepClone() });
        var canonical = canon.Ok ? S(canon.Result?["canonical"]) : "";
        // canonical 文本不是 digest；用 canonical 内容 sha256（与 Python/C# 侧 canonical digest 无关，recipe_ref 只要求稳定摘要）。
        var recipeDigest = RecipeDigestText(canonical, canon.Ok);
        var form = NormalizeDraftForm(S(recipe["form"]));
        var patch = new JObj
        {
            ["recipe"] = new JObj { ["id"] = S(recipe["id"]), ["version"] = S(recipe["version"]), ["digest"] = recipeDigest },
            ["targets"] = new JsonArray { new JObj { ["form"] = form, ["format"] = "md", ["profile"] = "default", ["required"] = true } },
        };
        var inputs = BuildDraftInputs(spec?["slots"] as JsonArray);
        if (inputs.Count > 0) patch["inputs"] = inputs;
        return (patch, form);
    }

    internal static string RecipeDigestText(string canonical, bool ok) =>
        ok ? Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(canonical))).ToLowerInvariant() : "";

    internal static string NormalizeDraftForm(string form) => form.Length == 0 ? "longform" : form;

    internal static string DraftSlotKind(string kind) =>
        kind is "file" or "text" or "dataset" or "url" ? kind : "text";

    internal static JsonArray BuildDraftInputs(JsonArray? slots)
    {
        var inputs = new JsonArray();
        if (slots is null) return inputs;
        foreach (var sn in slots)
        {
            if (sn is not JObj s) continue;
            var sid = S(s["id"]); if (sid.Length == 0) continue;
            inputs.Add(new JObj { ["slot"] = sid, ["uri"] = null, ["digest"] = null, ["kind"] = DraftSlotKind(S(s["kind"])) });
        }
        return inputs;
    }

    internal static string OrderIdCandidate(DateTimeOffset at, byte[] nonce) =>
        $"po_{at:yyyyMMdd-HHmmss}-{Convert.ToHexString(nonce).ToLowerInvariant()}";

    private static string NewOrderId() => OrderIdCandidate(DateTimeOffset.UtcNow, RandomNumberGenerator.GetBytes(3));

    private CoreResponse? WriteOrderCanonical(JObj order, string path)
    {
        var canon2 = _client.Call(CoreOps.op_canonical, new JObj { ["value"] = order.DeepClone() });
        if (!canon2.Ok) return canon2;
        var text = S(canon2.Result?["canonical"]);
        if (text.Length == 0)
            return new CoreResponse(false, 4, null, new CoreError("NF-E-002", CoreUxText.Get("UxCode_CoreB_RecipeCard_007"), CoreUxText.Get("UxCode_CoreB_RecipeCard_006"), 4));
        AtomicFile.WriteAllText(path, text, new UTF8Encoding(false));
        return null;
    }
}
