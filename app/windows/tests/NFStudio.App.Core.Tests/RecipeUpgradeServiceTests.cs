using System.Text.Json.Nodes;
using NFStudio.App.Core;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>G-04：RecipeUpgradeService 真实行为测试——真核心 canonical/recipe-diff/recipe-upgrades/migration-* 与 wrapper 的 JSON/文件校验分支，临时数据根隔离。</summary>
internal static class RecipeUpgradeServiceTests
{
    private static bool IsErr(CoreResponse r, string code, int exit) =>
        !r.Ok && r.Result is null && r.Error?.Code == code && r.Exit == exit && r.Error.Exit == exit;

    private static bool Envelope(CoreResponse r) => r.Ok ? r.Error is null && r.Result is not null : r.Error is not null;

    private static JsonObject Recipe(string title, string version)
    {
        return new JsonObject
        {
            ["schema"] = "nf-recipe/1", ["id"] = "rcp-g04", ["version"] = version, ["title"] = title,
            ["form"] = "longform",
            ["refs"] = new JsonObject
            {
                ["pack"] = new JsonObject { ["id"] = "demo-pack", ["version"] = "1.0.0", ["tree"] = CoreTestSupport.Hex('c') },
                ["graph"] = new JsonObject { ["id"] = "missing-graph", ["version"] = "1.0.0", ["digest"] = CoreTestSupport.Hex('b') },
                ["spec"] = new JsonObject { ["id"] = "missing-spec", ["version"] = "1.0.0", ["digest"] = CoreTestSupport.Hex('a') },
            },
            ["output_presets"] = new JsonArray("md-default"),
        };
    }

