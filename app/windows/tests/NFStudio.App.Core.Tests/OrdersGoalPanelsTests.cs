using System.Text.Json.Nodes;
using NFStudio.App.Core.Domain.Orders;

namespace NFStudio.App.Core.Tests;

/// <summary>G-04 补测：从目标倒推面板 / nf:// 地址解析 / 交付形态下拉的真实行为（挂真实 core）。</summary>
internal static class OrdersGoalPanelsTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            NullService(check);
            using var core = OrderCoreSession.TryOpen("goal");
            if (core is null) return;
            GoalFlow(check, core);
            GoalBlockers(check, core);
            GoalEdges(check, core);
            AddressFlow(check, core);
            DeliveryForms(check, core);
        }
        catch (Exception ex)
        {
            check(false, "OrdersGoalPanelsTests crashed: " + ex.Message);
        }
    }

    private static void NullService(Action<bool, string> check)
    {
        var vm = new OrdersGoalPanelViewModel(null);
        check(vm.Orders is null, "goal vm keeps null service");
        vm.Analyze("a.md", "spec.json", "cand.json");
        check(vm.StatusText == "倒推不可用：核心尚未就绪", "goal vm analyze without core");
        vm.Accept(0);
        check(vm.StatusText == "先在需求列表里选一条，再点确认", "goal vm accept without rows");
        vm.Reject(0);
        check(vm.StatusText == "先在需求列表里选一条，再点拒绝", "goal vm reject without rows");
        vm.SaveStatement(0, "x");
        check(vm.StatusText == "先在需求列表里选一条", "goal vm save statement without rows");
        vm.SelectPath(-1);
        check(vm.StatusText == "先在候选路径列表里选一条", "goal vm select path without rows");
        vm.SelectPath(0);
        vm.ConfirmAll();
        vm.Undo();
        vm.SelectRequirement(0);
        check(vm.Build() is null && !vm.CanBuild && !vm.CanUndo, "goal vm build/undo without core are inert");
        check(vm.RequirementItems.Count == 0 && vm.InputItems.Count == 0 && vm.PathItems.Count == 0
            && vm.RequirementDetailText == "" && vm.StatementEditText == "" && vm.ResultText == "", "goal vm empty props without core");

        var addr = new OrdersAddressViewModel(null);
        check(addr.Orders is null && addr.Resolve("nf://order/po_x") is null, "address vm without core returns null");
        check(addr.StatusText == "地址解析不可用：核心尚未就绪", "address vm without core status");
        check(OrdersPageQueries.DeliveryFormIds(null).Count == 0, "delivery form ids null service is empty");
    }

    private static string Fixture(OrderCoreSession core, string name) =>
        Path.Combine(core.RepoRoot, "app", "fixtures", "goal", name);

    private static void GoalFlow(Action<bool, string> check, OrderCoreSession core)
    {
        var sample = Fixture(core, "sample.md");
        var spec = Fixture(core, "spec.json");
        var cands = Fixture(core, "candidates.json");

        var vm = new OrdersGoalPanelViewModel(core.Orders);
        check(ReferenceEquals(vm.Orders, core.Orders), "goal vm exposes its service");

        // 失败：路径不存在 / 空输入（null 路径被 Trim 成空串）
        vm.Analyze(Path.Combine(core.Home, "no-such-sample.md"), spec, "");
        check(vm.StatusText.StartsWith("分析被拒：NF-E-004 · 样张文件不存在", StringComparison.Ordinal), "goal analyze missing sample rejected");
        vm.Analyze("", "", "");
        check(vm.StatusText.StartsWith("分析被拒：NF-GOAL-002", StringComparison.Ordinal), "goal analyze empty inputs rejected");
        vm.Analyze(null, null, null);
        check(vm.StatusText.StartsWith("分析被拒：NF-GOAL-002", StringComparison.Ordinal), "goal analyze null inputs rejected");
        check(vm.Build() is null && vm.ResultText == "", "goal build before proposal is inert");

        // 分析成功：默认全部 proposed，九条需求 + 两个输入 + 两条候选路径
        vm.Analyze("  " + sample + "  ", spec, cands);
        check(vm.StatusText == "分析完成：proposal 已生成（全部 proposed，未确认 → 还不能建单）", "goal analyze success status");
        check(vm.DigestText.StartsWith("proposal_digest: ", StringComparison.Ordinal) && vm.DigestText.Length > 60, "goal digest text");
        check(vm.RequirementItems.Count == 9 && vm.RequirementItems[0].StartsWith("req:1 · [proposed/", StringComparison.Ordinal), "goal requirement items proposed");
        check(vm.SummaryText.Contains("requirements 9（confirmed 0 / proposed 9 / rejected 0 / unknown 0）", StringComparison.Ordinal)
            && vm.SummaryText.Contains("gaps 1", StringComparison.Ordinal)
            && vm.SummaryText.Contains("inputs_needed 2", StringComparison.Ordinal)
            && vm.SummaryText.Contains("candidate_paths 2", StringComparison.Ordinal), "goal proposal summary counts");
        check(vm.InputItems.Count == 2 && vm.InputItems[0].StartsWith("[必填] SLT-01", StringComparison.Ordinal)
            && vm.InputItems[1].StartsWith("[可选] SLT-02", StringComparison.Ordinal), "goal input items required/optional");
        check(vm.InputItems[0].Contains("digest=null", StringComparison.Ordinal) && vm.InputItems[0].Contains("为什么：", StringComparison.Ordinal), "goal input item null digest and why");
        check(vm.PathItems.Count == 2
            && vm.PathItems[0].StartsWith("recipe:rcp-longform@1.2.0 fit=high · ", StringComparison.Ordinal)
            && vm.PathItems[0].EndsWith("缺：[]", StringComparison.Ordinal), "goal path items unselected with version");
        check(vm.PathItems[1].StartsWith("recipe:rcp-cards@1.0.0 fit=low · ", StringComparison.Ordinal), "goal second path low fit");
        check(!vm.CanBuild && !vm.CanUndo, "goal fresh proposal cannot build and has no undo");
        check(vm.BuildHintText.StartsWith("还不能建单：9 条 requirement 还是 proposed/unknown", StringComparison.Ordinal), "goal build hint lists remaining requirements");

        // 选中需求行 / 越界选择不改状态
        vm.SelectRequirement(0);
        var detail = vm.RequirementDetailText;
        check(detail.StartsWith("需求 req:1 [proposed / ", StringComparison.Ordinal) && detail.Contains("path: $", StringComparison.Ordinal) && detail.Contains("evidence: [", StringComparison.Ordinal), "goal requirement detail");
        check(vm.StatementEditText.Length > 0, "goal requirement statement prefills edit box");
        vm.SelectRequirement(-1);
        vm.SelectRequirement(999);
        check(vm.RequirementDetailText == detail, "goal select out-of-range keeps detail");

        // Accept / Undo / Reject
        vm.Accept(-1);
        check(vm.StatusText == "先在需求列表里选一条，再点确认", "goal accept out-of-range hint");
        vm.Accept(999);
        check(vm.StatusText == "先在需求列表里选一条，再点确认", "goal accept high out-of-range hint");
        vm.Accept(0);
        check(vm.StatusText == "已确认 req:1", "goal accept status");
        check(vm.RequirementItems[0].Contains("[confirmed/", StringComparison.Ordinal), "goal accept marks confirmed");
        check(vm.SummaryText.Contains("confirmed 1 / proposed 8 / rejected 0 / unknown 0", StringComparison.Ordinal), "goal accept summary");
        check(vm.CanUndo && !vm.CanBuild, "goal accept enables undo only");
        vm.Undo();
        check(vm.StatusText == "已撤销上一步（proposal_digest 回到上一版）", "goal undo status");
        check(vm.RequirementItems[0].Contains("[proposed/", StringComparison.Ordinal) && !vm.CanUndo, "goal undo restores proposed");
        vm.Undo();
        check(vm.StatusText == "已撤销上一步（proposal_digest 回到上一版）", "goal undo with empty history is inert");

        vm.Reject(1);
        check(vm.StatusText == "已拒绝 req:2" && vm.RequirementItems[1].Contains("[rejected/", StringComparison.Ordinal), "goal reject marks rejected");
        check(vm.SummaryText.Contains("rejected 1", StringComparison.Ordinal) && vm.CanUndo, "goal reject summary and undo");

        // statement 编辑守卫 + 真实改写
        vm.SaveStatement(999, "x");
        check(vm.StatusText == "先在需求列表里选一条", "goal save statement out-of-range hint");
        vm.SaveStatement(0, "   ");
        check(vm.StatusText == "statement 不能为空", "goal save statement empty rejected");
        vm.SaveStatement(0, null);
        check(vm.StatusText == "statement 不能为空", "goal save statement null rejected");
        vm.SaveStatement(0, "  改写后的需求语句  ");
        check(vm.StatusText == "已改写 req:1 的 statement", "goal save statement status");
        check(vm.RequirementItems[0].Contains("改写后的需求语句", StringComparison.Ordinal), "goal save statement trimmed and rendered");
        vm.SaveStatement(-1, "x");
        check(vm.StatusText == "先在需求列表里选一条", "goal save statement negative index hint");

        // 候选路径：越界被 core 拒；合法选中带 ● 标记
        vm.SelectPath(-1);
        check(vm.StatusText == "先在候选路径列表里选一条", "goal select path negative hint");
        vm.SelectPath(0);
        check(vm.StatusText == "已选中候选路径 #0" && vm.PathItems[0].StartsWith("● recipe:rcp-longform@1.2.0", StringComparison.Ordinal), "goal select path marks selected");
        vm.SelectPath(99);
        check(vm.StatusText.StartsWith("编辑被拒：NF-GOAL-006 · ", StringComparison.Ordinal), "goal select path out-of-range rejected by core");
        check(vm.PathItems[0].StartsWith("● ", StringComparison.Ordinal), "goal rejected edit keeps prior selection");

        // 确认全部 → 可建单
        vm.ConfirmAll();
        check(vm.StatusText == "已确认全部有证据的 requirement", "goal confirm all status");
        check(vm.SummaryText.Contains("confirmed 8 / proposed 0 / rejected 1 / unknown 0", StringComparison.Ordinal), "goal confirm all summary");
        check(vm.CanBuild && vm.BuildHintText == "可以建单：会生成 nf-production-order/1 draft（不 release、不 run）。", "goal confirm all opens build gate");
        var path = vm.Build();
        check(path is not null && File.Exists(path), "goal build writes a draft order");
        check(vm.ResultText.StartsWith("已建 draft 生产单（state=draft，未 release / 未 run）", StringComparison.Ordinal)
            && vm.ResultText.Contains("proposal_digest=", StringComparison.Ordinal)
            && vm.ResultText.Contains("path=" + path, StringComparison.Ordinal), "goal build result text");
        var made = JsonNode.Parse(File.ReadAllText(path!)) as JsonObject;
        check(made?["schema"]?.GetValue<string>() == "nf-production-order/1" && made?["state"]?.GetValue<string>() == "draft"
            && made?["recipe"]?["id"]?.GetValue<string>() == "rcp-longform", "goal build writes selected recipe into draft");

        // 重新分析清空历史
        vm.Analyze(sample, spec, cands);
        check(vm.StatusText.StartsWith("分析完成：", StringComparison.Ordinal) && !vm.CanUndo && !vm.CanBuild, "goal re-analyze resets history");

        // 未确认就建单：core NF-GOAL-005
        var fresh = new OrdersGoalPanelViewModel(core.Orders);
        fresh.Analyze(sample, spec, cands);
        check(fresh.Build() is null && fresh.ResultText.StartsWith("建单被拒：NF-GOAL-005 · ", StringComparison.Ordinal), "goal build before confirm rejected");
    }

    private static void GoalBlockers(Action<bool, string> check, OrderCoreSession core)
    {
        var sample = Fixture(core, "sample.md");
        var spec = Fixture(core, "spec.json");

        // conflict：标题与 spec 不一致 → blocker 阻断；即使 confirm_all 也不能建单
        var conflict = Path.Combine(core.Home, "conflict.md");
        File.WriteAllText(conflict, "# 完全不同的标题\n\n……\n\n# 功能清单\n\n……\n");
        var vmc = new OrdersGoalPanelViewModel(core.Orders);
        vmc.Analyze(conflict, spec, "");
        check(vmc.StatusText.StartsWith("分析完成：", StringComparison.Ordinal) && !vmc.CanBuild, "goal conflict proposal still renders");
        check(vmc.BuildHintText.StartsWith("还不能建单：有未解决的 gap —— gap:", StringComparison.Ordinal)
            && vmc.BuildHintText.Contains(" [conflict] ", StringComparison.Ordinal), "goal conflict blocks build with gap hint");
        check(vmc.SummaryText.Contains("confirmed 0 / proposed ", StringComparison.Ordinal), "goal conflict summary rendered");
        vmc.ConfirmAll();
        check(!vmc.CanBuild && vmc.BuildHintText.Contains(" [conflict] ", StringComparison.Ordinal), "goal conflict survives confirm all");
        check(vmc.Build() is null && vmc.ResultText.StartsWith("建单被拒：NF-GOAL-007 · ", StringComparison.Ordinal), "goal conflict build rejected by core");
        check(vmc.CanUndo, "goal conflict confirm records undo history");

        // ambiguous：重复一级标题
        var ambiguous = Path.Combine(core.Home, "ambiguous.md");
        File.WriteAllText(ambiguous, "# 同名\n\n甲\n\n# 同名\n\n乙\n");
        var vma = new OrdersGoalPanelViewModel(core.Orders);
        vma.Analyze(ambiguous, "", "");
        check(vma.BuildHintText.Contains(" [ambiguous] ", StringComparison.Ordinal) && !vma.CanBuild, "goal ambiguous sample blocks build");
        check(vma.InputItems.Count == 0 && vma.PathItems.Count == 0, "goal sample-only proposal has no inputs or paths");

        // malformed：样张没有任何标题
        var malformed = Path.Combine(core.Home, "malformed.md");
        File.WriteAllText(malformed, "只有正文，没有任何 Markdown 标题");
        var vmm = new OrdersGoalPanelViewModel(core.Orders);
        vmm.Analyze(malformed, spec, "");
        check(vmm.BuildHintText.Contains(" [malformed] ", StringComparison.Ordinal) && !vmm.CanBuild, "goal malformed sample blocks build");

        // 只有 missing_input gap（不阻断建单）的提示：still proposed
        var vms = new OrdersGoalPanelViewModel(core.Orders);
        vms.Analyze(sample, "", "");
        check(vms.SummaryText.Contains("requirements ", StringComparison.Ordinal) && vms.SummaryText.Contains("gaps ", StringComparison.Ordinal), "goal sample-only summary");
        check(vms.BuildHintText.StartsWith("还不能建单：", StringComparison.Ordinal)
            && vms.BuildHintText.Contains("条 requirement 还是 proposed/unknown", StringComparison.Ordinal), "goal sample-only build hint");

        // 全部 reject → remaining==0 但没有 confirmed → 不能建单
        var allRejected = new OrdersGoalPanelViewModel(core.Orders);
        allRejected.Analyze(sample, spec, "");
        for (var i = 0; i < allRejected.RequirementItems.Count; i++) allRejected.Reject(i);
        check(allRejected.SummaryText.Contains("confirmed 0 / proposed 0 / rejected 9", StringComparison.Ordinal), "goal reject all summary");
        check(!allRejected.CanBuild && allRejected.BuildHintText == "还不能建单：没有 confirmed 的 requirement。", "goal all rejected build hint");
        check(allRejected.Build() is null && allRejected.ResultText.StartsWith("建单被拒：", StringComparison.Ordinal), "goal all rejected build stays rejected");
    }

    private static void GoalEdges(Action<bool, string> check, OrderCoreSession core)
    {
        var sample = Fixture(core, "sample.md");
        var spec = Fixture(core, "spec.json");

        // 候选路径没有 version → 路径文案不拼 @version
        var arr = JsonNode.Parse(File.ReadAllText(Fixture(core, "candidates.json"))) as JsonArray;
        var first = arr![0] as JsonObject;
        first!.Remove("version");
        var noVersion = Path.Combine(core.Home, "candidates-no-version.json");
        File.WriteAllText(noVersion, arr.ToJsonString());
        var vm = new OrdersGoalPanelViewModel(core.Orders);
        vm.Analyze(sample, spec, noVersion);
        check(vm.StatusText.StartsWith("分析完成：", StringComparison.Ordinal), "goal candidate without version accepted");
        check(vm.PathItems.Count == 2 && vm.PathItems[0].StartsWith("recipe:rcp-longform fit=high · ", StringComparison.Ordinal)
            && vm.PathItems[1].StartsWith("recipe:rcp-cards@1.0.0 ", StringComparison.Ordinal), "goal candidate without version omits @version");

        // 坏 candidates / 坏 spec JSON 由 core 拒绝
        var badCandidates = Path.Combine(core.Home, "candidates-bad.json");
        File.WriteAllText(badCandidates, "{not-json");
        vm.Analyze(sample, spec, badCandidates);
        check(vm.StatusText.StartsWith("分析被拒：NF-GOAL-001 · 候选路径不是合法 JSON", StringComparison.Ordinal), "goal bad candidates JSON rejected");
        var badSpec = Path.Combine(core.Home, "spec-bad.json");
        File.WriteAllText(badSpec, "{not-json");
        vm.Analyze(sample, badSpec, "");
        check(vm.StatusText.StartsWith("分析被拒：NF-GOAL-001 · spec 不是合法 JSON", StringComparison.Ordinal), "goal bad spec JSON rejected");
        vm.Analyze(sample, Path.Combine(core.Home, "no-such-spec.json"), "");
        check(vm.StatusText.StartsWith("分析被拒：NF-E-004 · spec 文件不存在", StringComparison.Ordinal), "goal missing spec rejected");
        vm.Analyze("", spec, "");
        check(vm.StatusText.StartsWith("分析完成：", StringComparison.Ordinal) && vm.RequirementItems.Count > 0, "goal spec-only analyze succeeds");
        vm.Analyze(sample, "", "");
        check(vm.StatusText.StartsWith("分析完成：", StringComparison.Ordinal), "goal sample-only analyze succeeds");
        vm.Accept(0);
        check(vm.RequirementItems[0].Contains("[confirmed/", StringComparison.Ordinal), "goal sample-only accept confirms observed requirement");
    }

    private static void AddressFlow(Action<bool, string> check, OrderCoreSession core)
    {
        // 先用真实 goal 流程建一张单
        var vm = new OrdersGoalPanelViewModel(core.Orders);
        vm.Analyze(Fixture(core, "sample.md"), Fixture(core, "spec.json"), "");
        vm.ConfirmAll();
        var path = vm.Build();
        check(path is not null, "address flow built a draft order");
        var orderId = Path.GetFileNameWithoutExtension(path!);

        var addr = new OrdersAddressViewModel(core.Orders);
        check(ReferenceEquals(addr.Orders, core.Orders), "address vm exposes its service");
        check(addr.Resolve(null) is null && addr.StatusText == "先在地址框里粘贴 nf:// 地址", "address null input hint");
        check(addr.Resolve("   ") is null && addr.StatusText == "先在地址框里粘贴 nf:// 地址", "address blank input hint");
        check(addr.Resolve("  nf://order/" + orderId + "  ") == Path.Combine(core.Orders.Root, orderId + ".json"), "address resolves order path");
        check(addr.StatusText == "resolved nf://order/" + orderId + " → 打开 " + orderId, "address resolved status");

        check(addr.Resolve("nf://no/such") is null, "address invalid returns null");
        check(addr.StatusText.Contains("invalid NF-ADDR-001", StringComparison.Ordinal) && addr.StatusText.Contains("修复：", StringComparison.Ordinal), "address invalid status");
        check(addr.Resolve("nf://order/po_missing-demo") is null && addr.StatusText.Contains("missing NF-ADDR-002", StringComparison.Ordinal), "address missing order status");
        check(addr.Resolve("nf://order/" + orderId + "@9") is null && addr.StatusText.Contains("NF-ADDR-003", StringComparison.Ordinal), "address bad pin status");

        // 非 order kind 解析成功也走 else 文案（带 fix）
        var dataRoot = core.Home;
        File.WriteAllText(Path.Combine(dataRoot, "address-store.json"),
            "{\"modules\":[{\"id\":\"mod-demo\",\"version\":\"1.0.0\",\"digest\":\"" + new string('a', 64) + "\"}],"
            + "\"assets\":[{\"id\":\"as_demo\",\"digest\":\"" + new string('b', 64) + "\"}]}");
        check(addr.Resolve("nf://module/mod-demo@1.0.0") is null, "address module resolved is not an order path");
        check(addr.StatusText.StartsWith("resolved  ·  · 修复：", StringComparison.Ordinal), "address module status keeps state");
        check(addr.Resolve("nf://asset/as_demo") is null && addr.StatusText.StartsWith("resolved  ·  · 修复：", StringComparison.Ordinal), "address asset status");

        // alias → moved + successor 文案
        File.WriteAllText(Path.Combine(dataRoot, "address-aliases.json"),
            "[{\"from\":\"nf://order/po_legacy-demo\",\"to\":\"nf://order/" + orderId + "\",\"reason\":\"moved\",\"at\":\"2026-12-26T00:00:00Z\",\"by\":\"test\"}]");
        check(addr.Resolve("nf://order/po_legacy-demo") is null, "address alias is moved not resolved");
        check(addr.StatusText.StartsWith("moved NF-ADDR-007", StringComparison.Ordinal)
            && addr.StatusText.Contains("successor: nf://order/" + orderId, StringComparison.Ordinal), "address alias reports successor");
    }

    private static void DeliveryForms(Action<bool, string> check, OrderCoreSession core)
    {
        var forms = new DeliveryFormService(core.Client, core.Home);
        var ids = OrdersPageQueries.DeliveryFormIds(forms);
        check(ids.Count >= 3 && ids.Contains("longform"), "delivery form ids come from core form-list");
        check(ids.All(id => id.Length > 0), "delivery form ids are non-empty");
    }
}

