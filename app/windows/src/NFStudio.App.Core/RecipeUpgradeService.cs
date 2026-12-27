using System.Security.Cryptography;
using System.Text;
using System.Text.Json.Nodes;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core;

/// <summary>
/// V6-18 做法升级与迁移 Studio 控制面：薄桥接 core op（recipe-diff / recipe-upgrades /
/// recipe-migration-preview|migrate|stay|rollback|list|show|verify）。与 CLI/MCP 同一 Rust 核心、
/// 同一 diff_digest / migration_digest；不在 C# 另造 diff 或迁移规则。写操作必须显式 confirm+reason，
/// 旧 order revision / 旧 recipe 永不原地改（迁移产新 revision；回滚追加 reverse 记录+新 revision）。
/// </summary>
public sealed class RecipeUpgradeService
{
    private readonly CoreNative _client;
    private readonly string _home;
    public string Root => _home;

    public RecipeUpgradeService(CoreNative client, string? home = null)
    {
        _client = client;
        _home = home ?? HomePaths.DataHome();
    }

    private static string S(JsonNode? node)
    {
        if (node is null) return "";
        try { return node.GetValue<string>() ?? ""; } catch { return node.ToJsonString(); }
    }

    private static CoreResponse Err(string code, string message, string fix, int exit = 3) =>
        new(false, exit, null, new CoreError(code, message, fix, exit));