    public static void Run(Action<bool, string> check)
    {
        var client = CoreTestSupport.TryLoad();
        if (client is null)
        {
            if (CoreTestSupport.LoadError is { } loadErr) check(false, "g04.recupg native core load: " + loadErr);
            return;
        }

        var home = CoreTestSupport.NewHome("recupg");
        var defaultHome = CoreTestSupport.NewHome("recupg-def");
        var savedHome = Environment.GetEnvironmentVariable("NFSTUDIO_HOME");
        var envChanged = false;
        try
        {
            var svc = new RecipeUpgradeService(client, home);
            check(svc.Root == home, "g04.recupg explicit home exposed via Root");
            Environment.SetEnvironmentVariable("NFSTUDIO_HOME", defaultHome);
            envChanged = true;
            var defaultSvc = new RecipeUpgradeService(client);
            check(defaultSvc.Root == Path.GetFullPath(defaultHome) && Directory.Exists(defaultHome), "g04.recupg default home resolves NFSTUDIO_HOME");
            Environment.SetEnvironmentVariable("NFSTUDIO_HOME", savedHome);
            envChanged = false;

            // 无 recipes 目录：空 id/空 digest/目录缺失三种 None 分支。
            check(svc.RecipeByDigest("", CoreTestSupport.Hex('a')) is null, "g04.recupg RecipeByDigest empty id -> null");
            check(svc.RecipeByDigest("rcp-g04", "") is null, "g04.recupg RecipeByDigest empty digest -> null");
            check(svc.RecipeByDigest("rcp-g04", CoreTestSupport.Hex('a')) is null, "g04.recupg RecipeByDigest missing recipes dir -> null");

            // recipes 目录：坏 JSON / 非 object / 无 id / 数字 id（S catch）/ float（canonical 失败）/ 别的 id / 两版合法 recipe。
            var recipesDir = Path.Combine(home, "recipes");
            CoreTestSupport.WriteText(Path.Combine(recipesDir, "a-bad.json"), "{bad");
            CoreTestSupport.WriteText(Path.Combine(recipesDir, "b-array.json"), "[1,2,3]");
            CoreTestSupport.WriteJson(Path.Combine(recipesDir, "c-no-id.json"), new JsonObject { ["title"] = "no id" });
            CoreTestSupport.WriteJson(Path.Combine(recipesDir, "d-numeric-id.json"), new JsonObject { ["id"] = 123, ["v"] = 1 });
            CoreTestSupport.WriteJson(Path.Combine(recipesDir, "e-float.json"), new JsonObject { ["id"] = "rcp-g04", ["v"] = 1.5 });
            CoreTestSupport.WriteJson(Path.Combine(recipesDir, "f-other.json"), new JsonObject { ["id"] = "rcp-other" });
            var v1 = Recipe("G04 配方", "1.0.0");
            var v2 = Recipe("G04 配方新版", "1.1.0");
            CoreTestSupport.WriteJson(Path.Combine(recipesDir, "rcp-g04-v1.json"), v1);
            CoreTestSupport.WriteJson(Path.Combine(recipesDir, "rcp-g04-v2.json"), v2);
            var d1 = CoreTestSupport.CanonicalDigest(client, v1);
            var d2 = CoreTestSupport.CanonicalDigest(client, v2);
            check(d1.Length == 64 && d2.Length == 64 && d1 != d2, "g04.recupg real canonical digests differ for v1/v2");

            var found1 = svc.RecipeByDigest("rcp-g04", d1);
            check(found1 is not null && found1["version"]?.GetValue<string>() == "1.0.0" && found1["id"]?.GetValue<string>() == "rcp-g04",
                "g04.recupg RecipeByDigest exact id+digest returns v1 snapshot");
            var found2 = svc.RecipeByDigest("rcp-g04", d2);
            check(found2 is not null && found2["version"]?.GetValue<string>() == "1.1.0", "g04.recupg RecipeByDigest exact digest returns v2 snapshot");
            check(svc.RecipeByDigest("rcp-g04", CoreTestSupport.Hex('0')) is null, "g04.recupg RecipeByDigest wrong digest -> null");
            check(svc.RecipeByDigest("rcp-other", d1) is null, "g04.recupg RecipeByDigest wrong recipe id -> null");

            // Diff：两版精确 digest 命中 → 真核心 nf-recipe-diff/1；任一侧缺失 → NF-MIG-007。
            var diff = svc.Diff("rcp-g04", d1, d2);
            check(diff.Ok && diff.Result?["schema"]?.GetValue<string>() == "nf-recipe-diff/1"
                && diff.Result?["same"]?.GetValue<bool>() == false
                && diff.Result?["from"]?["digest"]?.GetValue<string>() == d1
                && diff.Result?["to"]?["digest"]?.GetValue<string>() == d2
                && diff.Result?["changes"] is JsonArray { Count: > 0 }
                && diff.Result?["severity"] is JsonObject,
                "g04.recupg Diff real recipe-diff between v1/v2 [" + diff.Error?.Code + " " + diff.Error?.Message + "]");
            var diffMissingFrom = svc.Diff("rcp-g04", CoreTestSupport.Hex('0'), d2);
            check(IsErr(diffMissingFrom, "NF-MIG-007", 3), "g04.recupg Diff missing from snapshot -> NF-MIG-007 exit 3");
            var diffMissingTo = svc.Diff("rcp-g04", d1, CoreTestSupport.Hex('1'));
            check(IsErr(diffMissingTo, "NF-MIG-007", 3), "g04.recupg Diff missing to snapshot -> NF-MIG-007 exit 3");

            // Upgrades：null / 空白 / 过滤 id 三种请求分支，真实 nf-recipe-upgrades/1。
            var up = svc.Upgrades();
            check(up.Ok && up.Result?["schema"]?.GetValue<string>() == "nf-recipe-upgrades/1"
                && up.Result?["scanned_recipes"]?.GetValue<int>() == 2 && up.Result?["items"] is JsonArray,
                "g04.recupg Upgrades scans both valid recipe snapshots [" + up.Error?.Code + "]");
            var upBlank = svc.Upgrades("   ");
            check(upBlank.Ok && upBlank.Result?["schema"]?.GetValue<string>() == "nf-recipe-upgrades/1", "g04.recupg Upgrades whitespace recipe id omitted");
            var upFilter = svc.Upgrades("  rcp-g04  ");
            check(upFilter.Ok && upFilter.Result?["schema"]?.GetValue<string>() == "nf-recipe-upgrades/1", "g04.recupg Upgrades trimmed recipe filter accepted");
            var upOther = svc.Upgrades("rcp-other");
            check(upOther.Ok && upOther.Result?["total"]?.GetValue<int>() == 0, "g04.recupg Upgrades unknown recipe filter -> zero items");

            // Preview / RollbackPreview / Apply / Stay / Rollback 共用的 JSON/文件校验分支素材。
            var missingPath = Path.Combine(home, "docs", "no-such.json");
            var badJsonPath = Path.Combine(home, "docs", "bad.json");
            CoreTestSupport.WriteText(badJsonPath, "{bad");
            var arrayPath = Path.Combine(home, "docs", "array.json");
            CoreTestSupport.WriteText(arrayPath, "[1,2,3]");
            var planPath = Path.Combine(home, "docs", "plan.json");
            CoreTestSupport.WriteJson(planPath, new JsonObject { ["steps"] = new JsonArray() });
            var inventoryPath = Path.Combine(home, "docs", "inventory.json");
            CoreTestSupport.WriteJson(inventoryPath, new JsonObject { ["packs"] = new JsonArray(), ["modules"] = new JsonArray(), ["assets"] = new JsonArray(), ["gates"] = new JsonArray(), ["recipes"] = new JsonArray() });

            // Preview：最小参数（null order / 无 parameters / 无 plan / 无 inventory / 无 revision）→ 核心失败但全部分支走过。
            var pvMin = svc.Preview(null!, v2, null, null, null, null);
            check(Envelope(pvMin), "g04.recupg Preview minimal args returns core envelope [" + pvMin.Error?.Code + "]");
            var pvMin2 = svc.Preview("po_missing", v2);
            check(Envelope(pvMin2), "g04.recupg Preview omitted optionals returns core envelope [" + pvMin2.Error?.Code + "]");
            var pvBadParams = svc.Preview("po_missing", v2, "{bad", planPath, inventoryPath, 1);
            check(IsErr(pvBadParams, "NF-MIG-025", 3) && (pvBadParams.Error?.Message.Contains("不是合法 JSON") ?? false),
                "g04.recupg Preview invalid parameters JSON -> NF-MIG-025 exit 3");
            var pvArrayParams = svc.Preview("po_missing", v2, "[1]", planPath, inventoryPath, 1);
            check(IsErr(pvArrayParams, "NF-MIG-025", 3) && (pvArrayParams.Error?.Message.Contains("必须是 JSON object") ?? false),
                "g04.recupg Preview non-object parameters -> NF-MIG-025 exit 3");
            var pvBlankParams = svc.Preview("po_missing", v2, "   ", missingPath, null, null);
            check(IsErr(pvBlankParams, "NF-E-004", 3) && (pvBlankParams.Error?.Message.Contains("文件不存在") ?? false),
                "g04.recupg Preview whitespace parameters + missing plan file -> NF-E-004 exit 3");
            var pvBadPlanJson = svc.Preview("po_missing", v2, "{\"a\":1}", badJsonPath, null, null);
            check(IsErr(pvBadPlanJson, "NF-MIG-001", 3) && (pvBadPlanJson.Error?.Message.StartsWith("plan 不是合法 JSON") ?? false),
                "g04.recupg Preview plan invalid JSON -> NF-MIG-001 exit 3");
            var pvArrayPlan = svc.Preview("po_missing", v2, "{}", arrayPath, null, null);
            check(IsErr(pvArrayPlan, "NF-MIG-001", 3) && (pvArrayPlan.Error?.Message.StartsWith("plan 顶层必须是 JSON object") ?? false),
                "g04.recupg Preview plan non-object -> NF-MIG-001 exit 3");
            var pvMissingInventory = svc.Preview("po_missing", v2, "{}", planPath, missingPath, null);
            check(IsErr(pvMissingInventory, "NF-E-004", 3) && (pvMissingInventory.Error?.Message.Contains("文件不存在") ?? false),
                "g04.recupg Preview missing inventory -> NF-E-004 exit 3");
            var pvBadInventoryJson = svc.Preview("po_missing", v2, "{}", planPath, badJsonPath, null);
            check(IsErr(pvBadInventoryJson, "NF-MIG-001", 3) && (pvBadInventoryJson.Error?.Message.StartsWith("inventory 不是合法 JSON") ?? false),
                "g04.recupg Preview inventory invalid JSON -> NF-MIG-001 exit 3");
            var pvArrayInventory = svc.Preview("po_missing", v2, "{}", planPath, arrayPath, null);
            check(IsErr(pvArrayInventory, "NF-MIG-001", 3) && (pvArrayInventory.Error?.Message.StartsWith("inventory 顶层必须是 JSON object") ?? false),
                "g04.recupg Preview inventory non-object -> NF-MIG-001 exit 3");
            var pvFull = svc.Preview("po_missing", v2, "{}", planPath, inventoryPath, 2);
            check(Envelope(pvFull), "g04.recupg Preview full args reaches core migration preview [" + pvFull.Error?.Code + "]");

            // RollbackPreview：migrationId null → ""；plan/inventory 三态错误 + 全参数核心返回。
            var rbMin = svc.RollbackPreview(null!);
            check(Envelope(rbMin), "g04.recupg RollbackPreview null migration id returns core envelope [" + rbMin.Error?.Code + "]");
            var rbMissingPlan = svc.RollbackPreview("rmg_missing", missingPath);
            check(IsErr(rbMissingPlan, "NF-E-004", 3), "g04.recupg RollbackPreview missing plan -> NF-E-004 exit 3");
            var rbBadPlan = svc.RollbackPreview("rmg_missing", badJsonPath);
            check(IsErr(rbBadPlan, "NF-MIG-001", 3), "g04.recupg RollbackPreview bad plan JSON -> NF-MIG-001 exit 3");
            var rbArrayPlan = svc.RollbackPreview("rmg_missing", arrayPath);
            check(IsErr(rbArrayPlan, "NF-MIG-001", 3), "g04.recupg RollbackPreview non-object plan -> NF-MIG-001 exit 3");
            var rbMissingInv = svc.RollbackPreview("rmg_missing", planPath, missingPath);
            check(IsErr(rbMissingInv, "NF-E-004", 3), "g04.recupg RollbackPreview missing inventory -> NF-E-004 exit 3");
            var rbBadInv = svc.RollbackPreview("rmg_missing", planPath, badJsonPath);
            check(IsErr(rbBadInv, "NF-MIG-001", 3), "g04.recupg RollbackPreview bad inventory JSON -> NF-MIG-001 exit 3");
            var rbArrayInv = svc.RollbackPreview("rmg_missing", planPath, arrayPath);
            check(IsErr(rbArrayInv, "NF-MIG-001", 3), "g04.recupg RollbackPreview non-object inventory -> NF-MIG-001 exit 3");
            var rbFull = svc.RollbackPreview("rmg_missing", planPath, inventoryPath);
            check(Envelope(rbFull), "g04.recupg RollbackPreview valid docs reaches core [" + rbFull.Error?.Code + "]");

            // Apply（recipe-migration-migrate）：null/空白/非空 by、expect、reason、revision；parameters/plan/inventory 错误前置。
            var apMin = svc.Apply(null!, v2, null, false, null);
            check(Envelope(apMin), "g04.recupg Apply minimal/null args returns core envelope [" + apMin.Error?.Code + "]");
            var apBadParams = svc.Apply("po_missing", v2, "", false, "", "   ", "{bad", planPath, inventoryPath, 1);
            check(IsErr(apBadParams, "NF-MIG-025", 3), "g04.recupg Apply whitespace by + invalid parameters -> NF-MIG-025 exit 3");
            var apArrayParams = svc.Apply("po_missing", v2, "abc", true, "why", " alice ", "[1]", planPath, inventoryPath, 1);
            check(IsErr(apArrayParams, "NF-MIG-025", 3), "g04.recupg Apply non-object parameters -> NF-MIG-025 exit 3");
            var apMissingPlan = svc.Apply("po_missing", v2, "abc", true, "why", "alice", "{}", missingPath, null, 1);
            check(IsErr(apMissingPlan, "NF-E-004", 3), "g04.recupg Apply missing plan -> NF-E-004 exit 3");
            var apBadPlan = svc.Apply("po_missing", v2, "abc", true, "why", "alice", "{}", badJsonPath, null, 1);
            check(IsErr(apBadPlan, "NF-MIG-001", 3), "g04.recupg Apply invalid plan JSON -> NF-MIG-001 exit 3");
            var apArrayPlan = svc.Apply("po_missing", v2, "abc", true, "why", "alice", "{}", arrayPath, null, 1);
            check(IsErr(apArrayPlan, "NF-MIG-001", 3), "g04.recupg Apply non-object plan -> NF-MIG-001 exit 3");
            var apMissingInv = svc.Apply("po_missing", v2, "abc", true, "why", "alice", "{}", planPath, missingPath, 1);
            check(IsErr(apMissingInv, "NF-E-004", 3), "g04.recupg Apply missing inventory -> NF-E-004 exit 3");
            var apBadInv = svc.Apply("po_missing", v2, "abc", true, "why", "alice", "{}", planPath, badJsonPath, 1);
            check(IsErr(apBadInv, "NF-MIG-001", 3), "g04.recupg Apply invalid inventory JSON -> NF-MIG-001 exit 3");
            var apArrayInv = svc.Apply("po_missing", v2, "abc", true, "why", "alice", "{}", planPath, arrayPath, 1);
            check(IsErr(apArrayInv, "NF-MIG-001", 3), "g04.recupg Apply non-object inventory -> NF-MIG-001 exit 3");
            var apFull = svc.Apply("po_missing", v2, "abc", true, "why", "alice", "{}", planPath, inventoryPath, 2);
            check(Envelope(apFull) && apFull.Error?.Code is "NF-MIG-006" or "NF-MIG-009", "g04.recupg Apply full args fails on missing order, not wrapper [" + apFull.Error?.Code + "]");

            // Stay（recipe-migration-stay）：默认值、空白 by、非法 parameters 与完整参数。
            var stMin = svc.Stay("po_missing", v2, null, false, null);
            check(Envelope(stMin), "g04.recupg Stay minimal args returns core envelope [" + stMin.Error?.Code + "]");
            var stBadParams = svc.Stay("po_missing", v2, "abc", true, "why", "   ", "{bad");
            check(IsErr(stBadParams, "NF-MIG-025", 3), "g04.recupg Stay invalid parameters -> NF-MIG-025 exit 3");
            var stFull = svc.Stay("po_missing", v2, null, true, "stay", "   ", "{}", planPath, inventoryPath, null);
            check(Envelope(stFull), "g04.recupg Stay full args reaches core [" + stFull.Error?.Code + "]");
            var stBadPlan = svc.Stay("po_missing", v2, "abc", true, "stay", "alice", "{}", missingPath, null, 1);
            check(IsErr(stBadPlan, "NF-E-004", 3), "g04.recupg Stay missing plan -> NF-E-004 exit 3");

            // Rollback：null migrationId/why/by/expectedDigest 与空白/非空三态；plan/inventory 错误前置。
            var rbkMin = svc.Rollback(null!, false, null);
            check(Envelope(rbkMin), "g04.recupg Rollback minimal/null args returns core envelope [" + rbkMin.Error?.Code + "]");
            var rbkMissingPlan = svc.Rollback("rmg_missing", true, "r", "   ", "   ", missingPath, null);
            check(IsErr(rbkMissingPlan, "NF-E-004", 3), "g04.recupg Rollback whitespace by/expect + missing plan -> NF-E-004 exit 3");
            var rbkBadPlan = svc.Rollback("rmg_missing", true, "r", " alice ", "  " + CoreTestSupport.Hex('a') + "  ", badJsonPath, null);
            check(IsErr(rbkBadPlan, "NF-MIG-001", 3), "g04.recupg Rollback invalid plan JSON -> NF-MIG-001 exit 3");
            var rbkArrayPlan = svc.Rollback("rmg_missing", true, "r", "alice", CoreTestSupport.Hex('a'), arrayPath, null);
            check(IsErr(rbkArrayPlan, "NF-MIG-001", 3), "g04.recupg Rollback non-object plan -> NF-MIG-001 exit 3");
            var rbkMissingInv = svc.Rollback("rmg_missing", true, "r", "alice", CoreTestSupport.Hex('a'), planPath, missingPath);
            check(IsErr(rbkMissingInv, "NF-E-004", 3), "g04.recupg Rollback missing inventory -> NF-E-004 exit 3");
            var rbkBadInv = svc.Rollback("rmg_missing", true, "r", "alice", CoreTestSupport.Hex('a'), planPath, badJsonPath);
            check(IsErr(rbkBadInv, "NF-MIG-001", 3), "g04.recupg Rollback invalid inventory JSON -> NF-MIG-001 exit 3");
            var rbkArrayInv = svc.Rollback("rmg_missing", true, "r", "alice", CoreTestSupport.Hex('a'), planPath, arrayPath);
            check(IsErr(rbkArrayInv, "NF-MIG-001", 3), "g04.recupg Rollback non-object inventory -> NF-MIG-001 exit 3");
            var rbkFull = svc.Rollback("rmg_missing", true, "r", "alice", CoreTestSupport.Hex('a'), planPath, inventoryPath);
            check(Envelope(rbkFull) && rbkFull.Error is not null, "g04.recupg Rollback full args on missing record fails in core [" + rbkFull.Error?.Code + "]");

            // List / Show / Verify：null / 空白 / 非空参数与空 root 结构化列表。
            var listEmpty = svc.List();
            check(listEmpty.Ok && listEmpty.Result?["schema"]?.GetValue<string>() == "nf-recipe-migration-list/1"
                && listEmpty.Result?["total"]?.GetValue<int>() == 0 && listEmpty.Result?["items"] is JsonArray,
                "g04.recupg List empty root -> nf-recipe-migration-list/1 total 0 [" + listEmpty.Error?.Code + "]");
            var listBlank = svc.List("   ");
            check(listBlank.Ok && listBlank.Result?["total"]?.GetValue<int>() == 0, "g04.recupg List whitespace order filter omitted");
            var listFilter = svc.List("  po_missing  ");
            check(listFilter.Ok && listFilter.Result?["total"]?.GetValue<int>() == 0, "g04.recupg List trimmed order filter accepted");
            CoreTestSupport.WriteText(Path.Combine(home, "recipe-migrations", "junk.json"), "{bad");
            var listJunk = svc.List();
            check(listJunk.Ok && listJunk.Result?["invalid"] is JsonArray { Count: >= 1 }, "g04.recupg List reports corrupt migration records in invalid[]");
            var showNull = svc.Show(null!);
            check(Envelope(showNull) && showNull.Error is not null, "g04.recupg Show null migration id fails closed [" + showNull.Error?.Code + "]");
            var showMissing = svc.Show("rmg_missing");
            check(Envelope(showMissing) && showMissing.Error is not null, "g04.recupg Show missing migration record fails in core [" + showMissing.Error?.Code + "]");
            var verifyNull = svc.Verify(null!);
            check(Envelope(verifyNull) && verifyNull.Error?.Code == "NF-MIG-016", "g04.recupg Verify null migration id -> NF-MIG-016 [" + verifyNull.Error?.Code + "]");
            var verifyBad = svc.Verify("not-a-migration-id");
            check(Envelope(verifyBad) && verifyBad.Error?.Code == "NF-MIG-016", "g04.recupg Verify invalid migration id -> NF-MIG-016 [" + verifyBad.Error?.Code + "]");
        }
        finally
        {
            if (envChanged) Environment.SetEnvironmentVariable("NFSTUDIO_HOME", savedHome);
            CoreTestSupport.TryDelete(home);
            CoreTestSupport.TryDelete(defaultHome);
        }
    }
}
