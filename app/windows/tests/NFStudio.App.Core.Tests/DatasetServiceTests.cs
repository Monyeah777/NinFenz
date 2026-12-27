using System.Text.Json.Nodes;
using NFStudio.App.Core;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>test-depth：DatasetService 真实 Core 行为补测（真 nf_app_core + 临时 home；契约→导入→校验→槽位→失败边界）。</summary>
internal static class DatasetServiceTests
{
    private const string ContractJson = """
{"schema":"nf-dataset-contract/1","id":"sales_contract","title":"销售明细","version":"1.0.0","columns":[{"name":"region","type":"string","required":true},{"name":"amount","type":"number","required":true},{"name":"qty","type":"integer","required":true}],"primary_key":["region"]}
""";
    private const string ValidCsv = "region,amount,qty\neast,10.5,2\nwest,20,3\n";

    private static bool Fail(CoreResponse r) => !r.Ok && r.Error is not null;
    private static string Str(JsonNode? n, string key) => n?[key]?.GetValue<string>() ?? "";

    public static void Run(Action<bool, string> check)
    {
        var client = CoreTestSupport.TryLoad();
        if (client is null)
        {
            if (CoreTestSupport.LoadError is { } loadErr) check(false, "depth.dataset native core load: " + loadErr);
            return;
        }
        var home = CoreTestSupport.NewHome("ds-depth");
        try
        {
            var svc = new DatasetService(client, home);
            check(svc.Root == home, "depth.dataset explicit home exposed via Root");
            var draft = JsonNode.Parse(ContractJson)!.AsObject();

            // 空 home：只读列表空但成功；缺件 show/错误路径明确。
            var emptyContracts = svc.ContractList();
            check(emptyContracts.Ok && emptyContracts.Result?["count"]?.GetValue<int>() == 0, "depth.dataset ContractList empty home works [" + emptyContracts.Error?.Code + "]");
            var emptySlots = svc.SlotList();
            check(emptySlots.Ok && emptySlots.Result?["count"]?.GetValue<int>() == 0, "depth.dataset SlotList empty home works [" + emptySlots.Error?.Code + "]");
            var emptyList = svc.DatasetList();
            check(emptyList.Ok && emptyList.Result?["count"]?.GetValue<int>() == 0, "depth.dataset DatasetList empty home works [" + emptyList.Error?.Code + "]");
            var missingContract = svc.ContractShow("  no_contract  ", "   ");
            check(missingContract.Ok && missingContract.Result?["found"]?.GetValue<bool>() == false, "depth.dataset ContractShow missing reports found=false [" + missingContract.Error?.Code + "]");
            var manifestEmpty = svc.Manifest();
            check(manifestEmpty.Ok && manifestEmpty.Result?["manifest_digest"]?.GetValue<string>()?.Length == 64, "depth.dataset Manifest returns manifest_digest [" + manifestEmpty.Error?.Code + "]");

            // 契约校验：成功 + 失败报告（不抛异常、valid=false 带 issues）。
            var validContract = svc.ContractValidate(draft);
            check(validContract.Ok && validContract.Result?["valid"]?.GetValue<bool>() == true && Str(validContract.Result, "contract_id") == "sales_contract", "depth.dataset ContractValidate valid draft [" + validContract.Error?.Code + "]");
            var badDraft = draft.DeepClone().AsObject();
            badDraft["columns"]![1]!["name"] = "region";
            var invalidContract = svc.ContractValidate(badDraft);
            check(invalidContract.Ok && invalidContract.Result?["valid"]?.GetValue<bool>() == false && invalidContract.Result?["issues"] is JsonArray { Count: > 0 }, "depth.dataset ContractValidate duplicate column names reports invalid [" + invalidContract.Error?.Code + "]");

            // 写门：confirm=false 零写；confirm=true 落盘；重复注册幂等。
            var registerNo = svc.ContractRegister(draft, false, "2026-12-27T00:00:00Z", "tester");
            check(Fail(registerNo) && registerNo.Error!.Code == "NF-DS-012", "depth.dataset ContractRegister without confirm rejected [" + registerNo.Error?.Code + "]");
            check(!Directory.EnumerateFiles(home, "*.json", SearchOption.AllDirectories).Any(), "depth.dataset rejected ContractRegister writes nothing");
            var registered = svc.ContractRegister(draft, true, "2026-12-27T00:00:00Z", "tester");
            check(registered.Ok && Str(registered.Result, "action") == "register-contract" && registered.Result?["already"]?.GetValue<bool>() == false, "depth.dataset ContractRegister confirm=true succeeds [" + registered.Error?.Code + "]");
            var registeredAgain = svc.ContractRegister(draft, true);
            check(registeredAgain.Ok && registeredAgain.Result?["already"]?.GetValue<bool>() == true, "depth.dataset ContractRegister same content is idempotent [" + registeredAgain.Error?.Code + "]");

            // 行数据校验：有效 CSV / 无效 CSV / JSON 格式 / inline 契约。
            var validData = svc.ValidateData("  sales_contract  ", ValidCsv, "csv", "sales.csv", "sales", "1.0.0");
            check(validData.Ok && validData.Result?["valid"]?.GetValue<bool>() == true, "depth.dataset ValidateData valid CSV [" + validData.Error?.Code + "]");
            var invalidData = svc.ValidateData("sales_contract", "region,amount,qty\neast,not-a-number,0\n", "csv", "bad.csv");
            check(invalidData.Ok && invalidData.Result?["valid"]?.GetValue<bool>() == false && invalidData.Result?["issues"] is JsonArray { Count: > 0 }, "depth.dataset ValidateData bad values reports issues [" + invalidData.Error?.Code + "]");
            var blankFormat = svc.ValidateData("sales_contract", ValidCsv, "   ", "   ", "   ", "   ");
            check(blankFormat.Ok && blankFormat.Result?["valid"]?.GetValue<bool>() == true, "depth.dataset ValidateData blank format/source/slot/version default branches [" + blankFormat.Error?.Code + "]");
            var inlineData = svc.ValidateDataWithContract(draft, ValidCsv, "csv", "sales.csv", "sales");
            check(inlineData.Ok && inlineData.Result?["valid"]?.GetValue<bool>() == true, "depth.dataset ValidateDataWithContract valid CSV [" + inlineData.Error?.Code + "]");
            var inlineBlank = svc.ValidateDataWithContract(draft, "", "   ", "   ", "   ");
            check(inlineBlank.Ok && inlineBlank.Result?["valid"]?.GetValue<bool>() == false, "depth.dataset ValidateDataWithContract empty text is invalid [" + inlineBlank.Error?.Code + "]");

            // 导入：未确认拒绝；确认导入产生 dataset id；坏数据拒。
            var importNo = svc.Import("sales_contract", ValidCsv, "csv", "sales.csv", "sales", false, "2026-12-27T00:00:00Z", "tester");
            check(Fail(importNo) && importNo.Error!.Code == "NF-DS-012", "depth.dataset Import without confirm rejected [" + importNo.Error?.Code + "]");
            var imported = svc.Import("  sales_contract  ", ValidCsv, "csv", "sales.csv", "sales", true, "2026-12-27T00:00:00Z", "by-depth");
            var datasetId = Str(imported.Result, "id");
            check(imported.Ok && datasetId.StartsWith("ds_", StringComparison.Ordinal) && imported.Result?["row_count"]?.GetValue<int>() == 2, "depth.dataset Import writes dataset and reports rows [" + imported.Error?.Code + " " + imported.Error?.Message + "]");
            var importBad = svc.Import("sales_contract", "region,amount,qty\neast,x,0\n", "json", "x.json", "  ", true);
            check(Fail(importBad), "depth.dataset Import invalid data rejected [" + importBad.Error?.Code + "]");
            var importBlank = svc.Import("sales_contract", ValidCsv, "   ", "   ", "sales", true);
            check(importBlank.Ok, "depth.dataset Import blank format/source branches default to csv/dataset.name [" + importBlank.Error?.Code + "]");
            var importBlankSlot = svc.Import("sales_contract", ValidCsv, "csv", "sales.csv", "   ", true);
            check(Fail(importBlankSlot) && importBlankSlot.Error!.Code == "NF-DS-004", "depth.dataset Import blank slot rejected NF-DS-004 [" + importBlankSlot.Error?.Code + "]");

            // 读取/复核：show/list/verify（正确源文本 pass；错误源文本 stale；未给 text 不比对源）。
            var shown = svc.DatasetShow("  " + datasetId + "  ");
            check(shown.Ok && shown.Result?["found"]?.GetValue<bool>() == true && shown.Result?["dataset"] is JsonObject, "depth.dataset DatasetShow returns dataset [" + shown.Error?.Code + "]");
            var shownMissing = svc.DatasetShow("ds_missing");
            check(shownMissing.Ok && shownMissing.Result?["found"]?.GetValue<bool>() == false, "depth.dataset DatasetShow missing reports found=false [" + shownMissing.Error?.Code + "]");
            var listed = svc.DatasetList("  sales  ", "  sales_contract  ");
            check(listed.Ok && listed.Result?["count"]?.GetValue<int>() >= 1, "depth.dataset DatasetList filters by slot/contract [" + listed.Error?.Code + "]");
            var listedBlank = svc.DatasetList("   ", "   ");
            check(listedBlank.Ok && listedBlank.Result?["count"]?.GetValue<int>() >= 1, "depth.dataset DatasetList blank filters are omitted [" + listedBlank.Error?.Code + "]");
            var verified = svc.DatasetVerify("  " + datasetId + "  ");
            check(verified.Ok && verified.Result?["verdict"]?.GetValue<string>() == "pass" && verified.Result?["ok"]?.GetValue<bool>() == true, "depth.dataset DatasetVerify stored dataset passes [" + verified.Error?.Code + "]");
            var verifiedText = svc.DatasetVerify(datasetId, ValidCsv);
            check(verifiedText.Ok && verifiedText.Result?["verdict"]?.GetValue<string>() == "pass", "depth.dataset DatasetVerify with matching source text passes [" + verifiedText.Error?.Code + "]");
            var stale = svc.DatasetVerify(datasetId, "region,amount,qty\nwest,20,3\n");
            check(stale.Ok && stale.Result?["verdict"]?.GetValue<string>() == "stale" && stale.Result?["ok"]?.GetValue<bool>() == false, "depth.dataset DatasetVerify mismatched source reports stale [" + stale.Error?.Code + "]");

            // 槽位：列表/详情/写门/save 成功。
            var slots = svc.SlotList();
            check(slots.Ok && slots.Result?["count"]?.GetValue<int>() >= 1, "depth.dataset SlotList includes imported slot [" + slots.Error?.Code + "]");
            var slotPolluted = svc.SlotShow("  sales  ");
            check(slotPolluted.Ok && slotPolluted.Result?["found"]?.GetValue<bool>() == true, "depth.dataset SlotShow found [" + slotPolluted.Error?.Code + "]");
            var slotMissing = svc.SlotShow("no_such_slot");
            check(slotMissing.Ok && slotMissing.Result?["found"]?.GetValue<bool>() == false, "depth.dataset SlotShow missing reports found=false [" + slotMissing.Error?.Code + "]");
            var slotSaveNo = svc.SlotSave("sales", "sales_contract", datasetId, false);
            check(Fail(slotSaveNo) && slotSaveNo.Error!.Code == "NF-DS-012", "depth.dataset SlotSave without confirm rejected [" + slotSaveNo.Error?.Code + "]");
            var slotSaved = svc.SlotSave("sales", "sales_contract", "  " + datasetId + "  ", true, "1.0.0", "销售槽位");
            check(slotSaved.Ok, "depth.dataset SlotSave confirm=true succeeds [" + slotSaved.Error?.Code + " " + slotSaved.Error?.Message + "]");
            var slotSaved2 = svc.SlotSave("sales", "sales_contract", datasetId, true);
            check(slotSaved2.Ok, "depth.dataset SlotSave minimal optionals succeeds [" + slotSaved2.Error?.Code + "]");

            // 绑定/换数据/重装配/产物：先覆盖真实失败与只读报告。
            var badBinding = new JsonObject { ["kind"] = "table", ["slot"] = "sales", ["rows"] = new JsonArray() };
            var bindingValidated = svc.BindingValidate(badBinding, datasetId);
            check(bindingValidated.Ok && bindingValidated.Result?["binding"] is null, "depth.dataset BindingValidate invalid draft reports no binding [" + bindingValidated.Error?.Code + "]");
            var bindingValidatedBlank = svc.BindingValidate(new JsonObject(), "   ");
            check(bindingValidatedBlank.Ok, "depth.dataset BindingValidate blank dataset_id branch [" + bindingValidatedBlank.Error?.Code + "]");
            var bindingNo = svc.BindingSave(badBinding, false);
            check(Fail(bindingNo) && bindingNo.Error!.Code == "NF-DS-012", "depth.dataset BindingSave without confirm rejected [" + bindingNo.Error?.Code + "]");
            var bindingSaveBad = svc.BindingSave(badBinding, true, "2026-12-27T00:00:00Z", "tester");
            check(Fail(bindingSaveBad), "depth.dataset BindingSave invalid binding rejected [" + bindingSaveBad.Error?.Code + "]");
            var bindings = svc.BindingList();
            check(bindings.Ok && bindings.Result?["count"]?.GetValue<int>() == 0, "depth.dataset BindingList empty works [" + bindings.Error?.Code + "]");
            var bindingsSlot = svc.BindingList("  sales  ");
            check(bindingsSlot.Ok, "depth.dataset BindingList slot filter branch [" + bindingsSlot.Error?.Code + "]");
            var bindingShown = svc.BindingShow("bd_missing");
            check(bindingShown.Ok && bindingShown.Result?["found"]?.GetValue<bool>() == false, "depth.dataset BindingShow missing reports found=false [" + bindingShown.Error?.Code + "]");
            var swapPreview = svc.SwapPreview("  sales  ", "  " + datasetId + "  ");
            check(swapPreview.Ok && swapPreview.Result?["can_swap"]?.GetValue<bool>() == true, "depth.dataset SwapPreview same dataset can_swap [" + swapPreview.Error?.Code + "]");
            var swapNo = svc.SwapApply("sales", datasetId, false);
            check(Fail(swapNo) && swapNo.Error!.Code == "NF-DS-012", "depth.dataset SwapApply without confirm rejected [" + swapNo.Error?.Code + "]");
            var swapBad = svc.SwapApply("sales", "ds_missing", true);
            check(Fail(swapBad), "depth.dataset SwapApply unknown dataset rejected [" + swapBad.Error?.Code + "]");
            var reassemble = svc.Reassemble("  sales  ", "  " + datasetId + "  ", new[] { "bd_a", "bd_b" }, "ds_old");
            check(Fail(reassemble), "depth.dataset Reassemble unknown bindings rejected [" + reassemble.Error?.Code + "]");
            var reassembleNoBindings = svc.Reassemble("sales", datasetId);
            check(Fail(reassembleNoBindings) && reassembleNoBindings.Error!.Code == "NF-DS-018", "depth.dataset Reassemble without bindings rejected NF-DS-018 [" + reassembleNoBindings.Error?.Code + "]");
            var outputNo = svc.OutputSave("  sales  ", "  " + datasetId + "  ", new[] { "bd_a" }, "out/x.md", false);
            check(Fail(outputNo) && outputNo.Error!.Code == "NF-DS-012", "depth.dataset OutputSave without confirm rejected [" + outputNo.Error?.Code + "]");
            var outputBad = svc.OutputSave("sales", datasetId, new[] { "bd_missing" }, "out/x.md", true);
            check(Fail(outputBad), "depth.dataset OutputSave unknown binding rejected [" + outputBad.Error?.Code + "]");
            var outputShown = svc.OutputShow(new string('0', 64));
            check(outputShown.Ok && outputShown.Result?["found"]?.GetValue<bool>() == false, "depth.dataset OutputShow missing reports found=false [" + outputShown.Error?.Code + "]");
            var manifest = svc.Manifest();
            check(manifest.Ok && manifest.Result?["contracts"] is JsonArray { Count: >= 1 } && manifest.Result?["datasets"] is JsonArray { Count: >= 1 } && manifest.Result?["slots"] is JsonArray { Count: >= 1 }, "depth.dataset Manifest summarizes contracts/datasets/slots [" + manifest.Error?.Code + "]");
            var orderView = svc.OrderView(new JsonObject { ["id"] = "po_1", ["inputs"] = new JsonArray() });
            check(orderView.Ok && orderView.Result?["schema"]?.GetValue<string>() == "nf-dataset-order-view/1", "depth.dataset OrderView returns nf-dataset-order-view/1 [" + orderView.Error?.Code + "]");
        }
        catch (Exception ex)
        {
            check(false, "depth.dataset crashed: " + ex.Message);
        }
        finally
        {
            CoreTestSupport.TryDelete(home);
        }
    }
}