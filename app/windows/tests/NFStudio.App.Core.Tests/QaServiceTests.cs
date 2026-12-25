using System.Text.Json.Nodes;
using NFStudio.App.Core;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>G-04：QaService 真实行为测试——真核心 qa-rule-*/qa-list/qa-show/qa-history/qa-source-map/qa-validate 与写 op 的 confirm 门槛，临时数据根隔离。</summary>
internal static class QaServiceTests
{
    private const string SetId = "qaset_aaaaaaaaaaaaaaaa";

    private static bool RuleFailed(CoreResponse r) => !r.Ok && r.Error is not null;

    private static void AssertWritesFailClosed(Action<bool, string> check, QaService svc, string tag)
    {
        // Confirm：null id/item → ""；全部可选字段分别走 null / 空白 / 非空。
        var confirmMin = svc.Confirm(null!, null!, false);
        check(RuleFailed(confirmMin), "g04.qa " + tag + " Confirm null id/item confirm=false fails closed [" + confirmMin.Error?.Code + "]");
        var confirmFalse = svc.Confirm(SetId, "qa_item", false, "   ", "   ", "   ", "   ");
        check(RuleFailed(confirmFalse), "g04.qa " + tag + " Confirm whitespace optionals confirm=false fails closed [" + confirmFalse.Error?.Code + "]");
        var confirmFull = svc.Confirm("  " + SetId + "  ", "  qa_item  ", true, "确认备注", CoreTestSupport.Hex('e'), "2026-12-26T00:00:00Z", "g04");
        check(RuleFailed(confirmFull), "g04.qa " + tag + " Confirm full options confirm=true reaches core [" + confirmFull.Error?.Code + "]");

        // Edit：question/answer 的 null 与显式字符串分支；note/expect/at/by 的 null / 空白 / 非空。
        var editMin = svc.Edit(null!, null!, null, null, false);
        check(RuleFailed(editMin), "g04.qa " + tag + " Edit null id/item/question/answer fails closed [" + editMin.Error?.Code + "]");
        var editBlank = svc.Edit(SetId, "qa_item", "", "", true, "   ", "   ", "   ", "   ");
        check(RuleFailed(editBlank), "g04.qa " + tag + " Edit explicit empty question/answer + whitespace optionals fails closed [" + editBlank.Error?.Code + "]");
        var editOnlyQ = svc.Edit(SetId, "qa_item", "只改问题", null, true, "改问题", CoreTestSupport.Hex('f'), "2026-12-26T00:01:00Z", "g04");
        check(RuleFailed(editOnlyQ), "g04.qa " + tag + " Edit question-only reaches core [" + editOnlyQ.Error?.Code + "]");
        var editOnlyA = svc.Edit(SetId, "qa_item", null, "只改答案", true);
        check(RuleFailed(editOnlyA), "g04.qa " + tag + " Edit answer-only reaches core [" + editOnlyA.Error?.Code + "]");

        // Delete：null 与完整可选字段两路。
        var delMin = svc.Delete(null!, null!, false);
        check(RuleFailed(delMin), "g04.qa " + tag + " Delete null id/item fails closed [" + delMin.Error?.Code + "]");
        var delBlank = svc.Delete(SetId, "qa_item", true, "   ", "   ", "   ", "   ");
        check(RuleFailed(delBlank), "g04.qa " + tag + " Delete whitespace optionals reaches core [" + delBlank.Error?.Code + "]");
        var delFull = svc.Delete("  " + SetId + "  ", "  qa_item  ", true, "删除备注", CoreTestSupport.Hex('d'), "2026-12-26T00:02:00Z", "g04");
        check(RuleFailed(delFull), "g04.qa " + tag + " Delete full options reaches core [" + delFull.Error?.Code + "]");

        // Reproject：ruleId/expectSetDigest/at/by 的 null、空白、非空；id null。
        var repMin = svc.Reproject(null!, false);
        check(RuleFailed(repMin), "g04.qa " + tag + " Reproject null id fails closed [" + repMin.Error?.Code + "]");
        var repBlank = svc.Reproject(SetId, true, "   ", "   ", "   ", "   ");
        check(RuleFailed(repBlank), "g04.qa " + tag + " Reproject whitespace optionals reaches core [" + repBlank.Error?.Code + "]");
        var repFull = svc.Reproject("  " + SetId + "  ", true, CoreTestSupport.Hex('c'), "2026-12-26T00:03:00Z", "g04", "qa_one_per_point");
        check(RuleFailed(repFull), "g04.qa " + tag + " Reproject full options reaches core [" + repFull.Error?.Code + "]");
    }

