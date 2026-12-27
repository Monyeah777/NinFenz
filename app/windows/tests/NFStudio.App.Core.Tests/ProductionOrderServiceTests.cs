using System.Text.Json.Nodes;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.Orders;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>G-04：ProductionOrderService 真实行为测试——真核心 order-*/canonical/assemble/param/lock/repro 路由 + 文件边界，临时 home 隔离。</summary>
internal static class ProductionOrderServiceTests
{
    private static JsonObject Obj(string json) => JsonNode.Parse(json)!.AsObject();

    private static JsonObject MinimalInventory() =>
        Obj("""{"schema":"nf-can-build-inventory/1","packs":[],"modules":[],"assets":[],"gates":[],"recipes":[]}""");

    private static JsonObject ParamsSchema() =>
        Obj("""{"type":"object","additionalProperties":false,"properties":{"tone":{"type":"string","enum":["formal","friendly"],"default":"formal"},"max_words":{"type":"integer","minimum":300,"maximum":5000,"default":1200}},"required":["tone"]}""");

    private static JsonObject GoalSpec() =>
        Obj("""{"schema":"nf-md-spec/1","id":"goal-demo","title":"产品 X 标准说明书","domain":"demo","version":"1.0.0","heading_level":1,"sections":[{"id":"SEC-01","title":"产品概览","order":1,"required":true,"slots":["SLT-01"]},{"id":"SEC-02","title":"功能清单","order":2,"required":true,"slots":["SLT-02"]}],"slots":[{"id":"SLT-01","name":"产品摘要","section":"SEC-01","kind":"text","required":true,"constraints":[{"op":"min_chars","value":1}],"examples":["X 是一款…"],"acceptance":["A-01"],"budget":{"max_chars":200}},{"id":"SLT-02","name":"功能列表","section":"SEC-02","kind":"list","required":false,"constraints":[],"examples":[],"acceptance":[],"budget":{"max_chars":600}}],"constraints":[],"acceptance":[{"id":"A-01","description":"每章至少一段","severity":"error"}],"references":[]}""");

    private static JsonObject BuildPlan(CoreNative client)
    {
        var graph = Obj("""{"schema":"nf-pipeline-graph/2","id":"demo-graph","version":"1.0.0","title":"demo graph","nodes":[],"edges":[]}""");
        var plan = new JsonObject
        {
            ["schema"] = "nf-assembly-plan/2",
            ["pipeline"] = new JsonObject { ["id"] = "demo", ["version"] = "2.0.0", ["digest"] = CoreTestSupport.Hex('4') },
            ["steps"] = new JsonArray(new JsonObject
            {
                ["id"] = "S01", ["node"] = "N02", ["stage"] = "N01", ["executor"] = "module", ["module"] = "mod-aa",
                ["weight"] = 40, ["inputs"] = new JsonArray("SLT-01"), ["outputs"] = new JsonArray("SLT-01"),
            }),
            ["modules"] = new JsonArray(new JsonObject { ["id"] = "mod-aa", ["version"] = "1.0.0", ["digest"] = CoreTestSupport.Hex('a') }),
            ["assets"] = new JsonArray(),
            ["slots"] = new JsonArray("SLT-01"),
            ["output"] = new JsonObject { ["form"] = "md", ["path"] = "result.md" },
            ["fallback"] = new JsonObject { ["on_failure"] = "abort", ["max_retries"] = 0 },
            ["settings"] = new JsonObject { ["seed"] = 42 },
            ["provenance"] = new JsonObject { ["graph_digest"] = CoreTestSupport.CanonicalDigest(client, graph), ["parent_digest"] = "", ["revision"] = 0, ["author"] = "ai" },
        };
        plan["digest"] = CoreTestSupport.CanonicalDigest(client, plan);
        return plan;
    }

    private static string IdOf(string path)
    {
        var name = System.IO.Path.GetFileName(path);
        return name.EndsWith(".json", StringComparison.OrdinalIgnoreCase) ? name[..^5] : name;
    }

    public static void Run(Action<bool, string> check)
    {
        // coverage-gaps: fake-core protocol failures, lock guard/stale formats and HomePaths retention boundaries.
        ProductionOrderServiceContractTests.Run(check);
        OrderFileLockBoundaryTests.Run(check);
        HomePathsLifecycleTests.Run(check);
        DatasetTextBoundaryTests.Run(check);
        DeliveryVerificationBoundaryTests.Run(check);
        var client = CoreTestSupport.TryLoad();
        RunWithoutCore(check);
        if (client is null)
        {
            if (CoreTestSupport.LoadError is { } loadErr) check(false, "g04.order native core load: " + loadErr);
            return;
        }
        RunWithCore(check, client);
    }

