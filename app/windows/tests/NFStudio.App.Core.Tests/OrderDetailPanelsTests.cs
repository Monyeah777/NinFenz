using System.Security.Cryptography;
using System.Text;
using System.Text.Json.Nodes;
using NFStudio.App.Core.Domain.Orders;

namespace NFStudio.App.Core.Tests;

/// <summary>G-04 补测：详情页辅助面板 VM（干跑/预检/解释/参数/复现包/运行锁）真实行为（挂真实 core 与真实文件）。</summary>
internal static class OrderDetailPanelsTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            NullServiceExtra(check);
            using var core = OrderCoreSession.TryOpen("detail");
            if (core is null) return;
            DryRunFlow(check, core);
            CanBuildFlow(check, core);
            ExplainFlow(check, core);
            ParamFlow(check, core);
            ReproFlow(check, core);
            LockFlow(check, core);
            SampleBundleFlow(check, core);
            BlockerJumpFlow(check, core);
        }
        catch (Exception ex)
        {
            check(false, "OrderDetailPanelsTests crashed: " + ex.Message);
        }
    }

    private static void NullServiceExtra(Action<bool, string> check)
    {
        var dry = new OrderDryRunViewModel(null);
        dry.Clear();
        check(dry.ContentVersion == 1 && dry.StatusText == "" && dry.Slots.Count == 0, "dryrun clear without core bumps version");
        dry.Run("", "");
        check(dry.StatusText == "干跑不可用：核心尚未就绪", "dryrun null core early guard");
        var can = new OrderCanBuildViewModel(null);
        can.Clear();
        check(can.ContentVersion == 1 && can.BlockerPaths.Count == 0, "canbuild clear without core bumps version");
        can.Run("", "", "");
        check(can.VerdictText == "预检不可用：核心尚未就绪", "canbuild null core early guard");
        var exp = new OrderExplainViewModel(null);
        exp.ResetJump();
        check(exp.ShowCard("x", 0) == OrderCardApply.None && exp.LinkJumpTextAt(0) is null, "explain null core has no card");
        var param = new OrderParamPanelViewModel(null);
        var form = param.Load("po_x", "x");
        check(form.OrderId == "po_x" && !form.HasSchema && !form.CanSave && form.Fields.Count == 0 && form.StatusText == "", "param null core returns empty form");
        check(!param.Save("po_x", Array.Empty<OrderParamInput>()) && param.StatusText == "核心尚未就绪", "param null core save refused");
        var repro = new OrderReproViewModel(null);
        repro.Clear();
        check(repro.StatusText == "" && repro.BundleDir == "" && repro.OutputItems.Count == 0 && repro.MissingItems.Count == 0 && repro.DivergenceItems.Count == 0, "repro clear");
        var lockVm = new OrderLockViewModel(null);
        lockVm.Clear();
        check(lockVm.StatusText == "" && lockVm.PackageItems.Count == 0 && lockVm.UpgradeItems.Count == 0 && lockVm.IssueItems.Count == 0, "lock clear");
        lockVm.ShowUpgrades("po_x");
        check(lockVm.StatusText == "核心/订单尚未就绪：请先载入订单", "lock upgrades null core");
        lockVm.Verify("po_x");
        check(lockVm.StatusText == "核心/订单尚未就绪：请先载入订单", "lock verify null core");
        lockVm.ChangeLatest("po_x", "r", true);
        check(lockVm.StatusText == "核心/订单尚未就绪：请先载入订单", "lock change null core");
    }

    private static string DebugPlan(OrderCoreSession core) =>
        Path.Combine(core.RepoRoot, "app", "fixtures", "debug-session", "valid", "plan-debug-demo.json");

    private static void DryRunFlow(Action<bool, string> check, OrderCoreSession core)
    {
        var made = core.Orders.CreateDraft("详情干跑测试单", "longform");
        check(made.Ok, "dryrun fixture draft created");
        var order = made.Result!["path"]!.GetValue<string>();
        var plan = DebugPlan(core);

        var vm = new OrderDryRunViewModel(core.Orders);
        check(vm.ContentVersion == 0 && vm.StatusText == "" && vm.Slots.Count == 0, "dryrun starts empty");
        vm.Run("", plan);
        check(vm.StatusText == "干跑不可用：没有生产单路径" && vm.ContentVersion == 0, "dryrun missing order path guard");
        vm.Run(order, "   ");
        check(vm.StatusText == "干跑未执行：先填 nf-assembly-plan/2 JSON 路径（原页面状态未变）" && vm.ContentVersion == 0, "dryrun blank plan guard");
        vm.Run(order, Path.Combine(core.Home, "missing-plan.json"));
        check(vm.StatusText.StartsWith("干跑被拒：NF-E-004 · 计划文件不存在：", StringComparison.Ordinal) && vm.ContentVersion == 1, "dryrun missing plan rejected");
        vm.Run(Path.Combine(core.Home, "missing-order.json"), plan);
        check(vm.StatusText.StartsWith("干跑被拒：NF-ORD-006 · 生产单不存在：", StringComparison.Ordinal) && vm.ContentVersion == 2, "dryrun missing order rejected");
        var badPlan = Path.Combine(core.Home, "bad-plan.json");
        File.WriteAllText(badPlan, "{}");
        vm.Run(order, badPlan);
        check(vm.StatusText.StartsWith("干跑被拒：NF-DRY-006 · ", StringComparison.Ordinal) && vm.ContentVersion == 3, "dryrun invalid plan rejected");
        vm.Run(order, plan);
        check(vm.StatusText.StartsWith("verdict=blocked · blocked：", StringComparison.Ordinal) && vm.ContentVersion == 4, "dryrun blocked report loaded");
        check(vm.DigestText.StartsWith("dry_run_digest: ", StringComparison.Ordinal)
            && vm.DigestText.Contains("plan_digest: ", StringComparison.Ordinal)
            && vm.DigestText.Contains("order_ref: ", StringComparison.Ordinal), "dryrun digest text");
        check(vm.SummaryText.StartsWith("summary: steps 3", StringComparison.Ordinal), "dryrun summary text");
        check(vm.Slots.Count == 4 && vm.SlotDetails.Count == 4 && vm.Steps.Count == 3 && vm.Issues.Count == 8, "dryrun row counts");
        check(vm.SlotDetailAt(0) == vm.SlotDetails[0] && vm.SlotDetailAt(-1) == "" && vm.SlotDetailAt(99) == "", "dryrun slot detail bounds");
        check(vm.SlotDetailText == "", "dryrun clears selected slot detail");
        vm.Clear();
        check(vm.ContentVersion == 5 && vm.StatusText == "" && vm.DigestText == "" && vm.SummaryText == ""
            && vm.Slots.Count == 0 && vm.SlotDetails.Count == 0 && vm.Steps.Count == 0 && vm.Issues.Count == 0, "dryrun clear resets content");
    }

    private static void CanBuildFlow(Action<bool, string> check, OrderCoreSession core)
    {
        var made = core.Orders.CreateDraft("详情预检测试单", "longform");
        check(made.Ok, "canbuild fixture draft created");
        var order = made.Result!["path"]!.GetValue<string>();
        var plan = DebugPlan(core);

        var vm = new OrderCanBuildViewModel(core.Orders);
        vm.Run("", plan, "");
        check(vm.VerdictText == "预检不可用：没有生产单路径" && vm.ContentVersion == 0, "canbuild missing order path guard");
        vm.Run(order, "", "");
        check(vm.VerdictText == "预检未执行：先在上方填 nf-assembly-plan/2 JSON 路径（原页面状态未变）" && vm.ContentVersion == 0, "canbuild blank plan guard");
        vm.Run(order, Path.Combine(core.Home, "missing-plan.json"), "");
        check(vm.VerdictText.StartsWith("预检被拒：NF-E-004 · 计划文件不存在：", StringComparison.Ordinal) && vm.ContentVersion == 1, "canbuild missing plan rejected");
        vm.Run(Path.Combine(core.Home, "missing-order.json"), plan, "");
        check(vm.VerdictText.StartsWith("预检被拒：NF-ORD-006 · 生产单不存在：", StringComparison.Ordinal) && vm.ContentVersion == 2, "canbuild missing order rejected");
        vm.Run(order, plan, Path.Combine(core.Home, "missing-inventory.json"));
        check(vm.VerdictText.StartsWith("预检被拒：NF-CAN-007 · ", StringComparison.Ordinal) && vm.ContentVersion == 3, "canbuild missing inventory rejected");
        var badInv = Path.Combine(core.Home, "bad-inventory.json");
        File.WriteAllText(badInv, "{not-json");
        vm.Run(order, plan, badInv);
        check(vm.VerdictText.StartsWith("预检被拒：NF-CAN-001 · ", StringComparison.Ordinal) && vm.ContentVersion == 4, "canbuild invalid inventory rejected");
        var badPlan = Path.Combine(core.Home, "bad-canbuild-plan.json");
        File.WriteAllText(badPlan, "{}");
        vm.Run(order, badPlan, "");
        check(vm.VerdictText.StartsWith("预检被拒：NF-CAN-002 · ", StringComparison.Ordinal) && vm.ContentVersion == 5, "canbuild invalid plan rejected");
        var badOrder = Path.Combine(core.Home, "bad-canbuild-order.json");
        File.WriteAllText(badOrder, "{not-json");
        vm.Run(badOrder, plan, "");
        check(vm.VerdictText.StartsWith("预检被拒：NF-CAN-002 · ", StringComparison.Ordinal) && vm.ContentVersion == 6, "canbuild invalid order rejected");

        vm.Run(order, plan, "");
        check(vm.VerdictText.StartsWith("verdict=cannot_build · 不可满足：按下面 blockers 的修法补齐", StringComparison.Ordinal) && vm.ContentVersion == 7, "canbuild report loaded");
        check(vm.DigestText.StartsWith("can_build_digest: ", StringComparison.Ordinal)
            && vm.DigestText.Contains("plan_digest: ", StringComparison.Ordinal)
            && vm.DigestText.Contains("inventory_digest: ", StringComparison.Ordinal)
            && vm.DigestText.Contains("order ", StringComparison.Ordinal), "canbuild digest text");
        check(vm.SummaryText.StartsWith("summary: requirements ", StringComparison.Ordinal) && vm.SummaryText.Contains("hit_limit=", StringComparison.Ordinal), "canbuild summary text");
        check(vm.RequirementItems.Count == 9 && vm.BlockerItems.Count == 3 && vm.BlockerDetails.Count == 3 && vm.BlockerPaths.Count == 3, "canbuild row counts");
        check(vm.BlockerPaths[0] == "$.order.recipe" && vm.BlockerPaths[1] == "$.order.targets" && vm.BlockerPaths[2] == "$.delivery", "canbuild blocker paths");
        check(vm.BlockerDetailAt(0) == vm.BlockerDetails[0] && vm.BlockerDetailAt(-1) == "" && vm.BlockerDetailAt(99) == "", "canbuild blocker detail bounds");
        check(vm.BlockerPathAt(0) == "$.order.recipe" && vm.BlockerPathAt(-1) is null && vm.BlockerPathAt(99) is null, "canbuild blocker path bounds");
        check(vm.BlockerDetailText == "" && vm.JumpText == "", "canbuild clears selected blocker detail");
        vm.Clear();
        check(vm.ContentVersion == 8 && vm.VerdictText == "" && vm.DigestText == "" && vm.SummaryText == ""
            && vm.RequirementItems.Count == 0 && vm.BlockerItems.Count == 0 && vm.BlockerDetails.Count == 0 && vm.BlockerPaths.Count == 0, "canbuild clear resets content");
    }

    private static string ShaText(string text) =>
        Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(text))).ToLowerInvariant();

    private static void ExplainFlow(Action<bool, string> check, OrderCoreSession core)
    {
        var made = core.Orders.CreateDraft("详情解释测试单", "longform");
        check(made.Ok, "explain fixture draft created");
        var order = made.Result!["path"]!.GetValue<string>();
        var orderId = Path.GetFileNameWithoutExtension(order);
        var vm = new OrderExplainViewModel(core.Orders);

        vm.Load("");
        check(vm.StatusText == "解释不可用：没有生产单路径" && vm.ContentVersion == 0, "explain missing order path guard");
        vm.Load(order);
        check(vm.StatusText.StartsWith("解释不可用：NF-EXPL-008 · ", StringComparison.Ordinal) && vm.ContentVersion == 1, "explain without run fails");
        check(vm.FragmentIds.Count == 0 && vm.CardText == "" && vm.LinkItems.Count == 0, "explain failure clears content");
        vm.Load(Path.Combine(core.Home, "missing-explain-order.json"));
        check(vm.StatusText.StartsWith("解释不可用：NF-ORD-006 · ", StringComparison.Ordinal) && vm.ContentVersion == 2, "explain missing order fails");
        check(vm.ShowCard(order, 0) == OrderCardApply.None && vm.ShowCard(order, -1) == OrderCardApply.None, "explain no fragments is None");
        check(vm.LinkJumpTextAt(0) is null && vm.LinkJumpTextAt(-1) is null, "explain no links has no jump text");

        var read = core.Orders.Read(order);
        var canonical = read.Result!["canonical_digest"]!.GetValue<string>();
        var frozen = read.Result!["frozen_digest"]!.GetValue<string>();
        const string runId = "0123456789abcdef";
        var planDigest = new string('a', 64);
        const string fragmentId = "frag_0123456789abcdef";
        var quote = "第一段内容";
        var artifact = "结果正文 第一段内容 尾巴";
        var provenance = new JsonObject
        {
            ["schema"] = "nf-provenance/1",
            ["order_ref"] = new JsonObject { ["order_id"] = orderId, ["revision"] = 1, ["canonical_digest"] = canonical, ["frozen_digest"] = frozen },
            ["plan_digest"] = planDigest,
            ["run_id"] = runId,
            ["artifact"] = "result.md",
            ["artifact_digest"] = ShaText(artifact),
            ["fragments"] = new JsonArray
            {
                new JsonObject
                {
                    ["fragment_id"] = fragmentId, ["artifact"] = "result.md", ["start"] = 0, ["end"] = 5,
                    ["text_digest"] = ShaText(quote), ["quote"] = quote, ["prefix"] = "", ["suffix"] = "",
                    ["generated_by"] = "act:S01"
                }
            },
            ["activities"] = new JsonArray
            {
                new JsonObject
                {
                    ["id"] = "act:S01", ["step"] = "S01", ["executor"] = "module", ["module"] = null,
                    ["inputs_digest"] = new string('b', 64), ["used"] = new JsonArray(), ["generated"] = new JsonArray()
                }
            },
            ["entities"] = new JsonArray(),
            ["agents"] = new JsonArray(),
            ["edges"] = new JsonArray(),
            ["gaps"] = new JsonArray(),
            ["provenance_digest"] = new string('c', 64)
        };
        var runDir = Path.Combine(core.Home, "runs", orderId, "r1");
        Directory.CreateDirectory(runDir);
        File.WriteAllText(Path.Combine(runDir, "provenance.json"), provenance.ToJsonString());
        File.WriteAllText(Path.Combine(runDir, "result.md"), artifact);
        File.WriteAllText(Path.Combine(runDir, "run.json"), new JsonObject
        {
            ["schema"] = "nf-run/1", ["run_id"] = runId, ["plan_digest"] = planDigest, ["status"] = "completed",
            ["order_ref"] = new JsonObject { ["order_id"] = orderId, ["revision"] = 1 }
        }.ToJsonString());
        var doc = JsonNode.Parse(File.ReadAllText(order))!.AsObject();
        doc["runs"] = new JsonArray
        {
            new JsonObject { ["run_id"] = runId, ["revision"] = 1, ["run_dir"] = "runs/" + orderId + "/r1" }
        };
        File.WriteAllText(order, doc.ToJsonString());

        vm.Load(order);
        check(vm.StatusText.StartsWith("fragments 1 · explained 1/1 · unexplained 0", StringComparison.Ordinal), "explain list loaded");
        check(vm.FragmentIds.Count == 1 && vm.FragmentIds[0] == fragmentId && vm.FragmentItems.Count == 1 && vm.FragmentItems[0].Contains("生成者 act:S01", StringComparison.Ordinal), "explain fragments typed");
        check(vm.ContentVersion == 3 && vm.CardText == "" && vm.LinkItems.Count == 0, "explain load clears previous selection");

        var apply = vm.ShowCard(order, 0);
        check(apply == OrderCardApply.Full, "explain card apply is Full");
        check(vm.CardText.StartsWith("来源卡 " + fragmentId + " · ", StringComparison.Ordinal) && vm.CardText.Contains("quote: " + quote, StringComparison.Ordinal), "explain card text");
        check(vm.LinkItems.Count == 4 && vm.LinkKinds.Count == 4 && vm.LinkDocs.Count == 4 && vm.LinkRefs.Count == 4 && vm.LinkIds.Count == 4, "explain card links populated");
        check(vm.LinkKinds[0] == "fragment" && vm.LinkDocs[0] == "provenance" && vm.LinkRefs[0] == "$.fragments[0]" && vm.LinkIds[0] == fragmentId, "explain first link typed");
        check(vm.LinkJumpTextAt(0) == "跳到源对象 → fragment · provenance:$.fragments[0] · id=" + fragmentId, "explain link jump text");
        check(vm.LinkJumpTextAt(4) is null && vm.LinkJumpTextAt(-1) is null, "explain link jump bounds");
        vm.ResetJump();
        check(vm.JumpText == "", "explain reset jump");
        check(vm.ShowCard(order, 1) == OrderCardApply.None && vm.ShowCard(order, -1) == OrderCardApply.None, "explain card index bounds");

        File.Delete(Path.Combine(runDir, "provenance.json"));
        var failed = vm.ShowCard(order, 0);
        check(failed == OrderCardApply.TextOnly && vm.CardText.StartsWith("来源卡不可用：NF-EXPL-007 · ", StringComparison.Ordinal), "explain missing provenance is TextOnly");
        vm.Load(order);
        check(vm.StatusText.StartsWith("解释不可用：NF-EXPL-007 · ", StringComparison.Ordinal), "explain reload failure");
        check(vm.FragmentIds.Count == 0 && vm.FragmentItems.Count == 0 && vm.LinkItems.Count == 0 && vm.CardText == "" && vm.LinkJumpTextAt(0) is null, "explain reload failure clears content");
    }

    private static void CopyDir(string from, string to)
    {
        Directory.CreateDirectory(to);
        foreach (var file in Directory.GetFiles(from)) File.Copy(file, Path.Combine(to, Path.GetFileName(file)), true);
        foreach (var dir in Directory.GetDirectories(from)) CopyDir(dir, Path.Combine(to, Path.GetFileName(dir)));
    }

    private static void ParamFlow(Action<bool, string> check, OrderCoreSession core)
    {
        var made = core.Orders.CreateDraft("详情参数测试单", "longform");
        check(made.Ok, "param fixture draft created");
        var ownOrder = made.Result!["path"]!.GetValue<string>();
        var vm = new OrderParamPanelViewModel(core.Orders);
        var noSchema = vm.Load("po_own", ownOrder);
        check(!noSchema.HasSchema && !noSchema.CanSave && noSchema.Fields.Count == 0 && noSchema.StatusText == "该 recipe 未声明 parameter_schema（无参数字段）", "param load without schema");
        var missing = vm.Load("po_missing", Path.Combine(core.Home, "missing-param-order.json"));
        check(!missing.HasSchema && missing.StatusText.StartsWith("参数表不可用：", StringComparison.Ordinal), "param load missing order fails");

        CopyDir(Path.Combine(core.RepoRoot, "app", "fixtures", "recipe-change-impact", "root"), core.Home);
        var demoPath = Path.Combine(core.Home, "orders", "po_demo-a.json");
        var form = vm.Load("po_demo-a", demoPath);
        check(form.HasSchema && form.CanSave && form.Fields.Count == 2 && form.OrderId == "po_demo-a"
            && form.StatusText.StartsWith("参数表: 2 行 · schema_digest=", StringComparison.Ordinal), "param load typed form");
        var tone = form.Fields.First(f => f.Name == "tone");
        var depth = form.Fields.First(f => f.Name == "depth");
        check(tone.Kind == OrderParamFieldKind.Enum && tone.Options.Count == 2 && tone.SelectedOption == "冷静", "param enum field bound");
        check(depth.Kind == OrderParamFieldKind.Text && depth.Text == "2", "param text field bound");

        check(vm.Save("po_demo-a", new[] { OrderParamInput.ForEnum("tone", "活泼"), OrderParamInput.ForJson("depth", "3") }), "param save enum + json succeeds");
        check(vm.StatusText == "已保存 parameters（draft）", "param save success status");
        var saved = JsonNode.Parse(File.ReadAllText(demoPath))!.AsObject();
        check(saved["parameters"]?["tone"]?.GetValue<string>() == "活泼" && saved["parameters"]?["depth"]?.GetValue<int>() == 3, "param save writes typed values");
        var reloaded = vm.Load("po_demo-a", demoPath);
        check(reloaded.Fields.First(f => f.Name == "tone").SelectedOption == "活泼", "param reload reads saved value");

        check(!vm.Save("po_demo-a", new[] { new OrderParamInput("flag", OrderParamInputKind.Boolean, "", true) }), "param save boolean unknown field rejected");
        check(vm.StatusText.StartsWith("保存被拒：", StringComparison.Ordinal), "param save boolean rejection status");
        check(!vm.Save("po_demo-a", new[] { OrderParamInput.ForJson("depth", "{not-json") }), "param save malformed json text rejected");
        check(vm.StatusText.StartsWith("保存被拒：", StringComparison.Ordinal), "param save malformed json status");
        check(!vm.Save("po_demo-a", new[] { OrderParamInput.ForJson("depth", "{\"a\":1}") }), "param save non-scalar json rejected");
        check(!vm.Save("po_demo-a", new[] { OrderParamInput.ForJson("depth", null) }), "param save null json text rejected");
        check(!vm.Save("bad id", new[] { OrderParamInput.ForEnum("tone", "冷静") }), "param save invalid order id rejected");
        check(vm.StatusText.StartsWith("保存被拒：NF-E-003 · 生产单 id 不合法", StringComparison.Ordinal), "param save invalid order id status");
        check(!vm.Save("po_demo-a", new[] { OrderParamInput.ForEnum("tone", "不存在") }), "param save enum out of options rejected");
        check(vm.StatusText.StartsWith("保存被拒：", StringComparison.Ordinal), "param save enum rejection status");
    }

    private static void ReproFlow(Action<bool, string> check, OrderCoreSession core)
    {
        var repro = new OrderReproViewModel(core.Orders);
        check(!repro.Export("", ""), "repro export blank args refused");
        check(repro.StatusText.StartsWith("导出失败：NF-E-003 · ", StringComparison.Ordinal), "repro export blank args status");
        check(!repro.Export("po_missing-demo", Path.Combine(core.Home, "repro-out-x")), "repro export missing order refused");
        check(repro.StatusText.StartsWith("导出失败：", StringComparison.Ordinal), "repro export missing order status");
        repro.Verify("");
        check(repro.StatusText.StartsWith("校验失败：NF-E-003 · ", StringComparison.Ordinal), "repro verify blank dir status");
        repro.Verify(Path.Combine(core.Home, "no-such-bundle"));
        check(repro.StatusText.StartsWith("校验失败：", StringComparison.Ordinal) && repro.DigestText == "" && repro.BundleDir == "", "repro verify missing bundle status");
        repro.Rebuild("", "", true);
        check(repro.StatusText.StartsWith("重建失败：NF-E-003 · ", StringComparison.Ordinal), "repro rebuild blank args status");
        repro.Rebuild(Path.Combine(core.Home, "no-such-bundle"), Path.Combine(core.Home, "rebuild-out"), true);
        check(repro.StatusText.StartsWith("重建失败：", StringComparison.Ordinal) && repro.OutputItems.Count == 0, "repro rebuild missing bundle status");
        repro.Clear();
        check(repro.StatusText == "" && repro.DigestText == "" && repro.BundleDir == "" && repro.MissingItems.Count == 0 && repro.DivergenceItems.Count == 0, "repro clear resets");
    }

    private static void LockFlow(Action<bool, string> check, OrderCoreSession core)
    {
        var made = core.Orders.CreateDraft("详情运行锁测试单", "longform");
        check(made.Ok, "lock fixture draft created");
        var order = made.Result!["path"]!.GetValue<string>();
        var orderId = Path.GetFileNameWithoutExtension(order);
        var vm = new OrderLockViewModel(core.Orders);

        vm.Show("po_missing-demo");
        check(vm.StatusText.StartsWith("读取运行锁失败：NF-ORD-006 · ", StringComparison.Ordinal), "lock show missing order fails");
        vm.ShowUpgrades("po_missing-demo");
        check(vm.StatusText.StartsWith("读取升级提示失败：NF-ORD-006 · ", StringComparison.Ordinal), "lock upgrades missing order fails");
        vm.Verify("po_missing-demo");
        check(vm.StatusText.StartsWith("校验运行锁失败：NF-ORD-006 · ", StringComparison.Ordinal), "lock verify missing order fails");
        vm.ChangeLatest("po_missing-demo", "r", true);
        check(vm.StatusText.StartsWith("换锁被拒绝/失败：NF-ORD-006 · ", StringComparison.Ordinal), "lock change missing order fails");
        vm.ChangeLatest(orderId, "r", false);
        check(vm.StatusText.StartsWith("换锁被拒绝/失败：NF-LOCK-020 · ", StringComparison.Ordinal), "lock change without confirm rejected");
        vm.ChangeLatest(orderId, "  ", true);
        check(vm.StatusText.StartsWith("换锁被拒绝/失败：NF-LOCK-021 · ", StringComparison.Ordinal), "lock change without reason rejected");
        vm.Show(orderId);
        check(vm.StatusText.StartsWith("读取运行锁失败：NF-LOCK-025 · ", StringComparison.Ordinal), "lock show without run lock fails");
        vm.Show("");
        check(vm.StatusText == "核心/订单尚未就绪：请先载入订单", "lock show blank id not ready");

        var runDir = Path.Combine(core.Home, "runs", orderId, "r1");
        Directory.CreateDirectory(runDir);
        File.WriteAllText(Path.Combine(runDir, "lock.json"), new JsonObject
        {
            ["schema"] = "nf-run-lock/1",
            ["lock_digest"] = new string('d', 64),
            ["packages"] = new JsonArray
            {
                new JsonObject { ["kind"] = "module", ["id"] = "mod-a", ["version"] = "1.0.0", ["digest"] = new string('a', 64) }
            },
            ["capabilities"] = new JsonObject { ["registry_digest"] = new string('b', 64), ["used"] = new JsonArray() }
        }.ToJsonString());
        var doc = JsonNode.Parse(File.ReadAllText(order))!.AsObject();
        doc["runs"] = new JsonArray
        {
            new JsonObject { ["run_id"] = "0123456789abcdef", ["revision"] = 1, ["run_dir"] = "runs/" + orderId + "/r1" }
        };
        File.WriteAllText(order, doc.ToJsonString());

        vm.Show(orderId);
        check(vm.StatusText.StartsWith("运行锁已读取（只读）", StringComparison.Ordinal), "lock show reads run lock");
        check(vm.DigestText.StartsWith("lock_digest=" + new string('d', 64) + " · source=run · ", StringComparison.Ordinal), "lock show digest text");
        check(vm.PackageItems.Count == 2 && vm.PackageItems[0].StartsWith("module:mod-a@1.0.0 · digest=", StringComparison.Ordinal), "lock show packages listed");
        check(vm.UpgradeItems.Count == 1 && vm.UpgradeItems[0].StartsWith("（未发现 catalog", StringComparison.Ordinal), "lock show no catalog upgrade hint");
        check(vm.IssueItems.Count == 0, "lock show has no issues");

        vm.ShowUpgrades(orderId);
        check(vm.StatusText.StartsWith("读取升级提示失败：NF-LOCK-014 · ", StringComparison.Ordinal), "lock upgrades without catalog fails");
        vm.Verify(orderId);
        check(vm.StatusText.StartsWith("校验未通过（fail-closed：", StringComparison.Ordinal), "lock verify reports fail-closed verdict");
        check(vm.IssueItems.Count >= 2 && vm.IssueItems[0].StartsWith("问题 NF-LOCK-001 · ", StringComparison.Ordinal), "lock verify lists missing tool/sources issues");
        check(vm.DigestText.StartsWith("lock_digest=" + new string('d', 64) + " · computed=", StringComparison.Ordinal), "lock verify digest text");
        vm.ChangeLatest(orderId, "转新锁", true);
        check(vm.StatusText.StartsWith("换锁被拒绝/失败：NF-LOCK-014 · ", StringComparison.Ordinal), "lock change without catalog fails");
        check(vm.PackageItems.Count == 0 && vm.IssueItems.Count == 0 && vm.DigestText == "", "lock failure clears previous content");
    }

    /// <summary>把 form-sample 的 order/plan/inventory 三段写到本会话 home，返回路径。</summary>
    private static (string Order, string Plan, string Inventory, JsonObject Sample) WriteSampleBundle(OrderCoreSession core, string sampleFile, string tag)
    {
        var doc = JsonNode.Parse(File.ReadAllText(Path.Combine(core.RepoRoot, "app", "fixtures", "form-samples", sampleFile))) as JsonObject;
        var order = doc!["order"]!.AsObject();
        var id = order["id"]!.GetValue<string>();
        var ordersDir = Path.Combine(core.Home, "orders");
        Directory.CreateDirectory(ordersDir);
        var orderPath = Path.Combine(ordersDir, id + ".json");
        File.WriteAllText(orderPath, order.ToJsonString());
        var planPath = Path.Combine(core.Home, tag + "-plan.json");
        File.WriteAllText(planPath, doc["build"]!["plan"]!.ToJsonString());
        var invPath = Path.Combine(core.Home, tag + "-inventory.json");
        File.WriteAllText(invPath, doc["build"]!["inventory"]!.ToJsonString());
        return (orderPath, planPath, invPath, doc);
    }

    private static void SampleBundleFlow(Action<bool, string> check, OrderCoreSession core)
    {
        var bundle = WriteSampleBundle(core, "sample_longform_cost_brief.json", "bundle");
        var panels = new OrderDetailPanelsViewModel(core.Orders);
        check(panels.Orders is not null && panels.DryRun is not null && panels.CanBuild is not null
            && panels.Explain is not null && panels.Param is not null && panels.Repro is not null && panels.Lock is not null, "panels construct all sub-view-models");

        check(panels.RunDryRun(bundle.Order, bundle.Plan), "panels dryrun ready advances content version");
        check(panels.DryRun!.StatusText == "verdict=ready · 可开跑（这是预报，不是已成功）", "panels dryrun ready verdict text");
        check(!panels.RunDryRun(bundle.Order, ""), "panels dryrun early return does not rebind");
        check(panels.RunCanBuild(bundle.Order, bundle.Plan, bundle.Inventory), "panels canbuild success advances content version");
        check(panels.CanBuild!.VerdictText.StartsWith("verdict=cannot_build · 不可满足：", StringComparison.Ordinal), "panels canbuild sample verdict text");
        check(panels.CanBuild.BlockerPaths.Count == 1 && panels.CanBuild.BlockerPaths[0] == "$.delivery", "panels canbuild sample blocker path");
        check(!panels.RunCanBuild(bundle.Order, "", ""), "panels canbuild early return does not rebind");
        var jump = panels.JumpToBlocker(0, false);
        check(!jump.SelectSlot && jump.SlotIndex == -1 && jump.DetailText == panels.CanBuild.BlockerDetailAt(0), "panels jump blocker carries detail");
        check(jump.JumpText == "跳到：相关字段 $.delivery（Enter 定位）", "panels jump blocker fallback label");
        check(panels.JumpToBlocker(5, true).JumpText == "" && panels.JumpToBlocker(-1, false).JumpText == "", "panels jump out of range is empty");
    }

    private static int IndexOfPath(IReadOnlyList<string> paths, string want)
    {
        for (var i = 0; i < paths.Count; i++) if (paths[i] == want) return i;
        return -1;
    }

    private static string WriteMutatedInventory(OrderCoreSession core, JsonObject sample, string name, Action<JsonObject> mutate)
    {
        var inv = (JsonObject)JsonNode.Parse(sample["build"]!["inventory"]!.ToJsonString())!;
        mutate(inv);
        var path = Path.Combine(core.Home, "inv-" + name + ".json");
        File.WriteAllText(path, inv.ToJsonString());
        return path;
    }

    private static void BlockerJumpFlow(Action<bool, string> check, OrderCoreSession core)
    {
        var bundle = WriteSampleBundle(core, "sample_longform_cost_brief.json", "jump");
        var order = bundle.Order;
        var plan = bundle.Plan;
        var panels = new OrderDetailPanelsViewModel(core.Orders);

        var noModules = WriteMutatedInventory(core, bundle.Sample, "no-modules", inv => inv["modules"] = new JsonArray());
        var noAssets = WriteMutatedInventory(core, bundle.Sample, "no-assets", inv => inv["assets"] = new JsonArray());
        var noGates = WriteMutatedInventory(core, bundle.Sample, "no-gates", inv => inv["gates"] = new JsonArray());
        var minimal = WriteMutatedInventory(core, bundle.Sample, "empty", inv =>
        {
            inv["packs"] = new JsonArray();
            inv["modules"] = new JsonArray();
            inv["assets"] = new JsonArray();
            inv["gates"] = new JsonArray();
            inv["recipes"] = new JsonArray();
        });

        // 干跑列表尚未加载：槽位 blocker 走 path 定位提示
        check(panels.RunCanBuild(order, plan, noModules), "jump canbuild no-modules loads");
        var paths = panels.CanBuild.BlockerPaths;
        var slotIdx = IndexOfPath(paths, "$.plan.slots[0]");
        var moduleIdx = IndexOfPath(paths, "$.plan.modules[0]");
        check(slotIdx >= 0 && moduleIdx >= 0, "jump no-modules blockers include slot and module");
        var slotLabel = panels.JumpToBlocker(slotIdx, false);
        check(!slotLabel.SelectSlot && slotLabel.SlotIndex == -1 && slotLabel.DetailText == panels.CanBuild.BlockerDetailAt(slotIdx)
            && slotLabel.JumpText == "跳到：槽位 plan.slots[0]（Enter 定位）", "jump slot label without jump");
        var slotNoList = panels.JumpToBlocker(slotIdx, true);
        check(!slotNoList.SelectSlot && slotNoList.SlotIndex == -1
            && slotNoList.JumpText == "跳到：槽位 plan.slots[0]（按 path 定位；干跑列表未加载时先点「干跑」）", "jump slot without dryrun list falls back to path");
        var moduleJump = panels.JumpToBlocker(moduleIdx, true);
        check(!moduleJump.SelectSlot && moduleJump.SlotIndex == -1
            && moduleJump.JumpText == "跳到：模块 plan.modules[0]（按 path 定位；干跑列表未加载时先点「干跑」）", "jump module label and fallback");

        // 干跑列表加载后：槽位 blocker 直接选中干跑槽
        check(panels.RunDryRun(order, plan), "jump dryrun loads slots for selection");
        check(panels.DryRun.Slots.Count == 1, "jump dryrun has one slot");
        var slotSelected = panels.JumpToBlocker(slotIdx, true);
        check(slotSelected.SelectSlot && slotSelected.SlotIndex == 0
            && slotSelected.JumpText == "跳到：槽位 plan.slots[0] · 已在干跑槽列表定位（" + panels.DryRun.Slots[0] + "）", "jump slot selects dryrun slot");

        // 资产 / 门 / 输入 / 缺输入 blocker 的定位文案
        check(panels.RunCanBuild(order, plan, noAssets), "jump canbuild no-assets loads");
        var assetIdx = IndexOfPath(panels.CanBuild.BlockerPaths, "$.plan.assets[0]");
        var assetJump = panels.JumpToBlocker(assetIdx, true);
        check(assetIdx >= 0 && !assetJump.SelectSlot && assetJump.SlotIndex == -1
            && assetJump.JumpText == "跳到：资产 plan.assets[0]（按 path 定位；干跑列表未加载时先点「干跑」）", "jump asset label and fallback");

        check(panels.RunCanBuild(order, plan, noGates), "jump canbuild no-gates loads");
        var gateIdx = IndexOfPath(panels.CanBuild.BlockerPaths, "$.order.gates[0]");
        var gateJump = panels.JumpToBlocker(gateIdx, true);
        check(gateIdx >= 0 && !gateJump.SelectSlot && gateJump.JumpText == "跳到：门 order.gates[0]（按 path 定位；干跑列表未加载时先点「干跑」）", "jump gate label and fallback");

        check(panels.RunCanBuild(order, plan, minimal), "jump canbuild empty inventory loads");
        var paths2 = panels.CanBuild.BlockerPaths;
        var recipeIdx = IndexOfPath(paths2, "$.order.recipe");
        var targetsIdx = IndexOfPath(paths2, "$.order.targets");
        if (recipeIdx >= 0)
            check(panels.JumpToBlocker(recipeIdx, false).JumpText == "跳到：相关字段 $.order.recipe（Enter 定位）", "jump recipe fallback label");
        if (targetsIdx >= 0)
            check(panels.JumpToBlocker(targetsIdx, true).JumpText == "跳到：相关字段 $.order.targets（按 path 定位；干跑列表未加载时先点「干跑」）", "jump targets fallback label");

        // 把输入 digest 置空 → $.order.inputs[0] blocker（不依赖 inventory 的 recipes 清单）
        var orderDoc = (JsonObject)JsonNode.Parse(File.ReadAllText(order))!;
        orderDoc["inputs"]![0]!["digest"] = null;
        var nullInputOrder = Path.Combine(core.Home, "orders", "po_jump-null-input.json");
        orderDoc["id"] = "po_jump-null-input";
        File.WriteAllText(nullInputOrder, orderDoc.ToJsonString());
        check(panels.RunCanBuild(nullInputOrder, plan, bundle.Inventory), "jump canbuild null-input order loads");
        var nullInputIdx = IndexOfPath(panels.CanBuild.BlockerPaths, "$.order.inputs[0]");
        check(nullInputIdx >= 0 && !panels.JumpToBlocker(nullInputIdx, false).SelectSlot
            && panels.JumpToBlocker(nullInputIdx, false).JumpText == "跳到：输入 order.inputs[0]（Enter 定位）", "jump null input blocker label");
        var nullInputJump = panels.JumpToBlocker(nullInputIdx, true);
        check(!nullInputJump.SelectSlot && nullInputJump.SlotIndex == -1
            && nullInputJump.JumpText == "跳到：输入 order.inputs[0]（按 path 定位；干跑列表未加载时先点「干跑」）", "jump input label and fallback");
    }
}