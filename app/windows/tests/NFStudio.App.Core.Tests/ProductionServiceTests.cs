using System.Text.Json.Nodes;
using NFStudio.App.Core;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>G-04：ProductionService 真实行为测试——真核心 import/draft/quick-assemble/workbench/agent-report/export/run，全部走临时目录隔离。</summary>
internal static class ProductionServiceTests
{
    private static JsonObject SafePolicy() => new()
    {
        ["schema"] = "nf-agent-policy/1", ["id"] = "policy-main", ["default_profile"] = "safe",
        ["os_scope"] = "workspace", ["audit"] = "off", ["evidence"] = true,
        ["disclaimer"] = new JsonObject { ["accepted"] = false },
    };

    private static JsonObject BalancedPolicy() => new()
    {
        ["schema"] = "nf-agent-policy/1", ["id"] = "policy-main", ["default_profile"] = "balanced",
        ["os_scope"] = "workspace", ["audit"] = "auto", ["evidence"] = true,
        ["disclaimer"] = new JsonObject { ["accepted"] = false },
    };

    private static bool Envelope(CoreResponse r) => r.Ok ? r.Error is null && r.Result is not null : r.Error is not null;

    public static void Run(Action<bool, string> check)
    {
        var client = CoreTestSupport.TryLoad();
        if (client is null)
        {
            if (CoreTestSupport.LoadError is { } loadErr) check(false, "g04.prod native core load: " + loadErr);
            return;
        }

        var home = CoreTestSupport.NewHome("prod");
        try
        {
            var svc = new ProductionService(client);
            check(svc.AbiVersion.Length > 0 && ReferenceEquals(svc.Client, client), "g04.prod ABI + Client exposed");

            // ImportFile：真实 markdown 导入 + 不存在文件透传核心错误。
            var inputDir = Path.Combine(home, "import");
            Directory.CreateDirectory(inputDir);
            var mdFile = Path.Combine(inputDir, "doc.md");
            CoreTestSupport.WriteText(mdFile, "# 开篇\n\n正文甲\n\n## 结尾\n\n正文乙\n");
            var imported = svc.ImportFile(mdFile);
            check(imported.Ok && imported.Result?["schema"]?.GetValue<string>() == "nf-import/1"
                && imported.Result?["source"]?["name"]?.GetValue<string>() == "doc.md"
                && imported.Result?["detected"]?["format"]?.GetValue<string>() == "markdown"
                && imported.Result?["source"]?["kind"]?.GetValue<string>() == "file",
                "g04.prod ImportFile real markdown -> nf-import/1 [" + imported.Error?.Code + "]");
            var missingImport = svc.ImportFile(Path.Combine(inputDir, "missing.md"));
            check(!missingImport.Ok && missingImport.Error is not null, "g04.prod ImportFile missing file fails closed [" + missingImport.Error?.Code + "]");

            // Build：空正文两层前置拒绝；标题缺省回退「未命名」；真实 draft-create + quick-assemble。
            var blank = svc.Build("t", "  \n\t ");
            check(!blank.Ok && blank.Exit == 2 && blank.Error?.Code == "NF-E-003" && blank.Result is null, "g04.prod Build whitespace text -> NF-E-003 exit 2");
            var nullText = svc.Build("t", null!);
            check(!nullText.Ok && nullText.Error?.Code == "NF-E-003", "g04.prod Build null text -> NF-E-003");
            var built = svc.Build("", "# 开篇\n\n正文甲\n\n## 结尾\n\n正文乙");
            check(built.Ok && built.Result?["meta"]?["schema"]?.GetValue<string>() == "nf-assemble-result/1"
                && (built.Result?["markdown"]?.GetValue<string>()?.Contains("正文甲") ?? false)
                && built.Result?["spec"]?["schema"]?.GetValue<string>() == "nf-md-spec/1"
                && built.Result?["plan"]?["schema"]?.GetValue<string>() == "nf-assembly-plan/1",
                "g04.prod Build real draft-create + quick-assemble [" + built.Error?.Code + " " + built.Error?.Message + "]");
            var builtNamed = svc.Build("有标题", "# 开篇\n\n正文甲");
            check(builtNamed.Ok && ProductionService.MarkdownOf(builtNamed).Contains("正文甲"), "g04.prod Build explicit title succeeds");

            // BuildV2：inputs/claims 的 null / 空 / 非空分支，真实 workbench-assemble-v2。
            var v2 = svc.BuildV2("V2", "# 标题\n\n正文内容");
            check(v2.Ok && v2.Result?["plan"]?["schema"]?.GetValue<string>() == "nf-assembly-plan/2"
                && v2.Result?["markdown"]?.GetValue<string>()?.Contains("正文内容") == true, "g04.prod BuildV2 bare draft succeeds [" + v2.Error?.Code + "]");
            var v2BlankTitle = svc.BuildV2("   ", "正文内容");
            check(v2BlankTitle.Ok, "g04.prod BuildV2 whitespace title falls back to 未命名 [" + v2BlankTitle.Error?.Code + "]");
            var v2EmptyText = svc.BuildV2("V2", " \t ");
            check(!v2EmptyText.Ok && v2EmptyText.Exit == 2 && v2EmptyText.Error?.Code == "NF-E-003", "g04.prod BuildV2 whitespace text -> NF-E-003 exit 2");
            var v2NullText = svc.BuildV2("V2", null!);
            check(!v2NullText.Ok && v2NullText.Error?.Code == "NF-E-003", "g04.prod BuildV2 null text -> NF-E-003");
            var v2EmptyInputsAndClaims = svc.BuildV2("V2", "# 标题\n\n正文内容", Array.Empty<JsonObject>(), new JsonObject());
            check(v2EmptyInputsAndClaims.Ok && v2EmptyInputsAndClaims.Result?["markdown"]?.GetValue<string>()?.Contains("正文内容") == true,
                "g04.prod BuildV2 empty inputs/claims still assembles [" + v2EmptyInputsAndClaims.Error?.Code + "]");
            var v2Slot = v2.Result?["spec"]?["slots"]?.AsArray()?.FirstOrDefault()?["id"]?.GetValue<string>();
            check(!string.IsNullOrEmpty(v2Slot), "g04.prod BuildV2 returns slot id for inputs");
            var v2Inputs = svc.BuildV2("V2", "# 标题\n\n正文内容", null, new JsonObject { [v2Slot ?? "SLOT-01"] = "替换素材正文" });
            check(v2Inputs.Ok && v2Inputs.Result?["markdown"]?.GetValue<string>()?.Contains("替换素材正文") == true,
                "g04.prod BuildV2 explicit slot inputs reach core [" + v2Inputs.Error?.Code + " " + v2Inputs.Error?.Message + "]");
            var claim = new JsonObject { ["id"] = "c1", ["text"] = "正文内容", ["sentence"] = "正文内容" };
            var v2Claims = svc.BuildV2("V2", "# 标题\n\n正文内容", new[] { claim });
            check(v2Claims.Ok && v2Claims.Result?["plan"]?["steps"] is JsonArray, "g04.prod BuildV2 claims reach core [" + v2Claims.Error?.Code + "]");

            // AgentReport：标题回退 / 空正文 / module / outDir 分支，真实 agent-report-v2。
            var ar = svc.AgentReport("Agent", "# 标题\n\n正文", SafePolicy());
            check(ar.Ok && ar.Result?["plan"]?["schema"]?.GetValue<string>() == "nf-assembly-plan/2"
                && ar.Result?["markdown"]?.GetValue<string>()?.Contains("正文") == true, "g04.prod AgentReport safe policy succeeds [" + ar.Error?.Code + "]");
            var arBlankTitle = svc.AgentReport("   ", "# 标题\n\n正文", SafePolicy(), null, "   ");
            check(arBlankTitle.Ok, "g04.prod AgentReport blank title + whitespace outDir succeeds [" + arBlankTitle.Error?.Code + "]");
            var arEmpty = svc.AgentReport("t", "  ", SafePolicy());
            check(!arEmpty.Ok && arEmpty.Exit == 2 && arEmpty.Error?.Code == "NF-E-003", "g04.prod AgentReport blank text -> NF-E-003 exit 2");
            var arNull = svc.AgentReport("t", null!, SafePolicy());
            check(!arNull.Ok && arNull.Error?.Code == "NF-E-003", "g04.prod AgentReport null text -> NF-E-003");
            var agentOut = Path.Combine(home, "agent-out");
            var arExported = svc.AgentReport("Agent report", "# 标题\n\n正文", BalancedPolicy(), null, agentOut);
            check(arExported.Ok && Directory.Exists(agentOut) && arExported.Result?["export"]?["schema"]?.GetValue<string>() == "nf-export-manifest/1",
                "g04.prod AgentReport balanced + outDir writes export [" + arExported.Error?.Code + "]");
            var module = new JsonObject { ["schema"] = "nf-module/1", ["id"] = "mod-g04", ["version"] = "2.0.0", ["title"] = "自定义", ["kind"] = "section" };
            var arModule = svc.AgentReport("Agent", "# 标题\n\n正文", SafePolicy(), module);
            check(arModule.Ok, "g04.prod AgentReport module reaches core [" + arModule.Error?.Code + " " + arModule.Error?.Message + "]");

            // Export：七种受支持格式逐一走真实核心；非法格式在 C# 前置拒绝；标题缺省回退。
            var mdOut = Path.Combine(home, "export-md");
            Directory.CreateDirectory(mdOut);
            var exportedMd = svc.Export("", "# 导出\n\n正文\n", mdOut, "md");
            check(exportedMd.Ok && exportedMd.Result?["schema"]?.GetValue<string>() == "nf-export-manifest/1"
                && exportedMd.Result?["format"]?.GetValue<string>() == "md"
                && File.Exists(Path.Combine(mdOut, "result.md"))
                && File.ReadAllText(Path.Combine(mdOut, "result.md")).Contains("正文"),
                "g04.prod Export md writes result.md + manifest [" + exportedMd.Error?.Code + "]");
            var titledOut = Path.Combine(home, "export-titled");
            Directory.CreateDirectory(titledOut);
            var exportedTitled = svc.Export("显式标题", "# 导出\n正文\n", titledOut, "md");
            check(exportedTitled.Ok && File.Exists(Path.Combine(titledOut, "result.md")), "g04.prod Export explicit title succeeds");
            foreach (var fmt in new[] { "docx", "zip", "json", "html", "epub", "pdf" })
            {
                var dir = Path.Combine(home, "export-" + fmt);
                Directory.CreateDirectory(dir);
                var r = svc.Export("导出", "# 导出\n\n正文\n", dir, fmt);
                check(Envelope(r), "g04.prod Export " + fmt + " returns core envelope");
                if (!r.Ok && r.Error is not null) check(r.Error.Code.StartsWith("NF-", StringComparison.Ordinal), "g04.prod Export " + fmt + " error carries NF code");
            }
            var badFormat = svc.Export("t", "# x", mdOut, "doc");
            check(!badFormat.Ok && badFormat.Exit == 2 && badFormat.Error?.Code == "NF-E-003"
                && (badFormat.Error?.Message.Contains("不支持的导出格式") ?? false), "g04.prod Export unsupported format rejected by wrapper");
            var badNullFormat = svc.Export("t", "# x", mdOut, null!);
            check(!badNullFormat.Ok && badNullFormat.Error?.Code == "NF-E-003", "g04.prod Export null format rejected by wrapper");
            // 非法格式族：覆盖 pattern 匹配的 null / 长度 / 首字符 / 逐项比较各分支（都必须在 wrapper 前置拒绝，不触核心）。
            foreach (var bad in new[] { "", " ", "ab", "d000", "e000", "f000", "g000", "h000", "i000", "j000", "abcd", "z000", "p000", "document", "MD", "DOCX", "md " })
            {
                var r = svc.Export("t", "# x", mdOut, bad);
                check(!r.Ok && r.Exit == 2 && r.Error?.Code == "NF-E-003" && r.Result is null,
                    "g04.prod Export unsupported format '" + bad + "' rejected by wrapper [" + r.Error?.Code + "]");
            }

            // MarkdownOf：成功结果 / null result / 缺 markdown 字段。
            check(ProductionService.MarkdownOf(built).Contains("正文甲"), "g04.prod MarkdownOf reads markdown on success");
            check(ProductionService.MarkdownOf(blank) == "", "g04.prod MarkdownOf null result -> empty");
            check(ProductionService.MarkdownOf(new CoreResponse(true, 0, new JsonObject(), null)) == "", "g04.prod MarkdownOf missing markdown -> empty");

            // Validate：用 BuildV2 真实 spec/plan 走 L0 与显式 L1；空 spec 也返回报告而不是异常。
            var realSpec = v2.Result?["spec"]?.DeepClone().AsObject() ?? new JsonObject();
            var realPlan = v2.Result?["plan"]?.DeepClone().AsObject() ?? new JsonObject();
            var realMd = v2.Result?["markdown"]?.GetValue<string>() ?? "# 标题\n\n正文内容\n";
            var valL0 = svc.Validate(realMd, realSpec, realPlan);
            check(valL0.Ok && valL0.Result is not null, "g04.prod Validate L0 default reaches core [" + valL0.Error?.Code + "]");
            var valL1 = svc.Validate(realMd, realSpec, realPlan, "L1");
            check(valL1.Ok && valL1.Result is not null, "g04.prod Validate explicit L1 reaches core [" + valL1.Error?.Code + "]");
            var valEmpty = svc.Validate("# x", new JsonObject(), new JsonObject());
            check(Envelope(valEmpty), "g04.prod Validate empty spec/plan returns envelope");

            // RunAssemble / ResumeAssemble / RollbackAssemble：真实 nf-run/1 与目录创建。
            var runDir = Path.Combine(home, "run-all");
            var run = svc.RunAssemble(realPlan, runDir);
            check(run.Ok && run.Result?["schema"]?.GetValue<string>() == "nf-run/1" && run.Result?["status"] is not null && Directory.Exists(runDir),
                "g04.prod RunAssemble default mode=all produces nf-run/1 [" + run.Error?.Code + " " + run.Error?.Message + "]");
            var resume = svc.ResumeAssemble(runDir, true);
            check(Envelope(resume), "g04.prod ResumeAssemble(true) returns core envelope");
            var resumeNo = svc.ResumeAssemble(runDir, false);
            check(Envelope(resumeNo), "g04.prod ResumeAssemble(false) returns core envelope");
            var changedPlan = realPlan.DeepClone().AsObject();
            var changedStep = changedPlan["steps"] is JsonArray stepRows && stepRows.Count > 0 ? stepRows[0]?.AsObject() : null;
            check(changedStep is not null, "g04.prod plan has step for stale recompute probe");
            if (changedStep is not null) changedStep["inputs_digest"] = JsonValue.Create(new string('f', 64));
            var staleResume = svc.ResumeAssemble(runDir, false, plan: changedPlan);
            check(!staleResume.Ok && staleResume.Error?.Code == "NF-ASM-011", "g04.prod ResumeAssemble(changed plan) reports NF-ASM-011 [" + staleResume.Error?.Code + "]");
            var recomputed = svc.ResumeAssemble(runDir, false, recompute: true, plan: changedPlan);
            var recomputedStatus = recomputed.Result?["status"]?.GetValue<string>() ?? "<none>";
            check(recomputed.Ok && (recomputedStatus == "completed" || recomputedStatus == "awaiting_gate"), "g04.prod ResumeAssemble(recompute:true, changed plan) advances/recompletes [" + recomputedStatus + " " + recomputed.Error?.Code + " " + recomputed.Error?.Message + "]");
            check(recomputedStatus == "awaiting_gate" || recomputedStatus == "completed", "g04.prod changed-plan recompute enters expected state [" + recomputedStatus + "]");
            var rollback = svc.RollbackAssemble(runDir);
            check(Envelope(rollback), "g04.prod RollbackAssemble returns core envelope");
            var dryDir = Path.Combine(home, "run-dry");
            var dry = svc.RunAssemble(realPlan, dryDir, "dry_run");
            check(Envelope(dry) && Directory.Exists(dryDir), "g04.prod RunAssemble explicit dry_run creates run dir + envelope");
            var missingRun = Path.Combine(home, "run-missing");
            Directory.CreateDirectory(missingRun);
            var resumeMissing = svc.ResumeAssemble(missingRun, true);
            check(!resumeMissing.Ok && resumeMissing.Error is not null, "g04.prod ResumeAssemble missing/empty run fails with core error [" + resumeMissing.Error?.Code + "]");
            var rollbackMissing = svc.RollbackAssemble(missingRun);
            check(!rollbackMissing.Ok && rollbackMissing.Error is not null, "g04.prod RollbackAssemble missing run fails with core error [" + rollbackMissing.Error?.Code + "]");
            var templates = new ProductionTemplateService(home);
            var templateList = templates.ListTemplates();
            check(ProductionTemplateService.ReadChoices(templateList).Count == 0, "g04.prod ProductionTemplateService typed choices parse empty CLI list");
            check(templateList.Ok && templateList.Result?["schema"]?.GetValue<string>() == "nf-production-template-list/1" && templateList.Result?["templates"] is JsonArray, "g04.prod ProductionTemplateService list real CLI returns nf-production-template-list/1 [" + templateList.Error?.Code + " " + templateList.Error?.Message + "]");
            var missingSave = templates.SaveTemplate("po_missing", "UIA模板");
            check(!missingSave.Ok && missingSave.Error?.Code == "NF-PTM-003", "g04.prod ProductionTemplateService save missing source fails closed [" + missingSave.Error?.Code + "]");
            var missingInstantiate = templates.InstantiateTemplate("pt_missing", "{}");
            check(!missingInstantiate.Ok && missingInstantiate.Error is not null, "g04.prod ProductionTemplateService instantiate missing template fails closed [" + missingInstantiate.Error?.Code + "]");
            check(ProductionTemplateService.InstantiatedOrderId(missingInstantiate) == "", "g04.prod ProductionTemplateService created-id parser is fail-safe on error");
            var batches = new OrderBatchService(home);
            var batchList = batches.ListBatches();
            check(batchList.Ok && batchList.Result?["schema"]?.GetValue<string>() == "nf-order-batch-list/1", "g04.prod OrderBatchService list real CLI returns nf-order-batch-list/1 [" + batchList.Error?.Code + " " + batchList.Error?.Message + "]");
            check(OrderBatchService.ReadSummaries(batchList).Count == 0, "g04.prod OrderBatchService typed summaries parse empty CLI list");
            var missingBatch = batches.ShowBatch("ob_missing");
            check(!missingBatch.Ok && missingBatch.Error?.Code == "NF-OBD-005", "g04.prod OrderBatchService show missing batch fails closed [" + missingBatch.Error?.Code + "]");
            check(OrderBatchService.ReadDetail(missingBatch) is null, "g04.prod OrderBatchService detail parser returns null for missing batch");
            var badBatchPlan = batches.PlanBatch("pt_missing", "missing.csv", "[]");
            var badBatchRun = batches.RunBatch("pt_missing", "missing.csv", "[]");
            check(!badBatchRun.Ok && badBatchRun.Error is not null && OrderBatchService.ReadRunSummary(badBatchRun) is null, "g04.prod OrderBatchService run missing template fails closed [" + badBatchRun.Error?.Code + "]");
            check(OrderBatchService.ReadSummaries(batches.ListBatches()).Count == 0, "g04.prod failed OrderBatchService run writes no batch");
            var missingRetry = batches.RetryBatch("ob_missing", 1);
            check(!missingRetry.Ok && missingRetry.Error?.Code == "NF-OBD-005", "g04.prod OrderBatchService retry missing batch fails closed [" + missingRetry.Error?.Code + "]");
            check(!badBatchPlan.Ok && badBatchPlan.Error is not null && OrderBatchService.ReadPlan(badBatchPlan) is null, "g04.prod OrderBatchService read-only plan fails closed before writing [" + badBatchPlan.Error?.Code + "]");
            // batch typed parser payloads: synthetic envelopes pin success and failed-row shapes without writing.
            var demoBatchList = CoreResponse.Parse("{\"ok\":true,\"exit\":0,\"result\":{\"batches\":[{\"id\":\"ob_demo\",\"created_at\":\"2026-01-01\",\"summary\":{\"total\":3,\"succeeded\":1,\"failed\":1,\"queued\":1}}]}}");
            var demoBatchPlan = CoreResponse.Parse("{\"ok\":true,\"exit\":0,\"result\":{\"schema\":\"nf-order-batch-plan/1\",\"valid\":true,\"summary\":{\"total\":2,\"valid\":2,\"invalid\":0}}}");
            var demoBatchRun = CoreResponse.Parse("{\"ok\":false,\"exit\":1,\"error\":{\"code\":\"NF-OBD-015\",\"message\":\"m\",\"fix\":\"f\"},\"result\":{\"batch_id\":\"ob_demo\",\"summary\":{\"total\":3,\"succeeded\":2,\"failed\":1,\"queued\":0}}}");
            var demoBatchDetail = CoreResponse.Parse("{\"ok\":true,\"exit\":0,\"result\":{\"batch_id\":\"ob_demo\",\"summary\":{\"total\":3,\"succeeded\":2,\"failed\":1,\"queued\":0},\"batch\":{\"rows\":[{\"row\":2,\"status\":\"failed\",\"error\":{\"code\":\"NF-X\",\"message\":\"bad row\"}},{\"row\":1,\"status\":\"succeeded\"}]}}}");
            var demoSummaries = OrderBatchService.ReadSummaries(demoBatchList);
            check(demoSummaries.Count == 1 && demoSummaries[0].Id == "ob_demo" && demoSummaries[0].Total == 3 && demoSummaries[0].Succeeded == 1 && demoSummaries[0].Failed == 1 && demoSummaries[0].Queued == 1, "g04.prod OrderBatchService typed list parser preserves counts");
            var demoBadPlan = CoreResponse.Parse("{\"ok\":false,\"exit\":1,\"error\":{\"code\":\"NF-OBD-015\",\"message\":\"m\",\"fix\":\"f\"},\"result\":{\"schema\":\"nf-order-batch-plan/1\",\"valid\":false,\"summary\":{\"total\":2,\"valid\":1,\"invalid\":1},\"rows\":[{\"row\":2,\"valid\":false,\"issues\":[{\"code\":\"NF-OBD-012\",\"message\":\"duplicate key\",\"fix\":\"make key unique\"}]}]}}");
            var demoBadPlanSummary = OrderBatchService.ReadPlan(demoBadPlan);
            check(demoBadPlanSummary is { Valid: false, InvalidRows: 1 } && demoBadPlanSummary.Issues.Count == 1 && demoBadPlanSummary.Issues[0].Row == 2 && demoBadPlanSummary.Issues[0].Code == "NF-OBD-012" && demoBadPlanSummary.Issues[0].Fix == "make key unique", "g04.prod OrderBatchService typed invalid plan keeps first row issue and fix");
            var demoPlan = OrderBatchService.ReadPlan(demoBatchPlan);
            check(demoPlan is { Valid: true, Total: 2, ValidRows: 2, InvalidRows: 0 }, "g04.prod OrderBatchService typed plan parser preserves valid summary");
            var demoRun = OrderBatchService.ReadRunSummary(demoBatchRun);
            check(demoRun is { BatchId: "ob_demo", Total: 3, Succeeded: 2, Failed: 1 }, "g04.prod OrderBatchService typed run parser keeps summary on partial failure");
            var demoDetail = OrderBatchService.ReadDetail(demoBatchDetail);
            check(demoDetail is { BatchId: "ob_demo", Failed: 1 } && demoDetail.FailedRows.Count == 1 && demoDetail.FailedRows[0].Row == 2 && demoDetail.FailedRows[0].Code == "NF-X", "g04.prod OrderBatchService typed detail parser preserves failed row reason");
            var missingTemplate = templates.ShowTemplate("pt_missing");
            check(!missingTemplate.Ok && missingTemplate.Error is not null, "g04.prod ProductionTemplateService show missing template fails closed [" + missingTemplate.Error?.Code + "]");
        }
        finally { CoreTestSupport.TryDelete(home); }
    }
}