    // ------------------------------------------------------------------ 不需要原生核心也能验证的输入边界/失败分支
    private static void RunWithoutCore(Action<bool, string> check)
    {
        var home = CoreTestSupport.NewHome("order-bare");
        try
        {
            var svc = new ProductionOrderService(null!, home);
            check(svc.Root == System.IO.Path.Combine(home, "orders"), "g04.order Root under home/orders");
            var defaultSvc = new ProductionOrderService(null!);
            check(defaultSvc.Root.EndsWith("orders", StringComparison.OrdinalIgnoreCase), "g04.order default home Root ends orders");
            var emptyList = svc.List();
            check(emptyList.Items.Count == 0 && emptyList.Invalid.Count == 0, "g04.order List missing dir empty");

            var ordersDir = System.IO.Path.Combine(home, "orders");
            Directory.CreateDirectory(ordersDir);
            var badPath = System.IO.Path.Combine(ordersDir, "a-bad.json");
            var arrPath = System.IO.Path.Combine(ordersDir, "b-array.json");
            var missPath = System.IO.Path.Combine(ordersDir, "missing.json");
            CoreTestSupport.WriteText(badPath, "{bad");
            CoreTestSupport.WriteText(arrPath, "[]");
            var badList = svc.List();
            check(badList.Items.Count == 0 && badList.Invalid.Count == 2, "g04.order List keeps invalid files without core");
            check(badList.Invalid.Any(i => i.File == "a-bad.json" && i.Message.Length > 0), "g04.order List invalid JSON reported");
            check(badList.Invalid.Any(i => i.File == "b-array.json" && i.Message.Contains("顶层不是")), "g04.order List non-object reported");

            var readMissing = svc.Read(missPath);
            check(!readMissing.Ok && readMissing.Error?.Code == "NF-ORD-006" && readMissing.Exit == 2, "g04.order Read missing");
            var readBad = svc.Read(badPath);
            check(!readBad.Ok && readBad.Error?.Code == "NF-ORD-007" && readBad.Exit == 1, "g04.order Read corrupt");
            var readArr = svc.Read(arrPath);
            check(!readArr.Ok && readArr.Error?.Code == "NF-ORD-007", "g04.order Read non-object");
            var detMissing = svc.ReadOrderDetail(missPath);
            check(detMissing.View is null && detMissing.Error?.Code == "NF-ORD-006" && detMissing.Error?.Fix.Length > 0, "g04.order ReadOrderDetail missing typed failure");
            var detBad = svc.ReadOrderDetail(badPath);
            check(detBad.View is null && detBad.Error?.Code == "NF-ORD-007", "g04.order ReadOrderDetail corrupt typed failure");

            var plainPath = System.IO.Path.Combine(ordersDir, "plain.json");
            CoreTestSupport.WriteText(plainPath, """{"id":"po_plain"}""");
            var planOkPath = System.IO.Path.Combine(home, "plan.json");
            var planBadPath = System.IO.Path.Combine(home, "plan-bad.json");
            var planArrPath = System.IO.Path.Combine(home, "plan-arr.json");
            CoreTestSupport.WriteText(planOkPath, "{}");
            CoreTestSupport.WriteText(planBadPath, "{bad");
            CoreTestSupport.WriteText(planArrPath, "[]");
            var missingPlanPath = System.IO.Path.Combine(home, "no-such-plan.json");

            // DryRun 输入边界
            check(svc.DryRun(missPath, planOkPath).Error?.Code == "NF-ORD-006", "g04.order DryRun missing order");
            check(svc.DryRun(plainPath, "").Error?.Code == "NF-E-004", "g04.order DryRun empty plan path");
            check(svc.DryRun(plainPath, "   ").Error?.Code == "NF-E-004", "g04.order DryRun whitespace plan path");
            check(svc.DryRun(plainPath, missingPlanPath).Error?.Code == "NF-E-004", "g04.order DryRun missing plan file");
            check(svc.DryRun(badPath, planOkPath).Error?.Code == "NF-DRY-006", "g04.order DryRun corrupt order JSON");
            check(svc.DryRun(arrPath, planOkPath).Error?.Code == "NF-DRY-006", "g04.order DryRun non-object order JSON");
            check(svc.DryRun(plainPath, planBadPath).Error?.Code == "NF-DRY-006", "g04.order DryRun corrupt plan JSON");
            check(svc.DryRun(plainPath, planArrPath).Error?.Code == "NF-DRY-006", "g04.order DryRun non-object plan JSON");
            check(svc.DryRun(badPath, planBadPath).Exit == 1, "g04.order DryRun JSON error exit 1");

            // Explain 输入边界（在调核心之前返回的路径）
            check(svc.Explain(missPath).Error?.Code == "NF-ORD-006", "g04.order Explain missing order");
            check(svc.Explain(badPath).Error?.Code == "NF-ORD-007", "g04.order Explain corrupt order");
            check(svc.Explain(arrPath).Error?.Code == "NF-ORD-007", "g04.order Explain non-object order");
            var noRunsPath = System.IO.Path.Combine(ordersDir, "po_noruns.json");
            CoreTestSupport.WriteText(noRunsPath, """{"id":"po_noruns","runs":[]}""");
            check(svc.Explain(noRunsPath).Error?.Code == "NF-EXPL-008", "g04.order Explain no runs");
            var noRunsKeyPath = System.IO.Path.Combine(ordersDir, "po_norunkey.json");
            CoreTestSupport.WriteText(noRunsKeyPath, """{"id":"po_norunkey"}""");
            check(svc.Explain(noRunsKeyPath).Error?.Code == "NF-EXPL-008", "g04.order Explain missing runs key");
            var oneRunPath = System.IO.Path.Combine(ordersDir, "po_r1.json");
            CoreTestSupport.WriteText(oneRunPath, """{"id":"po_r1","runs":[{"run_dir":"runs/po_r1/r1"}]}""");
            var expMissingProv = svc.Explain(oneRunPath);
            check(expMissingProv.Error?.Code == "NF-EXPL-007" && expMissingProv.Exit == 2, "g04.order Explain missing provenance");
            var runNoDirPath = System.IO.Path.Combine(ordersDir, "po_r2.json");
            CoreTestSupport.WriteText(runNoDirPath, """{"id":"po_r2","runs":[{}]}""");
            check(svc.Explain(runNoDirPath).Error?.Code == "NF-EXPL-007", "g04.order Explain run without run_dir");
            var runJunkPath = System.IO.Path.Combine(ordersDir, "po_r3.json");
            CoreTestSupport.WriteText(runJunkPath, """{"id":"po_r3","runs":["x"]}""");
            check(svc.Explain(runJunkPath).Error?.Code == "NF-EXPL-007", "g04.order Explain non-object run ref");
            var provCorruptRun = System.IO.Path.Combine(home, "runs", "po_r4", "r1");
            CoreTestSupport.WriteText(System.IO.Path.Combine(provCorruptRun, "provenance.json"), "{bad");
            var expProvBad = svc.Explain(oneRunPath.Replace("po_r1", "po_r1"));
            // 使用单独订单避免路径耦合
            var expProvBadPath = System.IO.Path.Combine(ordersDir, "po_r4.json");
            CoreTestSupport.WriteText(expProvBadPath, """{"id":"po_r4","runs":[{"run_dir":"runs/po_r4/r1"}]}""");
            check(svc.Explain(expProvBadPath).Error?.Code == "NF-EXPL-005", "g04.order Explain corrupt provenance caught");
            CoreTestSupport.WriteText(System.IO.Path.Combine(provCorruptRun, "provenance.json"), "{}");
            check(svc.Explain(expProvBadPath).Error?.Code == "NF-EXPL-005", "g04.order Explain missing run.json caught");
            CoreTestSupport.WriteText(System.IO.Path.Combine(provCorruptRun, "run.json"), "{bad");
            check(svc.Explain(expProvBadPath).Error?.Code == "NF-EXPL-005", "g04.order Explain corrupt run.json caught");
            CoreTestSupport.WriteText(System.IO.Path.Combine(provCorruptRun, "run.json"), "{}");
            CoreTestSupport.WriteText(System.IO.Path.Combine(provCorruptRun, "plan.json"), "{bad");
            check(svc.Explain(expProvBadPath).Error?.Code == "NF-EXPL-005", "g04.order Explain corrupt plan.json caught");

            // CanBuild 输入边界
            check(svc.CanBuild(missPath, planOkPath).Error?.Code == "NF-ORD-006", "g04.order CanBuild missing order");
            check(svc.CanBuild(plainPath, "").Error?.Code == "NF-E-004", "g04.order CanBuild empty plan");
            check(svc.CanBuild(plainPath, missingPlanPath).Error?.Code == "NF-E-004", "g04.order CanBuild missing plan");
            check(svc.CanBuild(badPath, planOkPath).Error?.Code == "NF-CAN-002", "g04.order CanBuild corrupt order");
            check(svc.CanBuild(arrPath, planOkPath).Error?.Code == "NF-CAN-002", "g04.order CanBuild non-object order");
            check(svc.CanBuild(plainPath, planBadPath).Error?.Code == "NF-CAN-002", "g04.order CanBuild corrupt plan");
            check(svc.CanBuild(plainPath, planArrPath).Error?.Code == "NF-CAN-002", "g04.order CanBuild non-object plan");
            var invBadPath = System.IO.Path.Combine(home, "inv-bad.json");
            var invArrPath = System.IO.Path.Combine(home, "inv-arr.json");
            CoreTestSupport.WriteText(invBadPath, "{bad");
            CoreTestSupport.WriteText(invArrPath, "[]");
            check(svc.CanBuild(plainPath, planOkPath, System.IO.Path.Combine(home, "inv-missing.json")).Error?.Code == "NF-CAN-007", "g04.order CanBuild explicit inventory missing");
            check(svc.CanBuild(plainPath, planOkPath, invBadPath).Error?.Code == "NF-CAN-001", "g04.order CanBuild corrupt inventory");
            check(svc.CanBuild(plainPath, planOkPath, invArrPath).Error?.Code == "NF-CAN-001", "g04.order CanBuild non-object inventory");
            CoreTestSupport.WriteText(System.IO.Path.Combine(home, "inventory.json"), "{bad");
            check(svc.CanBuild(plainPath, planOkPath).Error?.Code == "NF-CAN-001", "g04.order CanBuild default data-root inventory corrupt");
            CoreTestSupport.WriteText(System.IO.Path.Combine(home, "inventory.json"), "[]");
            check(svc.CanBuild(plainPath, planOkPath).Error?.Code == "NF-CAN-001", "g04.order CanBuild default data-root inventory non-object");

            // GoalProposal 输入边界
            var samplePath = System.IO.Path.Combine(home, "sample.md");
            CoreTestSupport.WriteText(samplePath, "# t");
            var specBadPath = System.IO.Path.Combine(home, "spec-bad.json");
            CoreTestSupport.WriteText(specBadPath, "{bad");
            var candBadPath = System.IO.Path.Combine(home, "cand-bad.json");
            CoreTestSupport.WriteText(candBadPath, "{bad");
            check(svc.GoalProposal(System.IO.Path.Combine(home, "no-sample.md"), "").Error?.Code == "NF-E-004", "g04.order GoalProposal missing sample");
            check(svc.GoalProposal("", System.IO.Path.Combine(home, "no-spec.json")).Error?.Code == "NF-E-004", "g04.order GoalProposal missing spec");
            check(svc.GoalProposal("", "", System.IO.Path.Combine(home, "no-cand.json")).Error?.Code == "NF-E-004", "g04.order GoalProposal missing candidates");
            check(svc.GoalProposal(samplePath, specBadPath).Error?.Code == "NF-GOAL-001", "g04.order GoalProposal corrupt spec");
            check(svc.GoalProposal("", "", candBadPath).Error?.Code == "NF-GOAL-001", "g04.order GoalProposal corrupt candidates");

            // SetParams 输入边界（不需要核心）
            foreach (var badId in new[] { "", "   ", "abc", "po_a.b", "po_a/b", "po_a\\b" })
            {
                var r = svc.SetParams(badId, new JsonObject());
                check(!r.Ok && r.Error?.Code == "NF-E-003" && r.Exit == 2, "g04.order SetParams invalid id rejected [" + badId + "]");
            }
            check(svc.SetParams("po_missing", new JsonObject()).Error?.Code == "NF-ORD-006", "g04.order SetParams missing order");
            var badfilePath = System.IO.Path.Combine(ordersDir, "po_badfile.json");
            CoreTestSupport.WriteText(badfilePath, "{bad");
            check(svc.SetParams("po_badfile", new JsonObject()).Error?.Code == "NF-ORD-007", "g04.order SetParams corrupt order");
            var arrfilePath = System.IO.Path.Combine(ordersDir, "po_arrfile.json");
            CoreTestSupport.WriteText(arrfilePath, "[]");
            var setArr = svc.SetParams("po_arrfile", new JsonObject());
            check(setArr.Error?.Code == "NF-ORD-007" && (setArr.Error?.Message.Contains("顶层不是对象") ?? false), "g04.order SetParams non-object order");
            var releasedPath = System.IO.Path.Combine(ordersDir, "po_released.json");
            CoreTestSupport.WriteText(releasedPath, """{"id":"po_released","state":"released"}""");
            var setRel = svc.SetParams("po_released", new JsonObject());
            check(!setRel.Ok && setRel.Error?.Code == "NF-ORD-002" && setRel.Exit == 3, "g04.order SetParams rejects released order");

            // Repro 空参数边界
            check(svc.VerifyReproBundle("").Error?.Code == "NF-E-003", "g04.order VerifyReproBundle empty");
            check(svc.VerifyReproBundle("   ").Error?.Code == "NF-E-003", "g04.order VerifyReproBundle whitespace");
            check(svc.ExportReproBundle("", "out").Error?.Code == "NF-E-003", "g04.order ExportReproBundle empty id");
            check(svc.ExportReproBundle("po_x", "").Error?.Code == "NF-E-003", "g04.order ExportReproBundle empty dir");
            check(svc.ExportReproBundle("   ", "out").Error?.Code == "NF-E-003", "g04.order ExportReproBundle whitespace id");
            check(svc.RebuildReproBundle("", "out", true).Error?.Code == "NF-E-003", "g04.order RebuildReproBundle empty bundle");
            check(svc.RebuildReproBundle("bundle", "", false).Error?.Code == "NF-E-003", "g04.order RebuildReproBundle empty out");
            check(svc.RebuildReproBundle("   ", "out", false).Error?.Code == "NF-E-003", "g04.order RebuildReproBundle whitespace bundle");

            // 锁的显式确认/原因/目标文件边界
            check(svc.LockChangeLatest("po_x", "r", "ui", false).Error?.Code == "NF-LOCK-020", "g04.order LockChangeLatest requires confirm");
            check(svc.LockChangeLatest("po_x", "", "ui", true).Error?.Code == "NF-LOCK-021", "g04.order LockChangeLatest requires reason");
            check(svc.LockChangeLatest("po_x", "   ", "ui", true).Error?.Code == "NF-LOCK-021", "g04.order LockChangeLatest whitespace reason");
            check(svc.LockChangeLatest("bad", "r", "ui", true).Error?.Code == "NF-E-003", "g04.order LockChangeLatest invalid id");
            check(svc.LockChangeLatest("po_missing", "r", "ui", true).Error?.Code == "NF-ORD-006", "g04.order LockChangeLatest missing order");
            check(svc.LockChangeLatest("po_badfile", "r", "ui", true).Error?.Code == "NF-ORD-007", "g04.order LockChangeLatest corrupt order");
            check(svc.LockChangeLatest("po_arrfile", "r", "ui", true).Error?.Code == "NF-ORD-007", "g04.order LockChangeLatest non-object order");

            check(svc.LockChangeToLock("po_x", "p", "r", "ui", false).Error?.Code == "NF-LOCK-020", "g04.order LockChangeToLock requires confirm");
            check(svc.LockChangeToLock("po_x", "p", "", "ui", true).Error?.Code == "NF-LOCK-021", "g04.order LockChangeToLock requires reason");
            check(svc.LockChangeToLock("po_x", "", "r", "ui", true).Error?.Code == "NF-LOCK-022", "g04.order LockChangeToLock empty lock path");
            check(svc.LockChangeToLock("po_x", System.IO.Path.Combine(home, "no-lock.json"), "r", "ui", true).Error?.Code == "NF-LOCK-022", "g04.order LockChangeToLock missing lock file");
            var lockBadPath = System.IO.Path.Combine(home, "lock-bad.json");
            var lockArrPath = System.IO.Path.Combine(home, "lock-arr.json");
            CoreTestSupport.WriteText(lockBadPath, "{bad");
            CoreTestSupport.WriteText(lockArrPath, "[]");
            var toBadLock = svc.LockChangeToLock("po_x", lockBadPath, "r", "ui", true);
            check(toBadLock.Error?.Code == "NF-LOCK-022" && (toBadLock.Error?.Message.Contains("损坏") ?? false), "g04.order LockChangeToLock corrupt target");
            var toArrLock = svc.LockChangeToLock("po_x", lockArrPath, "r", "ui", true);
            check(toArrLock.Error?.Code == "NF-LOCK-022" && (toArrLock.Error?.Message.Contains("object") ?? false), "g04.order LockChangeToLock non-object target");

            check(svc.LockShow("").Error?.Code == "NF-E-003", "g04.order LockShow empty id");
            check(svc.LockShow("bad").Error?.Code == "NF-E-003", "g04.order LockShow invalid id");
            check(svc.LockShow("po_missing").Error?.Code == "NF-ORD-006", "g04.order LockShow missing order");
            check(svc.LockShow("po_badfile").Error?.Code == "NF-ORD-007", "g04.order LockShow corrupt order");
            check(svc.LockShow("po_arrfile").Error?.Code == "NF-ORD-007", "g04.order LockShow non-object order");
            check(svc.LockVerify("bad").Error?.Code == "NF-E-003", "g04.order LockVerify invalid id");
            check(svc.LockUpgrades("bad").Error?.Code == "NF-E-003", "g04.order LockUpgrades invalid id");

            // CreateDraft 在 orders 是文件时目录创建失败
            var failHome = CoreTestSupport.NewHome("order-dirfail");
            try
            {
                CoreTestSupport.WriteText(System.IO.Path.Combine(failHome, "orders"), "not a directory");
                var failSvc = new ProductionOrderService(null!, failHome);
                var failCreate = failSvc.CreateDraft("t", "longform");
                check(!failCreate.Ok && failCreate.Error?.Code == "NF-E-004" && failCreate.Exit == 2, "g04.order CreateDraft reports orders directory failure");
            }
            finally { CoreTestSupport.TryDelete(failHome); }
        }
        finally { CoreTestSupport.TryDelete(home); }
    }