    public static void Run(Action<bool, string> check)
    {
        var client = CoreTestSupport.TryLoad();
        if (client is null)
        {
            if (CoreTestSupport.LoadError is { } loadErr) check(false, "g04.qa native core load: " + loadErr);
            return;
        }

        // 构造：显式 home 与 NFSTUDIO_HOME 默认 home 两条路径。
        var home = CoreTestSupport.NewHome("qa");
        var defaultHome = CoreTestSupport.NewHome("qa-def");
        var savedHome = Environment.GetEnvironmentVariable("NFSTUDIO_HOME");
        var envChanged = false;
        try
        {
            var svc = new QaService(client, home);
            check(svc.Root == home, "g04.qa explicit home exposed via Root");
            Environment.SetEnvironmentVariable("NFSTUDIO_HOME", defaultHome);
            envChanged = true;
            var defaultSvc = new QaService(client);
            check(defaultSvc.Root == Path.GetFullPath(defaultHome) && Directory.Exists(defaultHome), "g04.qa default home resolves NFSTUDIO_HOME");
            Environment.SetEnvironmentVariable("NFSTUDIO_HOME", savedHome);
            envChanged = false;
            CoreTestSupport.TryDelete(defaultHome);

            // RuleList / RuleShow：内置 rule 来自真实核心。
            var rulesEmpty = svc.RuleList();
            check(rulesEmpty.Ok && rulesEmpty.Result?["schema"]?.GetValue<string>() == "nf-qa-rule-list/1"
                && rulesEmpty.Result?["rules"] is JsonArray { Count: >= 1 }
                && rulesEmpty.Result?["rules"]?[0]?["id"]?.GetValue<string>() == "qa_one_per_point"
                && rulesEmpty.Result?["rules"]?[0]?["builtin"]?.GetValue<bool>() == true,
                "g04.qa RuleList exposes builtin rule [" + rulesEmpty.Error?.Code + "]");
            var shown = svc.RuleShow("  qa_one_per_point  ");
            check(shown.Ok && shown.Result?["schema"]?.GetValue<string>() == "nf-qa-rule-show/1"
                && shown.Result?["found"]?.GetValue<bool>() == true && shown.Result?["builtin"]?.GetValue<bool>() == true
                && shown.Result?["valid"]?.GetValue<bool>() == true && shown.Result?["rule"] is JsonObject,
                "g04.qa RuleShow trims id and returns builtin nf-qa-rule/1 [" + shown.Error?.Code + "]");
            var showNull = svc.RuleShow(null!);
            check(RuleFailed(showNull), "g04.qa RuleShow null id fails closed [" + showNull.Error?.Code + "]");
            var showUnknown = svc.RuleShow("qa_missing_rule");
            check(RuleFailed(showUnknown), "g04.qa RuleShow missing custom rule fails closed [" + showUnknown.Error?.Code + "]");

            // RuleValidate：内置 rule 有效；空对象无效但仍是核心结构化报告。
            var builtin = shown.Result?["rule"]?.DeepClone().AsObject();
            check(builtin is not null, "g04.qa RuleShow returns rule object for cloning");
            var validateBuiltin = svc.RuleValidate(builtin!);
            check(validateBuiltin.Ok && validateBuiltin.Result?["schema"]?.GetValue<string>() == "nf-qa-rule-validate/1"
                && validateBuiltin.Result?["valid"]?.GetValue<bool>() == true
                && validateBuiltin.Result?["rule_digest"]?.GetValue<string>() == builtin!["rule_digest"]?.GetValue<string>(),
                "g04.qa RuleValidate builtin rule valid [" + validateBuiltin.Error?.Code + "]");
            var validateEmpty = svc.RuleValidate(new JsonObject());
            check(validateEmpty.Ok && validateEmpty.Result?["valid"]?.GetValue<bool>() == false
                && validateEmpty.Result?["error_count"]?.GetValue<int>() > 0 && validateEmpty.Result?["issues"] is JsonArray,
                "g04.qa RuleValidate empty draft reports issues");

            // 自定义 rule：按核心同一 canonical digest 复算 rule_digest 后真实落盘。
            var custom = builtin!.DeepClone().AsObject();
            custom["id"] = "qa_g04_custom";
            custom["title"] = "G04 自定义问答规则";
            custom["max_items"] = 5;
            custom.Remove("rule_digest");
            custom["rule_digest"] = CoreTestSupport.CanonicalDigest(client, custom);
            var validateCustom = svc.RuleValidate(custom);
            check(validateCustom.Ok && validateCustom.Result?["valid"]?.GetValue<bool>() == true,
                "g04.qa RuleValidate custom rule valid with recomputed digest [" + validateCustom.Error?.Code + "]");
            var saveNoConfirm = svc.RuleSave(custom, false);
            check(RuleFailed(saveNoConfirm) && !File.Exists(Path.Combine(home, "qa-rules", "qa_g04_custom.json")),
                "g04.qa RuleSave without confirm writes nothing [" + saveNoConfirm.Error?.Code + "]");
            var saveBuiltin = svc.RuleSave(builtin, true);
            check(RuleFailed(saveBuiltin) && saveBuiltin.Error?.Code == "NF-QA-013", "g04.qa RuleSave refuses builtin overwrite [" + saveBuiltin.Error?.Code + "]");
            var saved = svc.RuleSave(custom, true, "2026-12-26T00:00:00Z", "g04");
            var rulePath = Path.Combine(home, "qa-rules", "qa_g04_custom.json");
            check(saved.Ok && saved.Result?["action"]?.GetValue<string>() == "rule-save"
                && saved.Result?["already"]?.GetValue<bool>() == false
                && saved.Result?["rule_id"]?.GetValue<string>() == "qa_g04_custom"
                && saved.Result?["at"]?.GetValue<string>() == "2026-12-26T00:00:00Z"
                && saved.Result?["by"]?.GetValue<string>() == "g04"
                && File.Exists(rulePath),
                "g04.qa RuleSave writes qa-rules/<id>.json with at/by [" + saved.Error?.Code + " " + saved.Error?.Message + "]");
            var savedAgain = svc.RuleSave(custom, true);
            check(savedAgain.Ok && savedAgain.Result?["already"]?.GetValue<bool>() == true,
                "g04.qa RuleSave same digest idempotent [" + savedAgain.Error?.Code + "]");
            var listCustom = svc.RuleList();
            check(listCustom.Ok && listCustom.Result?["rules"] is JsonArray { Count: >= 2 }
                && listCustom.Result?["count"]?.GetValue<int>() == 2,
                "g04.qa RuleList includes saved custom rule [" + listCustom.Error?.Code + "]");
            var shownCustom = svc.RuleShow("qa_g04_custom");
            check(shownCustom.Ok && shownCustom.Result?["found"]?.GetValue<bool>() == true
                && shownCustom.Result?["builtin"]?.GetValue<bool>() == false
                && shownCustom.Result?["valid"]?.GetValue<bool>() == true,
                "g04.qa RuleShow custom rule valid [" + shownCustom.Error?.Code + "]");
            var shownNull2 = svc.RuleShow(null!);
            check(RuleFailed(shownNull2), "g04.qa RuleShow null id (second) fails closed");

            // List / Show / History / SourceMap：缺省与空白 digest 分支、缺失 set 的核心错误。
            var listEmpty = svc.List();
            check(listEmpty.Ok && listEmpty.Result?["schema"]?.GetValue<string>() == "nf-qa-list/1"
                && listEmpty.Result?["count"]?.GetValue<int>() == 0,
                "g04.qa List empty home -> count 0 [" + listEmpty.Error?.Code + "]");
            CoreTestSupport.WriteText(Path.Combine(home, "qa-sets", "junk.json"), "{bad");
            var listJunk = svc.List();
            check(listJunk.Ok && listJunk.Result?["invalid"] is JsonArray { Count: >= 1 },
                "g04.qa List reports corrupt qa-sets file in invalid[] [" + listJunk.Error?.Code + "]");
            var showNullId = svc.Show(null!);
            check(RuleFailed(showNullId), "g04.qa Show null id fails closed [" + showNullId.Error?.Code + "]");
            var showMissing = svc.Show(SetId);
            check(RuleFailed(showMissing) && showMissing.Error?.Code == "NF-QA-005", "g04.qa Show missing set -> NF-QA-005 [" + showMissing.Error?.Code + "]");
            var showBlankDigest = svc.Show(SetId, "   ");
            check(RuleFailed(showBlankDigest), "g04.qa Show whitespace digest treated as absent [" + showBlankDigest.Error?.Code + "]");
            var showDigest = svc.Show(SetId, "  " + CoreTestSupport.Hex('a') + "  ");
            check(RuleFailed(showDigest) && showDigest.Error?.Code == "NF-QA-014", "g04.qa Show trimmed digest reports historical snapshot missing [" + showDigest.Error?.Code + "]");
            var historyNull = svc.History(null!);
            check(RuleFailed(historyNull), "g04.qa History null id fails closed [" + historyNull.Error?.Code + "]");
            var historyMissing = svc.History(SetId);
            check(RuleFailed(historyMissing) && historyMissing.Error?.Code == "NF-QA-005", "g04.qa History missing set -> NF-QA-005 [" + historyMissing.Error?.Code + "]");
            var mapNull = svc.SourceMap(null!);
            check(RuleFailed(mapNull), "g04.qa SourceMap null id fails closed [" + mapNull.Error?.Code + "]");
            var mapMissing = svc.SourceMap(SetId);
            check(RuleFailed(mapMissing) && mapMissing.Error?.Code == "NF-QA-005", "g04.qa SourceMap missing set -> NF-QA-005 [" + mapMissing.Error?.Code + "]");
            var mapBlankDigest = svc.SourceMap(SetId, "   ");
            check(RuleFailed(mapBlankDigest), "g04.qa SourceMap whitespace digest treated as absent [" + mapBlankDigest.Error?.Code + "]");
            var mapDigest = svc.SourceMap(SetId, "  " + CoreTestSupport.Hex('b') + "  ");
            check(RuleFailed(mapDigest) && mapDigest.Error?.Code == "NF-QA-014", "g04.qa SourceMap trimmed digest reports snapshot missing [" + mapDigest.Error?.Code + "]");

            // Validate：非法 set 是结构化 valid=false 报告，不抛异常。
            var validateSet = svc.Validate(new JsonObject());
            check(validateSet.Ok && validateSet.Result?["schema"]?.GetValue<string>() == "nf-qa-set-validate/1"
                && validateSet.Result?["valid"]?.GetValue<bool>() == false
                && validateSet.Result?["error_count"]?.GetValue<int>() > 0,
                "g04.qa Validate empty set reports structured issues [" + validateSet.Error?.Code + "]");

            // Generate：graphId null；ruleId null/空白/自定义/不存在；confirm 两值；at/by 省略与给值。
            var genNullGraph = svc.Generate(null!, null, false);
            check(RuleFailed(genNullGraph), "g04.qa Generate null graph fails closed [" + genNullGraph.Error?.Code + "]");
            var genNew = svc.Generate("  proj_g04graph  ", "   ", true, "   ", "   ");
            check(RuleFailed(genNew), "g04.qa Generate valid-shaped missing graph with whitespace optionals reaches core [" + genNew.Error?.Code + "]");
            var genCustom = svc.Generate("proj_g04graph", "qa_g04_custom", true, "2026-12-26T00:00:00Z", "g04");
            check(RuleFailed(genCustom), "g04.qa Generate custom rule + at/by reaches core [" + genCustom.Error?.Code + "]");
            var genMissingRule = svc.Generate("proj_g04graph", "qa_missing_rule", true);
            check(RuleFailed(genMissingRule) && genMissingRule.Error?.Code == "NF-QA-013", "g04.qa Generate missing rule -> NF-QA-013 [" + genMissingRule.Error?.Code + "]");
            var genBuiltin = svc.Generate("proj_g04graph", "qa_one_per_point", true);
            check(RuleFailed(genBuiltin), "g04.qa Generate builtin rule reaches graph load error [" + genBuiltin.Error?.Code + "]");

            // 所有写 op：不存在 set 的错误路径覆盖全部可选参数分支。
            AssertWritesFailClosed(check, svc, "absent");
        }
        finally
        {
            if (envChanged) Environment.SetEnvironmentVariable("NFSTUDIO_HOME", savedHome);
            CoreTestSupport.TryDelete(home);
            CoreTestSupport.TryDelete(defaultHome);
        }
    }
}
