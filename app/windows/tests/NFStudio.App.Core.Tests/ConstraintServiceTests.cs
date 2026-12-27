using System.Text.Json.Nodes;
using NFStudio.App.Core;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>test-depth：ConstraintService 真实 Core 行为补测（fixtures/constraint-packs/pack_v1.json + 真 nf_app_core；成功/失败/边界）。</summary>
internal static class ConstraintServiceTests
{
    private static bool Fail(CoreResponse r) => !r.Ok && r.Error is not null;

    private static string FindRepoRoot()
    {
        foreach (var start in new[] { AppContext.BaseDirectory, Directory.GetCurrentDirectory() })
        {
            var d = new DirectoryInfo(start);
            while (d is not null)
            {
                if (File.Exists(Path.Combine(d.FullName, "app", "fixtures", "constraint-packs", "pack_v1.json"))) return d.FullName;
                d = d.Parent;
            }
        }
        throw new InvalidOperationException("repo root not found for constraint fixture");
    }

    public static void Run(Action<bool, string> check)
    {
        var client = CoreTestSupport.TryLoad();
        if (client is null)
        {
            if (CoreTestSupport.LoadError is { } loadErr) check(false, "depth.constraint native core load: " + loadErr);
            return;
        }
        var home = CoreTestSupport.NewHome("cp-depth");
        try
        {
            var repo = FindRepoRoot();
            var packPath = Path.Combine(repo, "app", "fixtures", "constraint-packs", "pack_v1.json");
            var packText = File.ReadAllText(packPath, System.Text.Encoding.UTF8);
            var pack = JsonNode.Parse(packText)!.AsObject();
            var svc = new ConstraintService(client, home);
            check(svc.Root == home, "depth.constraint home exposed via Root");

            // 空 home：列表空；缺包 show/eval 失败；无 pack/pack_id validate 拒绝。
            var empty = svc.List();
            check(empty.Ok && empty.Result?["count"]?.GetValue<int>() == 0, "depth.constraint List empty home returns 0 [" + empty.Error?.Code + "]");
            var missingShow = svc.Show("  cp_house  ", "   ");
            check(Fail(missingShow) && missingShow.Error!.Code == "NF-CPT-004", "depth.constraint Show missing pack fails NF-CPT-004 [" + missingShow.Error?.Code + "]");
            var noInput = svc.Validate();
            check(Fail(noInput) && noInput.Error!.Code == "NF-CPT-001", "depth.constraint Validate without pack/pack_id fails NF-CPT-001 [" + noInput.Error?.Code + "]");

            // 用真实核心写入 fixture 包（服务没有 save 包装；这是测试夹具装配，不是复制核心逻辑）。
            var seeded = client.Call("constraint-pack-save", new JsonObject { ["root"] = home, ["pack"] = pack.DeepClone() });
            check(seeded.Ok && seeded.Result?["id"]?.GetValue<string>() == "cp_house" && seeded.Result?["pack_digest"]?.GetValue<string>()?.Length == 64, "depth.constraint fixture pack seeded via real core [" + seeded.Error?.Code + "]");
            var listed = svc.List();
            check(listed.Ok && listed.Result?["count"]?.GetValue<int>() == 1 && listed.Result?["packs"] is JsonArray { Count: 1 }, "depth.constraint List sees saved fixture pack [" + listed.Error?.Code + "]");
            var shown = svc.Show("  cp_house  ", "  1.0.0  ");
            check(shown.Ok && shown.Result?["id"]?.GetValue<string>() == "cp_house" && shown.Result?["rules"] is JsonArray { Count: >= 6 }, "depth.constraint Show trims id/version and returns rules [" + shown.Error?.Code + "]");
            var shownLatest = svc.Show("cp_house", null);
            check(shownLatest.Ok && shownLatest.Result?["pack_digest"]?.GetValue<string>() == "2ed69995bdaf8b37d0a272e6e982d47abe67438e6439ccc17b6815a63ed1bd94", "depth.constraint Show without version resolves latest and digest [" + shownLatest.Error?.Code + "]");
            var shownMissingVersion = svc.Show("cp_house", "9.9.9");
            check(Fail(shownMissingVersion) && shownMissingVersion.Error!.Code == "NF-CPT-004", "depth.constraint Show unknown version fails NF-CPT-004 [" + shownMissingVersion.Error?.Code + "]");

            // Validate：inline pack（对象解析）成功；坏 JSON 回退为字符串→invalid 报告；按 id/version 校验。
            var validInline = svc.Validate(packText);
            check(validInline.Ok && validInline.Result?["ok"]?.GetValue<bool>() == true, "depth.constraint Validate inline pack JSON parses and validates [" + validInline.Error?.Code + "]");
            var validById = svc.Validate(null, "  cp_house  ", "  1.0.0  ");
            check(validById.Ok && validById.Result?["ok"]?.GetValue<bool>() == true, "depth.constraint Validate saved pack by id/version [" + validById.Error?.Code + "]");
            var badInline = svc.Validate("{bad-json", null, null);
            check(Fail(badInline) && badInline.Error!.Code == "NF-CPT-001", "depth.constraint Validate unparseable pack JSON drops pack -> missing input NF-CPT-001 [" + badInline.Error?.Code + "]");
            var badJsonWithId = svc.Validate("{bad-json", "cp_house", null);
            check(badJsonWithId.Ok && badJsonWithId.Result?["ok"]?.GetValue<bool>() == true, "depth.constraint Validate unparseable inline JSON falls back to saved pack_id [" + badJsonWithId.Error?.Code + "]");
            var blankInline = svc.Validate("   ", "   ", "   ");
            check(Fail(blankInline) && blankInline.Error!.Code == "NF-CPT-001", "depth.constraint Validate blank pack/packId rejected NF-CPT-001 [" + blankInline.Error?.Code + "]");
            var missingById = svc.Validate(null, "cp_missing");
            check(missingById.Ok && missingById.Result?["ok"]?.GetValue<bool>() == false && missingById.Result?["issues"] is JsonArray { Count: > 0 }, "depth.constraint Validate missing saved pack returns issues [" + missingById.Error?.Code + "]");

            // Eval：纯文本命中违规；disabled_rules CSV 去重/trim；版本分支；缺包失败。
            var evaluated = svc.Eval("  cp_house  ", null, "NF 显然不行", null);
            check(evaluated.Ok && evaluated.Result?["violations"] is JsonArray { Count: > 0 } && evaluated.Result?["counts"]?["rules_disabled"]?.GetValue<int>() == 0, "depth.constraint Eval text returns violations [" + evaluated.Error?.Code + "]");
            var evalDisabled = svc.Eval("cp_house", "  1.0.0  ", "NF 显然不行", " no_banned , must_brand ,, ");
            check(evalDisabled.Ok && evalDisabled.Result?["disabled_rules"] is JsonArray { Count: 2 } && evalDisabled.Result?["counts"]?["rules_disabled"]?.GetValue<int>() == 2, "depth.constraint Eval disabled_rules CSV trims/splits and disables 2 rules [" + evalDisabled.Error?.Code + "]");
            var evalEmptyText = svc.Eval("cp_house", null, "", "   ");
            check(evalEmptyText.Ok && evalEmptyText.Result?["counts"]?["rules_disabled"]?.GetValue<int>() == 0, "depth.constraint Eval blank text/csv branches [" + evalEmptyText.Error?.Code + "]");
            var evalMissing = svc.Eval("cp_missing", null, "x", null);
            check(Fail(evalMissing) && evalMissing.Error!.Code == "NF-CPT-004", "depth.constraint Eval missing pack fails NF-CPT-004 [" + evalMissing.Error?.Code + "]");

            // EvalOutput：JSON 输出解析（对象）成功；非 JSON 回退为字符串；disabled CSV 分支。
            var evalOut = svc.EvalOutput("cp_house", null, "{\"text\":\"NF 显然不行\"}", "no_banned");
            check(evalOut.Ok && evalOut.Result?["disabled_rules"] is JsonArray { Count: 1 } && evalOut.Result?["violations"] is JsonArray { Count: > 0 }, "depth.constraint EvalOutput parses JSON output and disables one rule [" + evalOut.Error?.Code + "]");
            var evalOutRaw = svc.EvalOutput("cp_house", "1.0.0", "plain text output", null);
            check(evalOutRaw.Ok, "depth.constraint EvalOutput non-JSON falls back to string branch [" + evalOutRaw.Error?.Code + "]");

            // Attach 写门（不构造新任务版本；真实拒绝矩阵覆盖 gate + 分支）：无 confirm / 空 reason / 非法 task id / 不存在任务。
            var noConfirm = svc.Attach("cp_house", null, "st_" + new string('1', 16), null, false, "x");
            check(Fail(noConfirm) && noConfirm.Error!.Code == "NF-CPT-032", "depth.constraint Attach without confirm rejected NF-CPT-032 [" + noConfirm.Error?.Code + "]");
            var noReason = svc.Attach("  cp_house  ", "  1.0.0  ", "st_" + new string('1', 16), " no_banned , must_brand ", true, "   ");
            check(Fail(noReason) && noReason.Error!.Code == "NF-CPT-033", "depth.constraint Attach blank reason rejected NF-CPT-033 [" + noReason.Error?.Code + "]");
            var badTask = svc.Attach("cp_house", null, "not-a-task", null, true, "attach");
            check(Fail(badTask) && badTask.Error!.Code == "NF-CPT-020", "depth.constraint Attach malformed task id rejected NF-CPT-020 [" + badTask.Error?.Code + "]");
            var missingTask = svc.Attach("cp_house", null, "st_" + new string('1', 16), " no_banned ", true, "attach");
            check(Fail(missingTask) && missingTask.Error!.Code == "NF-CPT-020", "depth.constraint Attach nonexistent task rejected NF-CPT-020 [" + missingTask.Error?.Code + "]");
        }
        catch (Exception ex)
        {
            check(false, "depth.constraint crashed: " + ex.Message);
        }
        finally
        {
            CoreTestSupport.TryDelete(home);
        }
    }
}