    // ------------------------------------------------------------------ 真实核心行为
    private static void RunWithCore(Action<bool, string> check, CoreNative client)
    {
        var home = CoreTestSupport.NewHome("order");
        try
        {
            var svc = new ProductionOrderService(client, home);
            var ordersDir = System.IO.Path.Combine(home, "orders");

            // CreateDraft 校验 + 真实落盘
            var emptyTitle = svc.CreateDraft("");
            check(!emptyTitle.Ok && emptyTitle.Error?.Code == "NF-E-003" && emptyTitle.Exit == 2, "g04.order CreateDraft empty title");
            var blankTitle = svc.CreateDraft("   ", "longform");
            check(!blankTitle.Ok && blankTitle.Error?.Code == "NF-E-003", "g04.order CreateDraft whitespace title");
            var noForm = svc.CreateDraft("no form");
            check(!noForm.Ok && noForm.Error?.Code == "NF-DF-007" && noForm.Exit == 3, "g04.order CreateDraft requires delivery form");
            var blankForm = svc.CreateDraft("no form", "  ");
            check(!blankForm.Ok && blankForm.Error?.Code == "NF-DF-007", "g04.order CreateDraft whitespace delivery form");
            var badForm = svc.CreateDraft("bad form", "no-such-form-xyz");
            check(!badForm.Ok && badForm.Error is not null, "g04.order CreateDraft unknown form rejected [" + badForm.Error?.Code + "]");

            var made = svc.CreateDraft("测试订单", "longform");
            var madePath = made.Result?["path"]?.GetValue<string>() ?? "";
            check(made.Ok && madePath.Length > 0 && File.Exists(madePath), "g04.order CreateDraft writes canonical draft [" + made.Error?.Code + " " + made.Error?.Message + "]");
            var madeId = "";
            if (madePath.Length > 0 && File.Exists(madePath))
            {
                var doc = CoreTestSupport.ReadObject(madePath);
                madeId = doc["id"]?.GetValue<string>() ?? "";
                check(doc["schema"]?.GetValue<string>() == "nf-production-order/1" && doc["title"]?.GetValue<string>() == "测试订单", "g04.order draft schema/title");
                check(doc["state"]?.GetValue<string>() == "draft", "g04.order draft state");
                check(doc["delivery_form"]?["id"]?.GetValue<string>() == "longform", "g04.order draft delivery_form snapshot");
                check(madePath == System.IO.Path.Combine(ordersDir, madeId + ".json"), "g04.order draft path = orders/<id>.json");
                check((made.Result?["canonical_digest"]?.GetValue<string>()?.Length ?? 0) == 64, "g04.order CreateDraft result digest");
                check(Directory.GetFiles(ordersDir, ".nf-order-*.tmp").Length == 0, "g04.order CreateDraft leaves no temp files");
            }
            var trimmed = svc.CreateDraft("trim form", " longform ");
            check(trimmed.Ok && File.Exists(trimmed.Result?["path"]?.GetValue<string>() ?? ""), "g04.order CreateDraft trims delivery form [" + trimmed.Error?.Code + " " + trimmed.Error?.Message + "]");

            // CreateOrderDraft typed 入口
            var typedBad = svc.CreateOrderDraft("", null);
            check(!typedBad.Ok && typedBad.Path == "" && typedBad.Error?.Code == "NF-E-003", "g04.order CreateOrderDraft maps failure");
            var typedNoForm = svc.CreateOrderDraft("typed no form", null);
            check(!typedNoForm.Ok && typedNoForm.Path == "" && typedNoForm.Error?.Code == "NF-DF-007", "g04.order CreateOrderDraft null form rejected");
            var typed = svc.CreateOrderDraft("typed order", "longform");
            check(typed.Ok && typed.Error is null && typed.Path.Length > 0 && File.Exists(typed.Path), "g04.order CreateOrderDraft success");

            // List / ListOrders
            CoreTestSupport.WriteText(System.IO.Path.Combine(ordersDir, "zz-bad.json"), "{bad");
            CoreTestSupport.WriteText(System.IO.Path.Combine(ordersDir, "zz-array.json"), "[]");
            CoreTestSupport.WriteJson(System.IO.Path.Combine(ordersDir, "zz-invalid.json"), Obj("""{"schema":"nf-production-order/1"}"""));
            CoreTestSupport.WriteText(System.IO.Path.Combine(ordersDir, "zz-note.txt"), "ignored");
            var list = svc.List();
            check(list.Items.Count == 3 && list.Invalid.Count == 3, "g04.order List valid/invalid partition");
            var item = list.Items.FirstOrDefault(i => i.Title == "测试订单");
            check(item is not null && item!.Id == madeId && item.State == "draft" && item.Revision >= 1
                && item.NextAction == "bind_inputs" && item.UpdatedAt.Length > 0 && item.LatestRun == "" && item.Path == madePath,
                "g04.order List summary maps core order-check fields");
            check(new[] { "zz-bad.json", "zz-array.json", "zz-invalid.json" }.All(f => list.Invalid.Any(i => i.File == f && i.Message.Length > 0)),
                "g04.order List reports every invalid file with name+message");
            check(list.Invalid.Any(i => i.File == "zz-array.json" && i.Message.Contains("顶层不是")), "g04.order List reports non-object JSON");
            var mixed = System.IO.Path.Combine(ordersDir, "mixed.JSON");
            CoreTestSupport.WriteText(mixed, "[]");
            var fallback = svc.List();
            check(fallback.Invalid.Count == 4 && fallback.Items.SequenceEqual(list.Items), "order-list compatibility fallback preserves valid rows and mixed-case extensions");
            var typedList = svc.ListOrders();
            check(typedList.Orders.Count == list.Items.Count && typedList.Invalid.Count == fallback.Invalid.Count, "g04.order ListOrders keeps counts");
            var row = typedList.Orders.FirstOrDefault(r => r.Title == "测试订单");
            check(row is not null && row!.Id.Value == madeId && row.State == OrderState.Draft && row.Revision >= 1 && row.Path == madePath,
                "g04.order ListOrders maps typed row");
            check(typedList.Invalid.Any(i => i.File == "zz-invalid.json" && i.Message.Length > 0), "g04.order ListOrders maps typed invalid");

            // Read / ReadOrderDetail
            var read = svc.Read(madePath);
            check(read.Ok && read.Result?["order"] is JsonObject && read.Result?["summary"]?["id"]?.GetValue<string>() == madeId, "g04.order Read valid returns checked order+summary");
            check(read.Ok && (read.Result?["canonical_digest"]?.GetValue<string>()?.Length ?? 0) == 64, "g04.order Read valid carries canonical_digest");
            var invalidPath = System.IO.Path.Combine(ordersDir, "zz-invalid.json");
            var readInvalid = svc.Read(invalidPath);
            check(!readInvalid.Ok && readInvalid.Error?.Code == "NF-ORD-007" && readInvalid.Error?.Exit == 1
                && (readInvalid.Error?.Message.Contains("不变量不合法") ?? false), "g04.order Read invalid invariants rejected");
            var detail = svc.ReadOrderDetail(madePath);
            check(detail.Ok && detail.View is not null && detail.Error is null, "g04.order ReadOrderDetail success");
            if (detail.View is { } dv)
            {
                check(dv.Title == "测试订单" && dv.Id.Value == madeId && dv.State == OrderState.Draft && dv.Path == madePath, "g04.order ReadOrderDetail typed fields");
                check(dv.CanonicalDigest.Length == 64 && dv.NextAction == "bind_inputs", "g04.order ReadOrderDetail digest+next_action");
            }
            var detailInvalid = svc.ReadOrderDetail(invalidPath);
            check(!detailInvalid.Ok && detailInvalid.View is null && detailInvalid.Error?.Code == "NF-ORD-007", "g04.order ReadOrderDetail invalid typed failure");

            // DryRun / CanBuild：真实 plan + 订单
            var plan = BuildPlan(client);
            var planPath = System.IO.Path.Combine(home, "plan.json");
            CoreTestSupport.WriteJson(planPath, plan);
            var dry = svc.DryRun(madePath, planPath);
            check(dry.Ok && dry.Result?["schema"]?.GetValue<string>() == "nf-dry-run/1", "g04.order DryRun real core result [" + dry.Error?.Code + " " + dry.Error?.Message + "]");
            check(dry.Ok && (dry.Result?["dry_run_digest"]?.GetValue<string>()?.Length ?? 0) == 64, "g04.order DryRun returns digest");
            var cb = svc.CanBuild(madePath, planPath);
            check(cb.Ok && cb.Result?["schema"]?.GetValue<string>() == "nf-can-build/1", "g04.order CanBuild real core result [" + cb.Error?.Code + " " + cb.Error?.Message + "]");
            check(cb.Result?["verdict"]?.GetValue<string>() is "can_build" or "cannot_build" or "unknown", "g04.order CanBuild returns a verdict");
            var invPath = System.IO.Path.Combine(home, "inv-explicit.json");
            CoreTestSupport.WriteJson(invPath, MinimalInventory());
            var cbExplicit = svc.CanBuild(madePath, planPath, invPath);
            check(cbExplicit.Ok && cbExplicit.Result?["verdict"] is not null, "g04.order CanBuild explicit inventory accepted");
            CoreTestSupport.WriteJson(System.IO.Path.Combine(home, "inventory.json"), MinimalInventory());
            var cbDefault = svc.CanBuild(madePath, planPath);
            check(cbDefault.Ok && cbDefault.Result?["verdict"] is not null, "g04.order CanBuild reads default inventory.json");

            // Explain：把真实 run 文件摆好（provenance/run/plan/artifact）后路由到 core assemble-explain
            var exOrder = new JsonObject
            {
                ["schema"] = "nf-production-order/1", ["id"] = "po_explain", ["title"] = "explain", ["state"] = "released", ["revision"] = 1,
                ["runs"] = new JsonArray(new JsonObject { ["run_id"] = "abc123", ["revision"] = 1, ["run_dir"] = "runs/po_explain/r1" }),
            };
            var exOrderPath = System.IO.Path.Combine(ordersDir, "po_explain.json");
            CoreTestSupport.WriteJson(exOrderPath, exOrder);
            var exRunDir = System.IO.Path.Combine(home, "runs", "po_explain", "r1");
            CoreTestSupport.WriteJson(System.IO.Path.Combine(exRunDir, "provenance.json"), Obj("""{"schema":"nf-provenance/1","artifact":"result.md"}"""));
            CoreTestSupport.WriteJson(System.IO.Path.Combine(exRunDir, "run.json"), Obj("""{"schema":"nf-run/1","run_id":"abc123","status":"completed"}"""));
            CoreTestSupport.WriteText(System.IO.Path.Combine(exRunDir, "result.md"), "# result");
            var exPlanNo = svc.Explain(exOrderPath);
            check(!exPlanNo.Ok && (exPlanNo.Error?.Code ?? "").StartsWith("NF-EXPL", StringComparison.Ordinal), "g04.order Explain without plan routes to core [" + exPlanNo.Error?.Code + "]");
            CoreTestSupport.WriteJson(System.IO.Path.Combine(exRunDir, "plan.json"), plan);
            var ex = svc.Explain(exOrderPath, "SLT-01");
            check(!ex.Ok && (ex.Error?.Code ?? "").StartsWith("NF-EXPL", StringComparison.Ordinal), "g04.order Explain with plan+artifact routes to core [" + ex.Error?.Code + "]");
            // artifact 缺失/为 null 分支
            CoreTestSupport.WriteJson(System.IO.Path.Combine(exRunDir, "provenance.json"), Obj("""{"schema":"nf-provenance/1","artifact":"missing.md"}"""));
            var exMissingArt = svc.Explain(exOrderPath);
            check(!exMissingArt.Ok && (exMissingArt.Error?.Code ?? "").StartsWith("NF-EXPL", StringComparison.Ordinal), "g04.order Explain missing artifact still routes to core");
            File.Delete(System.IO.Path.Combine(exRunDir, "plan.json"));
            CoreTestSupport.WriteJson(System.IO.Path.Combine(exRunDir, "provenance.json"), Obj("""{"schema":"nf-provenance/1"}"""));
            var exNoArt = svc.Explain(exOrderPath);
            check(!exNoArt.Ok && (exNoArt.Error?.Code ?? "").StartsWith("NF-EXPL", StringComparison.Ordinal), "g04.order Explain without artifact routes to core");

            // GoalProposal → GoalProposalEdit → GoalProposalCreate 真实建 draft
            var goalHome = CoreTestSupport.NewHome("order-goal");
            try
            {
                var goalSvc = new ProductionOrderService(client, goalHome);
                var goalSpecPath = System.IO.Path.Combine(goalHome, "goal-spec.json");
                CoreTestSupport.WriteJson(goalSpecPath, GoalSpec());
                var samplePath = System.IO.Path.Combine(goalHome, "sample.md");
                CoreTestSupport.WriteText(samplePath, string.Join("\n", new[] { "# 产品概览", "", "X 产品是一款……", "", "# 功能清单", "", "- 功能 A", "- 功能 B", "" }));
                var gp = goalSvc.GoalProposal(samplePath, goalSpecPath);
                check(gp.Ok && gp.Result?["schema"]?.GetValue<string>() == "nf-order-proposal/1", "g04.order GoalProposal from sample+spec [" + gp.Error?.Code + " " + gp.Error?.Message + "]");
                check((gp.Result?["proposal_digest"]?.GetValue<string>()?.Length ?? 0) == 64, "g04.order GoalProposal returns proposal_digest");

                var candPath = System.IO.Path.Combine(goalHome, "candidates.json");
                CoreTestSupport.WriteJson(candPath, JsonNode.Parse("""[{"kind":"recipe","id":"rcp-long","version":"1.2.0","digest":"cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc","form":"longform","format":"md"}]""")!);
                var gpCand = goalSvc.GoalProposal(samplePath, goalSpecPath, candPath);
                check(gpCand.Ok && (gpCand.Result?["candidate_paths"] as JsonArray)?.Count == 1, "g04.order GoalProposal passes candidates");
                var gpEmpty = goalSvc.GoalProposal("", "", "");
                check(gpEmpty.Ok ? gpEmpty.Result is JsonObject : gpEmpty.Error is not null, "g04.order GoalProposal empty inputs returns structured response");

                if (gp.Ok && gp.Result is JsonObject proposal)
                {
                    var unconfirmed = goalSvc.GoalProposalCreate(proposal, "未确认");
                    check(!unconfirmed.Ok && unconfirmed.Error?.Code == "NF-GOAL-005", "g04.order GoalProposalCreate unconfirmed rejected [" + unconfirmed.Error?.Code + "]");
                    var edited = goalSvc.GoalProposalEdit(proposal, new JsonArray(new JsonObject { ["op"] = "confirm_all" }));
                    check(edited.Ok && (edited.Result?["proposal_digest"]?.GetValue<string>()?.Length ?? 0) == 64, "g04.order GoalProposalEdit confirm_all [" + edited.Error?.Code + " " + edited.Error?.Message + "]");
                    if (edited.Ok && edited.Result is JsonObject confirmed)
                    {
                        var created = goalSvc.GoalProposalCreate(confirmed, "目标建单");
                        var createdPath = created.Result?["path"]?.GetValue<string>() ?? "";
                        check(created.Ok && createdPath.Length > 0 && File.Exists(createdPath), "g04.order GoalProposalCreate writes draft [" + created.Error?.Code + " " + created.Error?.Message + "]");
                        if (createdPath.Length > 0 && File.Exists(createdPath))
                        {
                            var gd = CoreTestSupport.ReadObject(createdPath);
                            check(gd["state"]?.GetValue<string>() == "draft" && gd["title"]?.GetValue<string>() == "目标建单", "g04.order GoalProposalCreate draft title/state");
                            check((gd["inputs"] as JsonArray)?.Count == 2, "g04.order GoalProposalCreate carries proposal inputs");
                        }
                        var created2 = goalSvc.GoalProposalCreate(confirmed, null, "2026-12-16T15:00:00+08:00");
                        var created2Path = created2.Result?["path"]?.GetValue<string>() ?? "";
                        check(created2.Ok && created2Path.Length > 0 && created2Path != createdPath && File.Exists(created2Path), "g04.order GoalProposalCreate explicit at + default title");
                        if (created2Path.Length > 0 && File.Exists(created2Path))
                            check(CoreTestSupport.ReadObject(created2Path)["created_at"]?.GetValue<string>() == "2026-12-16T15:00:00+08:00", "g04.order GoalProposalCreate honors explicit at");
                    }
                }
            }
            finally { CoreTestSupport.TryDelete(goalHome); }

            // AddressResolve：真实 store 构造 + load_errors 透传
            var addrHome = CoreTestSupport.NewHome("order-address");
            try
            {
                var addrSvc = new ProductionOrderService(client, addrHome);
                var addrMade = addrSvc.CreateDraft("addr demo", "longform");
                var addrPath = addrMade.Result?["path"]?.GetValue<string>() ?? "";
                check(addrMade.Ok && addrPath.Length > 0, "g04.order address fixture draft created");
                if (addrPath.Length > 0)
                {
                    var addrId = CoreTestSupport.ReadObject(addrPath)["id"]!.GetValue<string>();
                    var ar = addrSvc.AddressResolve("nf://order/" + addrId + "@1");
                    check(ar.Ok && ar.Result?["state"]?.GetValue<string>() == "resolved", "g04.order AddressResolve resolves real order [" + ar.Error?.Code + " " + ar.Error?.Message + "]");
                    check(ar.Result?["load_errors"] is null, "g04.order AddressResolve clean store has no load_errors");

                    var addrOrders = System.IO.Path.Combine(addrHome, "orders");
                    CoreTestSupport.WriteText(System.IO.Path.Combine(addrOrders, "zz-bad.json"), "{bad");
                    var revGoodDir = System.IO.Path.Combine(addrOrders, "revisions", "rev1");
                    CoreTestSupport.WriteJson(System.IO.Path.Combine(revGoodDir, "r1.json"), CoreTestSupport.ReadObject(addrPath));
                    CoreTestSupport.WriteText(System.IO.Path.Combine(revGoodDir, "r2.json"), "{bad");
                    var goodRunDir = System.IO.Path.Combine(addrHome, "runs", "r1");
                    CoreTestSupport.WriteJson(System.IO.Path.Combine(goodRunDir, "run.json"), Obj("""{"schema":"nf-run/1","run_id":"abc123","plan_digest":"ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff","order_ref":{"order_id":"po_x","revision":1}}"""));
                    CoreTestSupport.WriteText(System.IO.Path.Combine(addrHome, "runs", "r2", "run.json"), "{bad");
                    CoreTestSupport.WriteJson(System.IO.Path.Combine(addrHome, "runs", "r3", "run.json"), Obj("""{"schema":"nf-other/1"}"""));
                    CoreTestSupport.WriteJson(System.IO.Path.Combine(addrHome, "runs", "r4", "run.json"), Obj("""{"schema":"nf-run/1","run_id":"r4"}"""));
                    CoreTestSupport.WriteJson(System.IO.Path.Combine(addrHome, "runs", "r5", "run.json"), Obj("""{"schema":"nf-run/1","run_id":"r5","order_ref":{"order_id":""}}"""));
                    CoreTestSupport.WriteJson(System.IO.Path.Combine(addrHome, "address-store.json"),
                        Obj("""{"documents":[{"id":"d1"}],"modules":[{"id":"m1"}],"assets":[{"id":"a1"}],"forbidden":["nf://order/po_secret"],"ignored":"x"}"""));
                    var ar2 = addrSvc.AddressResolve("nf://order/" + addrId + "@1");
                    check(ar2.Ok && ar2.Result?["state"]?.GetValue<string>() == "resolved" && ar2.Result?["load_errors"] is JsonArray { Count: > 0 },
                        "g04.order AddressResolve attaches load_errors for corrupt order/revision/run");
                    var loads = ar2.Result?["load_errors"] as JsonArray;
                    check(loads is not null && loads.Any(e => (e?.GetValue<string>() ?? "").StartsWith("order ", StringComparison.Ordinal)), "g04.order AddressResolve load_errors mentions order file");
                    check(loads is not null && loads.Any(e => (e?.GetValue<string>() ?? "").StartsWith("revision ", StringComparison.Ordinal)), "g04.order AddressResolve load_errors mentions revision file");
                    check(loads is not null && loads.Any(e => (e?.GetValue<string>() ?? "").StartsWith("run ", StringComparison.Ordinal)), "g04.order AddressResolve load_errors mentions run file");

                    CoreTestSupport.WriteJson(System.IO.Path.Combine(addrHome, "address-aliases.json"), JsonNode.Parse("""[{"alias":"a","uri":"nf://order/po_alpha"}]""")!);
                    var ar3 = addrSvc.AddressResolve("nf://order/" + addrId + "@1");
                    check(ar3.Ok && ar3.Result?["state"]?.GetValue<string>() == "resolved", "g04.order AddressResolve array aliases loaded");
                    CoreTestSupport.WriteJson(System.IO.Path.Combine(addrHome, "address-aliases.json"), Obj("""{"aliases":[{"alias":"b","uri":"nf://order/po_alpha"}]}"""));
                    var ar4 = addrSvc.AddressResolve("nf://order/" + addrId + "@1");
                    check(ar4.Ok && ar4.Result?["state"]?.GetValue<string>() == "resolved", "g04.order AddressResolve object aliases loaded");
                    CoreTestSupport.WriteText(System.IO.Path.Combine(addrHome, "address-aliases.json"), "{bad");
                    var ar5 = addrSvc.AddressResolve("nf://order/" + addrId + "@1");
                    check(ar5.Ok && ar5.Result?["state"]?.GetValue<string>() == "resolved" && ar5.Result?["load_errors"] is JsonArray { Count: > 0 },
                        "g04.order AddressResolve corrupt aliases stays visible");
                    CoreTestSupport.WriteJson(System.IO.Path.Combine(addrHome, "address-store.json"), Obj("""{"documents":"not-an-array","modules":[],"assets":[],"forbidden":[]}"""));
                    var ar6 = addrSvc.AddressResolve("nf://order/" + addrId + "@1");
                    check(ar6.Ok && ar6.Result?["state"]?.GetValue<string>() == "resolved", "g04.order AddressResolve non-array extra ignored");
                    CoreTestSupport.WriteText(System.IO.Path.Combine(addrHome, "address-store.json"), "[]");
                    var ar7 = addrSvc.AddressResolve("nf://order/" + addrId + "@1");
                    check(ar7.Ok && ar7.Result?["state"]?.GetValue<string>() == "resolved", "g04.order AddressResolve non-object extra ignored");
                    CoreTestSupport.WriteText(System.IO.Path.Combine(addrHome, "address-store.json"), "{bad");
                    var ar8 = addrSvc.AddressResolve("nf://order/" + addrId + "@1");
                    check(ar8.Ok && ar8.Result?["state"]?.GetValue<string>() == "resolved" && ar8.Result?["load_errors"] is JsonArray { Count: > 0 },
                        "g04.order AddressResolve corrupt address-store stays visible");

                    var arBad = addrSvc.AddressResolve("not-an-address");
                    check(arBad.Ok && arBad.Result?["state"]?.GetValue<string>() == "invalid", "g04.order AddressResolve invalid address returns structured invalid");
                }
            }
            finally { CoreTestSupport.TryDelete(addrHome); }

            // ParamsView / SetParams：真实 recipe(parameter_schema) + order-edit/canonical/param-validate/param-table
            var pHome = CoreTestSupport.NewHome("order-params");
            try
            {
                var pSvc = new ProductionOrderService(client, pHome);
                CoreTestSupport.WriteJson(System.IO.Path.Combine(pHome, "recipes", "rcp-params.json"),
                    new JsonObject { ["id"] = "rcp-params", ["version"] = "1.0.0", ["parameter_schema"] = ParamsSchema() });
                CoreTestSupport.WriteJson(System.IO.Path.Combine(pHome, "recipes", "rcp-noschema.json"),
                    new JsonObject { ["id"] = "rcp-noschema", ["version"] = "1.0.0" });
                CoreTestSupport.WriteJson(System.IO.Path.Combine(pHome, "recipes", "rcp-badschema.json"),
                    new JsonObject { ["id"] = "rcp-badschema", ["version"] = "1.0.0", ["parameter_schema"] = "nope" });
                CoreTestSupport.WriteText(System.IO.Path.Combine(pHome, "recipes", "zz-bad.json"), "{bad");

                string DraftWithRecipe(string title, string? recipeId)
                {
                    var m = pSvc.CreateDraft(title, "longform");
                    var p = m.Result?["path"]?.GetValue<string>() ?? "";
                    var d = CoreTestSupport.ReadObject(p);
                    d["recipe"] = recipeId is null ? null : new JsonObject { ["id"] = recipeId, ["version"] = "1.0.0", ["digest"] = CoreTestSupport.Hex('d') };
                    CoreTestSupport.WriteJson(p, d);
                    return p;
                }

                var pValid = DraftWithRecipe("参数单", "rcp-params");
                var validCheck = pSvc.Read(pValid);
                check(validCheck.Ok, "g04.order params order with recipe passes order-check [" + validCheck.Error?.Code + " " + validCheck.Error?.Message + "]");
                var pv = pSvc.ParamsViewAt(pValid);
                check(pv.Ok && pv.Result?["has_schema"]?.GetValue<bool>() == true, "g04.order ParamsViewAt has_schema true [" + pv.Error?.Code + " " + pv.Error?.Message + "]");
                check(pv.Result?["check"] is JsonObject && pv.Result?["table"]?["rows"] is JsonArray { Count: 2 }, "g04.order ParamsViewAt embeds param-validate + param-table");
                check((pv.Result?["schema_digest"]?.GetValue<string>()?.Length ?? 0) == 64 && pv.Result?["state"]?.GetValue<string>() == "draft", "g04.order ParamsViewAt schema_digest + state");

                var pNoRecipe = DraftWithRecipe("无配方", null);
                var pvNo = pSvc.ParamsViewAt(pNoRecipe);
                check(pvNo.Ok && pvNo.Result?["has_schema"]?.GetValue<bool>() == false, "g04.order ParamsView no recipe has_schema false");
                var pNoSchema = DraftWithRecipe("无 schema", "rcp-noschema");
                var pvNoSchema = pSvc.ParamsViewAt(pNoSchema);
                check(pvNoSchema.Ok && pvNoSchema.Result?["has_schema"]?.GetValue<bool>() == false, "g04.order ParamsView recipe without schema has_schema false");
                var pBadSchema = DraftWithRecipe("坏 schema", "rcp-badschema");
                var pvBadSchema = pSvc.ParamsViewAt(pBadSchema);
                check(pvBadSchema.Ok && pvBadSchema.Result?["has_schema"]?.GetValue<bool>() == false, "g04.order ParamsView non-object schema has_schema false");
                var pBroken = DraftWithRecipe("坏配方文件", "rcp-broken");
                var pvBroken = pSvc.ParamsViewAt(pBroken);
                check(!pvBroken.Ok && pvBroken.Error?.Code == "NF-ORD-009" && pvBroken.Exit == 2, "g04.order ParamsView corrupt recipe fail-closed");

                var spInvalid = pSvc.SetParams(IdOf(pValid), new JsonObject { ["tone"] = "angry" });
                check(!spInvalid.Ok && spInvalid.Error?.Code == "NF-PARAM-003" && spInvalid.Exit == 1, "g04.order SetParams validation failure [" + spInvalid.Error?.Code + " " + spInvalid.Error?.Message + "]");
                check(spInvalid.Result?["issues"] is JsonArray, "g04.order SetParams validation returns core issues");
                var spOk = pSvc.SetParams(IdOf(pValid), new JsonObject { ["tone"] = "formal", ["max_words"] = 2000 });
                check(spOk.Ok, "g04.order SetParams valid values persisted [" + spOk.Error?.Code + " " + spOk.Error?.Message + "]");
                var after = CoreTestSupport.ReadObject(pValid);
                check(after["parameters"]?["tone"]?.GetValue<string>() == "formal" && after["parameters"]?["max_words"]?.GetValue<int>() == 2000,
                    "g04.order SetParams writes order.parameters");
                check((after["parameter_schema_digest"]?.GetValue<string>()?.Length ?? 0) == 64, "g04.order SetParams writes parameter_schema_digest");
                var afterRead = pSvc.Read(pValid);
                check(afterRead.Ok, "g04.order SetParams output still passes order-check [" + afterRead.Error?.Code + " " + afterRead.Error?.Message + "]");

                var spNoSchema = pSvc.SetParams(IdOf(pNoSchema), new JsonObject { ["x"] = 1 });
                check(spNoSchema.Ok, "g04.order SetParams without recipe schema succeeds [" + spNoSchema.Error?.Code + " " + spNoSchema.Error?.Message + "]");
                var afterNo = CoreTestSupport.ReadObject(pNoSchema);
                check(afterNo["parameters"]?["x"]?.GetValue<int>() == 1 && afterNo["parameter_schema_digest"] is null, "g04.order SetParams without schema persists raw values");
                var spNoRecipe = pSvc.SetParams(IdOf(pNoRecipe), new JsonObject { ["y"] = 2 });
                check(spNoRecipe.Ok && CoreTestSupport.ReadObject(pNoRecipe)["parameters"]?["y"]?.GetValue<int>() == 2, "g04.order SetParams without recipe persists values");

                var pReleased = DraftWithRecipe("released", "rcp-params");
                var relDoc = CoreTestSupport.ReadObject(pReleased);
                relDoc["state"] = "released";
                CoreTestSupport.WriteJson(pReleased, relDoc);
                var spRel = pSvc.SetParams(IdOf(pReleased), new JsonObject { ["tone"] = "formal" });
                check(!spRel.Ok && spRel.Error?.Code == "NF-ORD-002" && spRel.Exit == 3, "g04.order SetParams rejects non-draft state");
                var spBroken = pSvc.SetParams(IdOf(pBroken), new JsonObject { ["tone"] = "formal" });
                check(!spBroken.Ok && spBroken.Error?.Code == "NF-ORD-009", "g04.order SetParams corrupt recipe fail-closed");
            }
            finally { CoreTestSupport.TryDelete(pHome); }

            // Repro 非空参数路由到真实 core（拒绝非 bundle/无 run，不伪造结果）
            var reproOut = System.IO.Path.Combine(home, "repro-out");
            var rv = svc.VerifyReproBundle(System.IO.Path.Combine(home, "not-a-bundle"));
            check(!rv.Ok && rv.Error is not null && rv.Error.Code.StartsWith("NF-", StringComparison.Ordinal), "g04.order VerifyReproBundle non-bundle rejected by core [" + rv.Error?.Code + "]");
            var re = svc.ExportReproBundle("po_missing_run", reproOut);
            check(!re.Ok && re.Error is not null, "g04.order ExportReproBundle without run rejected [" + re.Error?.Code + "]");
            var rr = svc.RebuildReproBundle(System.IO.Path.Combine(home, "not-a-bundle"), System.IO.Path.Combine(home, "rebuild-out"), false);
            check(!rr.Ok && rr.Error is not null, "g04.order RebuildReproBundle non-bundle rejected [" + rr.Error?.Code + "]");
        }
        finally { CoreTestSupport.TryDelete(home); }

        // 运行锁：真实 core 的 run-lock-upgrades / verify / apply-upgrades + 文件状态解析
        var lHome = CoreTestSupport.NewHome("order-lock");
        try
        {
            var lSvc = new ProductionOrderService(client, lHome);
            var lOrders = System.IO.Path.Combine(lHome, "orders");

            // 有 run lock 的订单：最后一条 run_dir 为空 → 继续回退到更早的锁
            var goodDoc = new JsonObject
            {
                ["schema"] = "nf-production-order/1", ["id"] = "po_goodlock", ["title"] = "lock demo", ["state"] = "draft", ["revision"] = 1,
                ["runs"] = new JsonArray(new JsonObject { ["run_dir"] = "runs/po_goodlock/r1" }, new JsonObject { ["run_dir"] = "" }),
            };
            CoreTestSupport.WriteJson(System.IO.Path.Combine(lOrders, "po_goodlock.json"), goodDoc);
            var goodLock = new JsonObject { ["schema"] = "nf-run-lock/1", ["lock_digest"] = "abc", ["packages"] = new JsonArray() };
            CoreTestSupport.WriteJson(System.IO.Path.Combine(lHome, "runs", "po_goodlock", "r1", "lock.json"), goodLock);

            var show = lSvc.LockShow("po_goodlock");
            check(show.Ok && show.Result?["source"]?.GetValue<string>() == "run" && show.Result?["lock_digest"]?.GetValue<string>() == "abc", "g04.order LockShow reads run lock [" + show.Error?.Code + " " + show.Error?.Message + "]");
            check((show.Result?["lock_path"]?.GetValue<string>() ?? "").EndsWith("lock.json", StringComparison.Ordinal) && show.Result?["upgrades"] is null, "g04.order LockShow run lock path, no catalog no upgrades");
            var verify = lSvc.LockVerify("po_goodlock");
            check(!verify.Ok && (verify.Error?.Code ?? "").StartsWith("NF-LOCK", StringComparison.Ordinal), "g04.order LockVerify sends lock to core [" + verify.Error?.Code + "]");
            var upNoCat = lSvc.LockUpgrades("po_goodlock");
            check(!upNoCat.Ok && upNoCat.Error?.Code == "NF-LOCK-014" && upNoCat.Exit == 1, "g04.order LockUpgrades without catalog");

            CoreTestSupport.WriteJson(System.IO.Path.Combine(lHome, "catalog.json"), Obj("""{"schema":"nf-run-lock-catalog/1","packages":[]}"""));
            var showCat = lSvc.LockShow("po_goodlock");
            check(showCat.Ok && showCat.Result?["upgrades"] is not null, "g04.order LockShow with catalog embeds upgrades result");
            var verifyCat = lSvc.LockVerify("po_goodlock");
            check(verifyCat.Ok ? verifyCat.Result is not null : verifyCat.Error is not null, "g04.order LockVerify with catalog returns core response");
            var upCat = lSvc.LockUpgrades("po_goodlock");
            check(upCat.Error?.Code != "NF-LOCK-014", "g04.order LockUpgrades with catalog reaches core [" + upCat.Error?.Code + "]");
            var apply = lSvc.LockChangeLatest("po_goodlock", "bump", "ui", true);
            check(apply.Error?.Code is null or not ("NF-LOCK-014" or "NF-LOCK-020" or "NF-LOCK-021"), "g04.order LockChangeLatest with catalog reaches core [" + apply.Error?.Code + "]");
            var applyExpected = lSvc.LockChangeLatest("po_goodlock", "bump", "", true, "deadbeef");
            check(applyExpected.Error?.Code is null or not ("NF-LOCK-020" or "NF-LOCK-021"), "g04.order LockChangeLatest with expectedDigest reaches core [" + applyExpected.Error?.Code + "]");
            var targetPath = System.IO.Path.Combine(lHome, "target-lock.json");
            CoreTestSupport.WriteJson(targetPath, Obj("""{"schema":"nf-run-lock/1","lock_digest":"abc"}"""));
            var toLock = lSvc.LockChangeToLock("po_goodlock", targetPath, "reason", "", true, "deadbeef");
            check(!toLock.Ok && toLock.Error is not null, "g04.order LockChangeToLock invalid target rejected by core [" + toLock.Error?.Code + "]");

            CoreTestSupport.WriteText(System.IO.Path.Combine(lHome, "catalog.json"), "{bad");
            check(lSvc.LockUpgrades("po_goodlock").Error?.Code == "NF-LOCK-014", "g04.order LockUpgrades corrupt catalog treated as missing");

            // head.json 各状态
            var d1 = Obj("""{"schema":"nf-production-order/1","id":"po_headcorrupt","title":"h","state":"draft","revision":1,"runs":[]}""");
            CoreTestSupport.WriteJson(System.IO.Path.Combine(lOrders, "po_headcorrupt.json"), d1);
            CoreTestSupport.WriteText(System.IO.Path.Combine(lHome, "locks", "po_headcorrupt", "head.json"), "{bad");
            check(lSvc.LockShow("po_headcorrupt").Error?.Code == "NF-LOCK-026", "g04.order LockShow corrupt head.json fail-closed");

            var d2 = Obj("""{"schema":"nf-production-order/1","id":"po_headmiss","title":"h","state":"draft","revision":1,"runs":[]}""");
            CoreTestSupport.WriteJson(System.IO.Path.Combine(lOrders, "po_headmiss.json"), d2);
            var d2Digest = CoreTestSupport.CanonicalDigest(client, d2);
            CoreTestSupport.WriteJson(System.IO.Path.Combine(lHome, "locks", "po_headmiss", "head.json"),
                new JsonObject { ["order_canonical_digest"] = d2Digest, ["lock_path"] = "locks/po_headmiss/h.json" });
            check(lSvc.LockShow("po_headmiss").Error?.Code == "NF-LOCK-025", "g04.order LockShow matched head with missing target falls back to no-lock");

            var d3 = Obj("""{"schema":"nf-production-order/1","id":"po_headbad","title":"h","state":"draft","revision":1,"runs":[]}""");
            CoreTestSupport.WriteJson(System.IO.Path.Combine(lOrders, "po_headbad.json"), d3);
            var d3Digest = CoreTestSupport.CanonicalDigest(client, d3);
            CoreTestSupport.WriteJson(System.IO.Path.Combine(lHome, "locks", "po_headbad", "head.json"),
                new JsonObject { ["order_canonical_digest"] = d3Digest, ["lock_path"] = "locks/po_headbad/h.json" });
            CoreTestSupport.WriteText(System.IO.Path.Combine(lHome, "locks", "po_headbad", "h.json"), "{bad");
            check(lSvc.LockShow("po_headbad").Error?.Code == "NF-LOCK-026", "g04.order LockShow corrupt head target lock fail-closed");

            var d4 = Obj("""{"schema":"nf-production-order/1","id":"po_headok","title":"h","state":"draft","revision":1,"runs":[]}""");
            CoreTestSupport.WriteJson(System.IO.Path.Combine(lOrders, "po_headok.json"), d4);
            var d4Digest = CoreTestSupport.CanonicalDigest(client, d4);
            CoreTestSupport.WriteJson(System.IO.Path.Combine(lHome, "locks", "po_headok", "head.json"),
                new JsonObject { ["order_canonical_digest"] = d4Digest, ["lock_path"] = "locks/po_headok/h.json" });
            CoreTestSupport.WriteJson(System.IO.Path.Combine(lHome, "locks", "po_headok", "h.json"),
                new JsonObject { ["schema"] = "nf-run-lock/1", ["lock_digest"] = "head123", ["packages"] = new JsonArray() });
            var showHead = lSvc.LockShow("po_headok");
            check(showHead.Ok && showHead.Result?["source"]?.GetValue<string>() == "changed" && showHead.Result?["lock_digest"]?.GetValue<string>() == "head123",
                "g04.order LockShow prefers matching head.json lock");
            check((showHead.Result?["lock_path"]?.GetValue<string>() ?? "").EndsWith(System.IO.Path.Combine("locks", "po_headok", "h.json"), StringComparison.Ordinal),
                "g04.order LockShow head lock path");

            var d5 = Obj("""{"schema":"nf-production-order/1","id":"po_headstale","title":"h","state":"draft","revision":1,"runs":[]}""");
            CoreTestSupport.WriteJson(System.IO.Path.Combine(lOrders, "po_headstale.json"), d5);
            CoreTestSupport.WriteJson(System.IO.Path.Combine(lHome, "locks", "po_headstale", "head.json"),
                new JsonObject { ["order_canonical_digest"] = CoreTestSupport.Hex('0'), ["lock_path"] = "locks/po_headstale/h.json" });
            check(lSvc.LockShow("po_headstale").Error?.Code == "NF-LOCK-025", "g04.order LockShow stale head digest ignored");

            var d6 = Obj("""{"schema":"nf-production-order/1","id":"po_runbad","title":"h","state":"draft","revision":1,"runs":[{"run_dir":"runs/po_runbad/r1"}]}""");
            CoreTestSupport.WriteJson(System.IO.Path.Combine(lOrders, "po_runbad.json"), d6);
            CoreTestSupport.WriteText(System.IO.Path.Combine(lHome, "runs", "po_runbad", "r1", "lock.json"), "{bad");
            check(lSvc.LockShow("po_runbad").Error?.Code == "NF-LOCK-026", "g04.order LockShow corrupt run lock fail-closed");

            var d7 = Obj("""{"schema":"nf-production-order/1","id":"po_nolock","title":"h","state":"draft","revision":1,"runs":[]}""");
            CoreTestSupport.WriteJson(System.IO.Path.Combine(lOrders, "po_nolock.json"), d7);
            var noLock = lSvc.LockShow("po_nolock");
            check(!noLock.Ok && noLock.Error?.Code == "NF-LOCK-025" && noLock.Exit == 1, "g04.order LockShow no run lock reports NF-LOCK-025");
        }
        finally { CoreTestSupport.TryDelete(lHome); }
    }
}