/// <summary>真实 core 进程内会话：加载 nf_app_core.dll，建隔离 home，退出时释放。</summary>
internal sealed class OrderCoreSession : IDisposable
{
    private readonly NFStudio.CoreClient.CoreClient _client;

    private OrderCoreSession(NFStudio.CoreClient.CoreClient client, ProductionOrderService orders, string home, string repoRoot)
    {
        _client = client;
        Orders = orders;
        Home = home;
        RepoRoot = repoRoot;
    }

    public NFStudio.CoreClient.CoreClient Client => _client;
    public ProductionOrderService Orders { get; }
    public string Home { get; }
    public string RepoRoot { get; }

    public static OrderCoreSession? TryOpen(string label)
    {
        var root = FindRepoRoot();
        if (root is null) return null;
        var dll = Environment.GetEnvironmentVariable("NF_CORE_DLL");
        if (string.IsNullOrWhiteSpace(dll) || !File.Exists(dll))
        {
            dll = Path.Combine(root, "app", "core", "target", "release", "nf_app_core.dll");
            if (!File.Exists(dll)) dll = Path.Combine(root, "app", "core", "target", "debug", "nf_app_core.dll");
        }
        if (string.IsNullOrWhiteSpace(dll) || !File.Exists(dll)) return null;
        NFStudio.CoreClient.CoreClient? client = null;
        try
        {
            client = NFStudio.CoreClient.CoreClient.Load(dll);
            var home = Path.Combine(AppContext.BaseDirectory, "order-panels-" + label + "-" + Guid.NewGuid().ToString("N"));
            Directory.CreateDirectory(home);
            return new OrderCoreSession(client, new ProductionOrderService(client, home), home, root);
        }
        catch
        {
            try { client?.Dispose(); } catch { }
            return null;
        }
    }

    private static string? FindRepoRoot()
    {
        foreach (var start in new[] { AppContext.BaseDirectory, Directory.GetCurrentDirectory() })
        {
            var dir = start;
            for (var i = 0; i < 10 && !string.IsNullOrEmpty(dir); i++)
            {
                if (File.Exists(Path.Combine(dir, "app", "fixtures", "goal", "spec.json"))) return dir;
                dir = Path.GetDirectoryName(dir.TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar));
            }
        }
        return null;
    }

    public void Dispose()
    {
        try { _client.Dispose(); } catch { }
        try { if (Directory.Exists(Home)) Directory.Delete(Home, true); } catch { }
    }
}