using System.Text.Json.Nodes;
using NFStudio.App.Core;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>test-depth：NumberService 真实 Core 行为补测（真 nf_app_core + 临时 home；公式校验/空数据/量纲 locale 边界）。</summary>
internal static class NumberServiceTests
{
    private static readonly JsonObject SumFormula = JsonNode.Parse("{\"op\":\"sum\",\"column\":\"amount\",\"precision\":{\"decimals\":2,\"scale\":\"decimal\",\"rounding\":\"half_up\",\"grouping\":false}}")!.AsObject();
    private static bool Fail(CoreResponse r) => !r.Ok && r.Error is not null;

    public static void Run(Action<bool, string> check)
    {
        var client = CoreTestSupport.TryLoad();
        if (client is null)
        {
            if (CoreTestSupport.LoadError is { } loadErr) check(false, "depth.number native core load: " + loadErr);
            return;
        }
        var home = CoreTestSupport.NewHome("num-depth");
        try
        {
            var svc = new NumberService(client, home);
            check(svc.Root == home, "depth.number home exposed via Root");

            // Validate：纯 formula 成功；完整 node 分支（缺 formula → NF-E-003）；非法 op → 结构化 invalid 报告。
            var validate = svc.Validate(SumFormula);
            check(validate.Ok && validate.Result?["valid"]?.GetValue<bool>() == true && validate.Result?["error_count"]?.GetValue<int>() == 0, "depth.number Validate formula valid [" + validate.Error?.Code + "]");
            var validateOpt = svc.Validate(SumFormula, "   ", "   ", "   ");
            check(validateOpt.Ok && validateOpt.Result?["valid"]?.GetValue<bool>() == true, "depth.number Validate blank optionals are omitted [" + validateOpt.Error?.Code + "]");
            var validatePreview = svc.Validate(SumFormula, "sales", "ds_missing", "sum_amount");
            check(validatePreview.Ok, "depth.number Validate with slot/dataset/name reaches core [" + validatePreview.Error?.Code + "]");
            var validateNode = svc.Validate(new JsonObject { ["schema"] = "nf-computed-number/1" });
            check(Fail(validateNode) && validateNode.Error!.Code == "NF-E-003", "depth.number Validate full-node branch sends node and core rejects missing formula [" + validateNode.Error?.Code + "]");
            var validateBad = svc.Validate(new JsonObject { ["op"] = "nope" });
            check(validateBad.Ok && validateBad.Result?["valid"]?.GetValue<bool>() == false && validateBad.Result?["issues"] is JsonArray { Count: > 0 }, "depth.number Validate unknown op reports invalid [" + validateBad.Error?.Code + "]");

            // Eval：没有数据集/槽位 → NF-CALC-009（数据缺失是失败不是 0）；可选 desc/slot 分支。
            var eval = svc.Eval(SumFormula, "sales", null, "sum_amount", "desc");
            check(Fail(eval) && eval.Error!.Code == "NF-CALC-009", "depth.number Eval without verified dataset fails NF-CALC-009 [" + eval.Error?.Code + "]");
            var evalBlank = svc.Eval(SumFormula, "   ", "   ", "   ", "   ");
            check(Fail(evalBlank), "depth.number Eval blank optionals still fails closed [" + evalBlank.Error?.Code + "]");
            var evalBad = svc.Eval(new JsonObject { ["op"] = "nope" });
            check(Fail(evalBad), "depth.number Eval invalid formula fails [" + evalBad.Error?.Code + "]");

            // Show / List / Trace：空 home 目录列表成功；缺失节点结构化失败；digest 过滤分支。
            var list = svc.List();
            check(list.Ok && list.Result?["count"]?.GetValue<int>() == 0 && list.Result?["schema"]?.GetValue<string>() == "nf-computed-number-list/1", "depth.number List empty succeeds [" + list.Error?.Code + "]");
            var listSlot = svc.List("   ");
            check(listSlot.Ok && listSlot.Result?["count"]?.GetValue<int>() == 0, "depth.number List blank slot omitted [" + listSlot.Error?.Code + "]");
            var shown = svc.Show("  cn_missing  ");
            check(Fail(shown) && shown.Error!.Code == "NF-CALC-012", "depth.number Show missing node fails NF-CALC-012 [" + shown.Error?.Code + "]");
            var trace = svc.Trace("cn_missing");
            check(Fail(trace) && trace.Error!.Code == "NF-CALC-012", "depth.number Trace missing node fails NF-CALC-012 [" + trace.Error?.Code + "]");
            var traceBlank = svc.Trace("cn_missing", "   ", "   ");
            check(Fail(traceBlank), "depth.number Trace blank digest optionals omitted [" + traceBlank.Error?.Code + "]");
            var traceDigests = svc.Trace("cn_missing", new string('a', 64), new string('b', 64));
            check(Fail(traceDigests), "depth.number Trace explicit digests reach core [" + traceDigests.Error?.Code + "]");

            // Save / Render 写门：confirm=false → NF-CALC-011 零写；confirm=true 但无数据/无占位符仍拒。
            var saveNo = svc.Save(SumFormula, "sum_amount", "sales", false);
            check(Fail(saveNo) && saveNo.Error!.Code == "NF-CALC-011", "depth.number Save without confirm rejected NF-CALC-011 [" + saveNo.Error?.Code + "]");
            var saveNoFiles = !Directory.EnumerateFiles(home, "*.json", SearchOption.AllDirectories).Any();
            check(saveNoFiles, "depth.number rejected Save writes nothing");
            var saveAll = svc.Save(SumFormula, "  sum_amount  ", "  sales  ", true, "  ds_missing  ", "  描述  ", "2026-12-27T00:00:00Z", "  tester  ");
            check(Fail(saveAll), "depth.number Save optional fields + confirm reaches core rejection [" + saveAll.Error?.Code + "]");
            var outDir = Path.Combine(home, "render-out");
            var renderNo = svc.Render("# 标题", outDir, false);
            check(Fail(renderNo) && renderNo.Error!.Code == "NF-CALC-011", "depth.number Render without confirm rejected NF-CALC-011 [" + renderNo.Error?.Code + "]");
            var renderBad = svc.Render("# 没有占位符", outDir, true, new[] { "md" }, "  标题  ", "ds_missing", true);
            check(Fail(renderBad) && renderBad.Error!.Code == "NF-CALC-014", "depth.number Render without numeric placeholder rejected NF-CALC-014 [" + renderBad.Error?.Code + "]");
            var renderEmpty = svc.Render("# 没有占位符", outDir, true, Array.Empty<string>(), null, null, false);
            check(Fail(renderEmpty) && renderEmpty.Error!.Code == "NF-CALC-014", "depth.number Render empty formats/null optionals branch [" + renderEmpty.Error?.Code + "]");

            // 量纲/ locale：成功、默认 rounding/scale、负数/0 位、非 canonical 单位被拒。
            var qty = svc.QuantityValidate("12345.678", "kg", 2, "half_even", "decimal", "de-DE");
            check(qty.Ok && qty.Result?["quantity"]?["display"]?.GetValue<string>() == "12.345,68 kg" && qty.Result?["quantity"]?["value"]?.GetValue<string>() == "12345.68", "depth.number QuantityValidate de-DE display + quantized canonical value [" + qty.Error?.Code + "]");
            var qtyDefault = svc.QuantityValidate("2.345", "m", 2, "   ", "   ", "en-US");
            check(qtyDefault.Ok && qtyDefault.Result?["quantity"]?["value"]?.GetValue<string>() == "2.35", "depth.number QuantityValidate blank rounding/scale default half_up/decimal [" + qtyDefault.Error?.Code + "]");
            var qtyZero = svc.QuantityValidate("5", "kg", 0, "half_even", "decimal", "en-US");
            check(qtyZero.Ok && qtyZero.Result?["quantity"]?["display"]?.GetValue<string>() == "5 kg", "depth.number QuantityValidate decimals=0 boundary [" + qtyZero.Error?.Code + "]");
            var qtyBadUnit = svc.QuantityValidate("1", "furlong", 2, "half_up", "decimal", "en-US");
            check(Fail(qtyBadUnit) && qtyBadUnit.Error!.Code == "NF-QTY-005", "depth.number QuantityValidate unknown unit rejected NF-QTY-005 [" + qtyBadUnit.Error?.Code + "]");
            var qtyEmpty = svc.QuantityValidate(null!, null!, 2, null!, null!, null!);
            check(Fail(qtyEmpty), "depth.number QuantityValidate null/blank inputs fail closed [" + qtyEmpty.Error?.Code + "]");
            var qtyBadLocale = svc.QuantityValidate("1", "kg", 2, "half_up", "decimal", "xx-XX");
            check(Fail(qtyBadLocale), "depth.number QuantityValidate unknown locale rejected [" + qtyBadLocale.Error?.Code + "]");

            var parsed = svc.QuantityParse("12.345,68 kg", "de-DE", "half_even", "decimal");
            check(parsed.Ok && parsed.Result?["quantity"]?["display"]?.GetValue<string>() == "12.345,68 kg" && parsed.Result?["quantity"]?["value"]?.GetValue<string>() == "12345.68", "depth.number QuantityParse round-trips de-DE display [" + parsed.Error?.Code + "]");
            var parsedDefault = svc.QuantityParse("1.5 m", "en-US", "   ", "   ");
            check(parsedDefault.Ok && parsedDefault.Result?["quantity"]?["value"]?.GetValue<string>() == "1.5", "depth.number QuantityParse blank rounding/scale default branches [" + parsedDefault.Error?.Code + "]");
            var parsedBad = svc.QuantityParse("abc", "en-US", null!, null!);
            check(Fail(parsedBad) && parsedBad.Error!.Code == "NF-QTY-010", "depth.number QuantityParse non-canonical display rejected NF-QTY-010 [" + parsedBad.Error?.Code + "]");
            var parsedBadLocale = svc.QuantityParse("1.5 m", "xx-XX", "half_up", "decimal");
            check(Fail(parsedBadLocale), "depth.number QuantityParse unknown locale rejected [" + parsedBadLocale.Error?.Code + "]");

            var locales = svc.QuantityLocales();
            check(locales.Ok && locales.Result?["locales"] is JsonArray { Count: >= 5 }, "depth.number QuantityLocales returns supported locales [" + locales.Error?.Code + "]");
            var units = svc.QuantityUnits();
            var unitCount = (units.Result?["units"] as JsonArray)?.Count ?? 0;
            check(units.Ok && unitCount >= 30, "depth.number QuantityUnits returns UCUM subset [" + units.Error?.Code + "]");
            var massUnits = svc.QuantityUnits("  mass  ");
            var massArr = massUnits.Result?["units"] as JsonArray;
            var allMass = massArr is { Count: > 0 };
            if (allMass)
            {
                foreach (var u in massArr!)
                {
                    if ((u?["dimension"]?.GetValue<string>() ?? "") != "mass") { allMass = false; break; }
                }
            }
            check(massUnits.Ok && allMass, "depth.number QuantityUnits dimension filter mass [" + massUnits.Error?.Code + "]");
            var blankUnits = svc.QuantityUnits("   ");
            check(blankUnits.Ok && ((blankUnits.Result?["units"] as JsonArray)?.Count ?? 0) == unitCount, "depth.number QuantityUnits blank dimension omitted [" + blankUnits.Error?.Code + "]");
        }
        catch (Exception ex)
        {
            check(false, "depth.number crashed: " + ex.Message);
        }
        finally
        {
            CoreTestSupport.TryDelete(home);
        }
    }
}