    private string? CanonicalDigest(JsonObject doc)
    {
        var canon = _client.Call(CoreOps.op_canonical, new JsonObject { ["value"] = doc.DeepClone() });
        if (!canon.Ok) return null;
        var text = S(canon.Result?["canonical"]);
        if (text.Length == 0) return null;
        return Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(text))).ToLowerInvariant();
    }

    /// <summary>按 id + canonical digest 在 &lt;home&gt;/recipes/*.json 精确找 recipe 快照（不猜版本）。</summary>
    public JsonObject? RecipeByDigest(string recipeId, string digest)
    {
        var dir = Path.Combine(_home, "recipes");
        if (recipeId.Length == 0 || digest.Length == 0 || !Directory.Exists(dir)) return null;
        foreach (var f in Directory.EnumerateFiles(dir, "*.json").OrderBy(x => x))
        {
            try
            {
                var n = JsonNode.Parse(File.ReadAllText(f)) as JsonObject;
                if (n is null || S(n["id"]) != recipeId) continue;
                if (CanonicalDigest(n) == digest) return n;
            }
            catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
        }
        return null;
    }

    private static bool AddOptionalDoc(JsonObject req, string key, string? path, out CoreResponse? error)
    {
        error = null;
        if (string.IsNullOrWhiteSpace(path)) return true;
        var p = path.Trim();
        if (!File.Exists(p))
        {
            error = Err("NF-E-004", CoreUxText.Get("UxCode_CoreB_RecipeUpgrade_001") + p, CoreUxText.Get("UxCode_CoreB_RecipeUpgrade_002") + key + CoreUxText.Get("UxCode_CoreB_RecipeUpgrade_003"));
            return false;
        }
        try
        {
            var node = JsonNode.Parse(File.ReadAllText(p));
            if (node is not JsonObject obj)
            {
                error = Err("NF-MIG-001", key + CoreUxText.Get("UxCode_CoreB_RecipeUpgrade_004"), CoreUxText.Get("UxCode_CoreB_RecipeUpgrade_005"));
                return false;
            }
            req[key] = obj.DeepClone();
            return true;
        }
        catch (Exception ex)
        {
            error = Err("NF-MIG-001", key + CoreUxText.Get("UxCode_CoreB_RecipeUpgrade_006") + ex.Message, CoreUxText.Get("UxCode_CoreB_RecipeUpgrade_007"));
            return false;
        }
    }

    private static bool AddParameters(JsonObject req, string? parametersJson, out CoreResponse? error)
    {
        error = null;
        var raw = (parametersJson ?? "").Trim();
        if (raw.Length == 0) return true;
        try
        {
            var node = JsonNode.Parse(raw);
            if (node is not JsonObject obj) { error = Err("NF-MIG-025", CoreUxText.Get("UxCode_CoreB_RecipeUpgrade_008"), CoreUxText.Get("UxCode_CoreB_RecipeUpgrade_009")); return false; }
            req["parameters"] = obj.DeepClone();
            return true;
        }
        catch (Exception ex)
        {
            error = Err("NF-MIG-025", CoreUxText.Get("UxCode_CoreB_RecipeUpgrade_010") + ex.Message, CoreUxText.Get("UxCode_CoreB_RecipeUpgrade_009"));
            return false;
        }
    }


    /// <summary>只读 version diff（nf-recipe-diff/1）：按 digest 精确取两版 recipe 后调 recipe-diff。</summary>
    public CoreResponse Diff(string recipeId, string fromDigest, string toDigest)
    {
        var from = RecipeByDigest(recipeId, fromDigest);
        var to = RecipeByDigest(recipeId, toDigest);
        if (from is null || to is null)
            return Err("NF-MIG-007", CoreUxText.Format("UxCode_CoreB_RecipeUpgrade_011", recipeId), CoreUxText.Get("UxCode_CoreB_RecipeUpgrade_012"));
        return _client.CallOp(CoreOps.op_recipe_diff, new JsonObject { ["from"] = from.DeepClone(), ["to"] = to.DeepClone() });
    }

    /// <summary>只读升级候选 + 受影响旧单（nf-recipe-upgrades/1；旧单不自动升级）。</summary>
    public CoreResponse Upgrades(string? recipeId = null)
    {
        var req = new JsonObject { ["root"] = _home };
        if (!string.IsNullOrWhiteSpace(recipeId)) req["recipe_id"] = recipeId.Trim();
        return _client.CallOp(CoreOps.op_recipe_upgrades, req);
    }

    /// <summary>只读迁移预览（nf-recipe-migration/1 state=preview；不写盘）。</summary>
    public CoreResponse Preview(string orderId, JsonObject newRecipe, string? parametersJson = null,
        string? planPath = null, string? inventoryPath = null, int? revision = null)
    {
        var req = new JsonObject
        {
            ["root"] = _home, ["order_id"] = orderId ?? "", ["new_recipe"] = newRecipe.DeepClone(),
            ["at"] = DateTimeOffset.UtcNow.ToString("O"),
        };
        if (revision.HasValue) req["revision"] = revision.Value;
        if (!AddParameters(req, parametersJson, out var e1)) return e1!;
        if (!AddOptionalDoc(req, "plan", planPath, out var e2)) return e2!;
        if (!AddOptionalDoc(req, "inventory", inventoryPath, out var e3)) return e3!;
        return _client.CallOp(CoreOps.op_recipe_migration_preview, req);
    }

    /// <summary>只读回滚预览：对已 applied 的迁移记录，给出反向 diff + 恢复后的参数校验 + migration_digest。</summary>
    public CoreResponse RollbackPreview(string migrationId, string? planPath = null, string? inventoryPath = null)
    {
        var req = new JsonObject { ["root"] = _home, ["migration_id"] = migrationId ?? "", ["at"] = DateTimeOffset.UtcNow.ToString("O") };
        if (!AddOptionalDoc(req, "plan", planPath, out var e2)) return e2!;
        if (!AddOptionalDoc(req, "inventory", inventoryPath, out var e3)) return e3!;
        return _client.CallOp(CoreOps.op_recipe_migration_preview, req);
    }

    private CoreResponse MigrationWrite(string op, string orderId, JsonObject newRecipe, string? expectedDigest,
        bool confirm, string? reason, string? by, string? parametersJson, string? planPath, string? inventoryPath, int? revision)
    {
        var req = new JsonObject
        {
            ["root"] = _home, ["order_id"] = orderId ?? "", ["new_recipe"] = newRecipe.DeepClone(),
            ["expected_preview_digest"] = expectedDigest ?? "", ["confirm"] = confirm,
            ["reason"] = reason ?? "", ["by"] = string.IsNullOrWhiteSpace(by) ? "user" : by.Trim(),
            ["at"] = DateTimeOffset.UtcNow.ToString("O"),
        };
        if (revision.HasValue) req["revision"] = revision.Value;
        if (!AddParameters(req, parametersJson, out var e1)) return e1!;
        if (!AddOptionalDoc(req, "plan", planPath, out var e2)) return e2!;
        if (!AddOptionalDoc(req, "inventory", inventoryPath, out var e3)) return e3!;
        return _client.CallOp(op, req);
    }

    /// <summary>显式迁移（confirm+reason+expected_preview_digest）：产新 revision + applied 记录；旧 rev/旧 recipe 保留。</summary>
    public CoreResponse Apply(string orderId, JsonObject newRecipe, string? expectedDigest, bool confirm,
        string? reason, string? by = "user", string? parametersJson = null, string? planPath = null,
        string? inventoryPath = null, int? revision = null) =>
        MigrationWrite("recipe-migration-migrate", orderId, newRecipe, expectedDigest, confirm, reason, by,
            parametersJson, planPath, inventoryPath, revision);

    /// <summary>显式继续旧版：只写 rejected(stay) 记录；旧单/旧 recipe 零改、不写新 revision。</summary>
    public CoreResponse Stay(string orderId, JsonObject newRecipe, string? expectedDigest, bool confirm,
        string? reason, string? by = "user", string? parametersJson = null, string? planPath = null,
        string? inventoryPath = null, int? revision = null) =>
        MigrationWrite("recipe-migration-stay", orderId, newRecipe, expectedDigest, confirm, reason, by,
            parametersJson, planPath, inventoryPath, revision);

    /// <summary>显式回滚：追加 reverse 记录 + 新 revision（恢复旧基线）；旧 M1 保留并标 rolled_back。</summary>
    public CoreResponse Rollback(string migrationId, bool confirm, string? reason, string? by = "user",
        string? expectedDigest = null, string? planPath = null, string? inventoryPath = null)
    {
        var req = new JsonObject
        {
            ["root"] = _home, ["migration_id"] = migrationId ?? "", ["confirm"] = confirm,
            ["reason"] = reason ?? "", ["by"] = string.IsNullOrWhiteSpace(by) ? "user" : by.Trim(),
            ["at"] = DateTimeOffset.UtcNow.ToString("O"),
        };
        if (!string.IsNullOrWhiteSpace(expectedDigest)) req["expected_preview_digest"] = expectedDigest.Trim();
        if (!AddOptionalDoc(req, "plan", planPath, out var e2)) return e2!;
        if (!AddOptionalDoc(req, "inventory", inventoryPath, out var e3)) return e3!;
        return _client.CallOp(CoreOps.op_recipe_migration_rollback, req);
    }

    /// <summary>只读迁移/继续/回滚记录列表。</summary>
    public CoreResponse List(string? orderId = null)
    {
        var req = new JsonObject { ["root"] = _home };
        if (!string.IsNullOrWhiteSpace(orderId)) req["order_id"] = orderId.Trim();
        return _client.CallOp(CoreOps.op_recipe_migration_list, req);
    }

    public CoreResponse Show(string migrationId) =>
        _client.CallOp(CoreOps.op_recipe_migration_show, new JsonObject { ["root"] = _home, ["migration_id"] = migrationId ?? "" });

    /// <summary>只读复核迁移记录：digest 复算、diff 重算、旧/新 revision、回滚链与旧基线一致。</summary>
    public CoreResponse Verify(string migrationId) =>
        _client.CallOp(CoreOps.op_recipe_migration_verify, new JsonObject { ["root"] = _home, ["migration_id"] = migrationId ?? "" });
}
