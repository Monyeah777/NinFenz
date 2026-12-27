using System.Text.Json.Nodes;
using NFStudio.App.Core.Domain.Orders;
using NFStudio.App.Core.Domain.Ui;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>A-03 绑定收口：UiSurface / OrderDetailSurfaces 的展示映射 + OrderDetailActions 的页面动作（假 host 驱动，无 XAML）。</summary>
internal static class OrderDetailBindingTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            SurfaceMechanics(check);
            DetailSurface(check);
            DryRunAndCanBuild(check);
            ExplainAndRepro(check);
            LockAndParam(check);
            ActionsDriveVms(check);
        }
        catch (Exception ex) { check(false, "OrderDetailBindingTests crashed: " + ex.Message); }
    }

    private sealed class FakeHost : IOrderDetailHost
    {
        public Dictionary<string, string> Texts { get; } = new();
        public HashSet<string> Checks { get; } = new();
        public Dictionary<string, int> Selected { get; } = new();
        public List<UiSurface> Applied { get; } = new();
        public List<string> Focused { get; } = new();
        public List<string> Navigations { get; } = new();
        public string Text(string control) => Texts.TryGetValue(control, out var value) ? value : "";
        public bool Checked(string control) => Checks.Contains(control);
        public int SelectedIndex(string control) => Selected.TryGetValue(control, out var value) ? value : -1;
        public void Apply(UiSurface surface) => Applied.Add(surface);
        public void FocusControl(string control) => Focused.Add(control);
        public void NavigateReflow(string orderId) => Navigations.Add(orderId);
    }

    private static JsonObject Json(string text) => JsonNode.Parse(text) as JsonObject ?? throw new InvalidOperationException("bad test json");
    private static CoreResponse Ok(string json) => new(true, 0, Json(json), null);

    private static string? LastText(FakeHost host, string control)
    {
        for (var i = host.Applied.Count - 1; i >= 0; i--)
            if (host.Applied[i].TextOf(control) is { } text) return text;
        return null;
    }

    private static IReadOnlyList<string>? LastItems(FakeHost host, string control)
    {
        for (var i = host.Applied.Count - 1; i >= 0; i--)
            if (host.Applied[i].ItemsOf(control) is { } items) return items;
        return null;
    }

    private static bool? LastShown(FakeHost host, string control)
    {
        for (var i = host.Applied.Count - 1; i >= 0; i--)
            if (host.Applied[i].ShownOf(control) is { } shown) return shown;
        return null;
    }

    private static int? LastSelected(FakeHost host, string control)
    {
        for (var i = host.Applied.Count - 1; i >= 0; i--)
            if (host.Applied[i].SelectedOf(control) is { } index) return index;
        return null;
    }

    private static void SurfaceMechanics(Action<bool, string> check)
    {
        var surface = new UiSurface().Text("a", null).Text("a", "1").List("l", null).Show("v", true).Enable("e", false).Select("s", 2);
        check(surface.TextOf("a") == "1" && surface.TextOf("missing") is null, "surface text last-wins and missing is null");
        check(surface.ItemsOf("l") is { Count: 0 } && surface.ShownOf("v") == true && surface.EnabledOf("e") == false && surface.SelectedOf("s") == 2, "surface list/show/enable/select bindings");
    }

    private static OrderDetailView ReleasedView() => OrderDetailView.From(OrderTestData.View("released", o =>
    {
        o["release_digest"] = new string('d', 64);
        o["inputs"] = new JsonArray { new JsonObject { ["slot"] = "s1", ["uri"] = "file:///a.md", ["digest"] = new string('a', 64), ["kind"] = "file" } };
        o["recipe"] = new JsonObject { ["id"] = "rc_1", ["version"] = "1.0.0", ["digest"] = new string('b', 64) };
        o["targets"] = new JsonArray { new JsonObject { ["form"] = "longform", ["format"] = "docx", ["profile"] = "default", ["required"] = true } };
        o["gates"] = new JsonArray { new JsonObject { ["id"] = "preflight", ["mode"] = "block" } };
    }), "/data/orders/po_test-0001.json", new string('e', 64), "abc");

    private static void DetailSurface(Action<bool, string> check)
    {
        var view = ReleasedView();
        var vm = new OrderDetailViewModel(new FakeOrdersService { DetailResult = OrderDetailResult.Success(view) });
        vm.Load("/data/orders/po_test-0001.json");
        var surface = OrderDetailSurfaces.Detail(vm);
        check(surface.TextOf("TitleText") == vm.TitleText && surface.TextOf("StatusText") == vm.StatusLineText && surface.TextOf("MetaText") == vm.MetaText, "detail surface title/status/meta");
        check(surface.TextOf("NextActionText") == vm.NextActionText && surface.TextOf("LastErrorText") == vm.LastErrorText && surface.TextOf("DigestText") == vm.DigestText, "detail surface next/error/digest");
        check(surface.TextOf("AddressText") == vm.AddressText && surface.TextOf("RecipeText") == vm.RecipeText, "detail surface address/recipe");
        check(surface.ItemsOf("InputsList")!.SequenceEqual(vm.InputItems) && surface.ItemsOf("TargetsList")!.SequenceEqual(vm.TargetItems)
            && surface.ItemsOf("GatesList")!.SequenceEqual(vm.GateItems) && surface.ItemsOf("RunsList")!.SequenceEqual(vm.RunItems)
            && surface.ItemsOf("HistoryList")!.SequenceEqual(vm.HistoryItems), "detail surface lists match vm");
        var cleared = OrderDetailSurfaces.DetailCleared();
        check(cleared.ItemsOf("InputsList") is { Count: 0 } && cleared.ItemsOf("HistoryList") is { Count: 0 } && cleared.TextOf("RecipeText") == ""
            && cleared.TextOf("TitleText") is null, "detail cleared surface clears lists and recipe only");
        var failed = new OrderDetailViewModel(new FakeOrdersService());
        failed.Load("/data/orders/missing.json");
        var empty = OrderDetailSurfaces.Detail(failed);
        check(empty.TextOf("TitleText") == "" && empty.ItemsOf("HistoryList") is { Count: 0 }, "detail surface on error vm is empty");
    }

    private const string DryRunJson = """
    {"verdict":"blocked","blocking":[{"code":"NF-DRY-001","path":"$.slots[0]","message":"缺","fix":"补"}],"warnings":[],"order_ref":{"order_id":"po_test-0001","revision":2},"dry_run_digest":"abc","plan_digest":"def","summary":{"steps_total":1,"would_run":0,"would_gate":1,"slots_total":1,"slots_bound":0,"slots_missing":1},"slots":[{"slot":"s1","status":"missing","reason":"没有绑定","source":null,"candidates":["a"],"producers":["p1"]}],"steps":[{"id":"st1","decision":"would_gate","executor":"e","gate":{"prompt":"确认","block_on":"x"},"would_artifact_digest":"0123456789abcdef"}]}
    """;

    private const string CanBuildJson = """
    {"verdict":"cannot_build","order_ref":{"order_id":"po_test-0001","revision":1},"can_build_digest":"cb","plan_digest":"pd","inventory_digest":"inv","summary":{"requirements_total":1,"met":0,"unmet":1,"unknown":0,"blockers":1},"search":{"nodes":3,"limit":100,"hit_limit":false,"exhausted":true},"requirements":[{"id":"r1","status":"unmet","path":"$.plan.slots[0]","evidence":{"producer":"p1","detail":"d"}}],"blockers":[{"id":"b1","kind":"missing","path":"$.plan.slots[0]","message":"缺输入","reason":"未绑定","reason_code":"R1","fix_options":[{"action":"bind","target":"s1","why":"补上"}],"fix_note":"先补","requirements":["r1"]}]}
    """;

    private static void DryRunAndCanBuild(Action<bool, string> check)
    {
        var fake = new FakeOrdersService { DryRunResult = Ok(DryRunJson), CanBuildResult = Ok(CanBuildJson) };
        var panels = new OrderDetailPanelsViewModel(fake);
        check(panels.RunDryRun("/mem/order.json", "plan.json"), "dryrun binding fixture runs");
        var dry = OrderDetailSurfaces.DryRun(panels.DryRun);
        check(dry.TextOf("DryRunDigestText") == panels.DryRun.DigestText && dry.TextOf("DryRunSummaryText") == panels.DryRun.SummaryText, "dryrun surface texts");
        check(dry.ItemsOf("DryRunSlotsList")!.SequenceEqual(panels.DryRun.Slots) && dry.ItemsOf("DryRunStepsList")!.SequenceEqual(panels.DryRun.Steps)
            && dry.ItemsOf("DryRunIssuesList")!.SequenceEqual(panels.DryRun.Issues), "dryrun surface lists");
        check(OrderDetailSurfaces.DryRunStatus(panels.DryRun).TextOf("DryRunStatusText") == panels.DryRun.StatusText, "dryrun status surface");
        check(OrderDetailSurfaces.DryRunSlotDetail(panels.DryRun, 0).TextOf("DryRunSlotDetailText") == panels.DryRun.SlotDetails[0], "dryrun slot detail surface");
        check(OrderDetailSurfaces.DryRunSlotDetail(panels.DryRun, 99).TextOf("DryRunSlotDetailText") == "", "dryrun slot detail out of range empty");
        check(panels.RunCanBuild("/mem/order.json", "plan.json", "inv.json"), "canbuild binding fixture runs");
        var cb = OrderDetailSurfaces.CanBuild(panels.CanBuild);
        check(cb.TextOf("CanBuildDigestText") == panels.CanBuild.DigestText && cb.TextOf("CanBuildSummaryText") == panels.CanBuild.SummaryText
            && cb.TextOf("CanBuildBlockerDetailText") == "" && cb.TextOf("CanBuildJumpText") == "", "canbuild surface texts");
        check(cb.ItemsOf("CanBuildRequirementsList")!.SequenceEqual(panels.CanBuild.RequirementItems) && cb.ItemsOf("CanBuildBlockersList")!.SequenceEqual(panels.CanBuild.BlockerItems), "canbuild surface lists");
        check(OrderDetailSurfaces.CanBuildVerdict(panels.CanBuild).TextOf("CanBuildVerdictText") == panels.CanBuild.VerdictText, "canbuild verdict surface");
        var jump = panels.JumpToBlocker(0, true);
        check(jump.SelectSlot && jump.SlotIndex == 0, "blocker jump selects loaded dryrun slot");
        var js = OrderDetailSurfaces.BlockerJump(jump, panels.DryRun);
        check(js.TextOf("CanBuildBlockerDetailText") == jump.DetailText && js.TextOf("CanBuildJumpText") == jump.JumpText, "blocker jump surface texts");
        check(js.SelectedOf("DryRunSlotsList") == 0 && js.TextOf("DryRunSlotDetailText") == panels.DryRun.SlotDetails[0], "blocker jump surface selects slot and detail");
        panels.ToggleCanBuild();
        var toggle = OrderDetailSurfaces.CanBuildToggle(panels);
        check(toggle.ShownOf("CanBuildPanel") == true && toggle.TextOf("CanBuildToggleButton") == panels.CanBuildToggleText, "canbuild toggle surface");
        panels.ToggleCanBuild();
        check(OrderDetailSurfaces.CanBuildToggle(panels).ShownOf("CanBuildPanel") == false, "canbuild toggle collapsed again");
    }

    private const string ExplainListJson = """
    {"total":1,"explained":1,"unexplained":[],"provenance_digest":"0123456789abcdef","fragments":[{"fragment_id":"f1","slot":"s1","generated_by":"tpl","start":0,"end":5,"text_digest":"abc"}]}
    """;

    private const string ExplainCardJson = """
    {"fragment_id":"f1","slots":[{"slot":"s1"}],"module":{"id":"m1","version":"1.0.0","digest":"0123456789abcdef"},"assets":[{"key":"k1"}],"variables":[{"name":"v1"}],"transforms":[{"step":"s","executor":"e"}],"gate":{"step":"g","prompt":"确认","block_on":"x"},"anchor":{"quote":"q"},"provenance_digest":"p1","links":[{"kind":"doc","doc":"d1","ref":"r1","id":"i1"}]}
    """;

    private const string ReproVerifyJson = """
    {"ok":true,"bundle_id":"b1","repro_digest":"rd","state":"complete","bag_valid":true,"crate_valid":true,"bundle_valid":true,"outputs":[{"path":"o1","state":"matched","compare_rule":"exact"}],"missing":[],"divergences":[]}
    """;

    private const string ReproExportJson = """
    {"ok":true,"bundle_id":"b1","repro_digest":"rd","state":"complete","bundle_dir":"/tmp/b","outputs":[{"path":"o1"}],"missing":[],"divergences":[]}
    """;

    private const string ReproRebuildJson = """
    {"ok":false,"bundle_id":"b1","repro_digest":"rd","state":"incomplete","summary":{"matched":0,"differs":1,"missing":0,"extra":0},"run_dir":"runs/x","outputs":[{"path":"o1","state":"differs","rule":"exact","expected_sha256":"e","actual_sha256":"a"}],"missing":[],"divergences":[]}
    """;

    private static void ExplainAndRepro(Action<bool, string> check)
    {
        var fake = new FakeOrdersService
        {
            ExplainHandler = (path, fragmentId) => fragmentId is null ? Ok(ExplainListJson) : Ok(ExplainCardJson),
            ReproResult = Ok(ReproVerifyJson),
        };
        var panels = new OrderDetailPanelsViewModel(fake);
        check(panels.LoadExplain("/mem/order.json") && fake.ExplainCalls == 1, "explain fixture loads");
        var explain = OrderDetailSurfaces.Explain(panels.Explain);
        check(explain.TextOf("ExplainCardText") == "" && explain.ItemsOf("ExplainFragmentsList")!.SequenceEqual(panels.Explain.FragmentItems), "explain surface fragments");
        check(OrderDetailSurfaces.ExplainStatus(panels.Explain).TextOf("ExplainStatusText") == panels.Explain.StatusText, "explain status surface");
        check(panels.ShowExplainCard("/mem/order.json", 0) == OrderCardApply.Full, "explain card fixture loads");
        var full = OrderDetailSurfaces.ExplainCard(panels.Explain, OrderCardApply.Full);
        check(full.TextOf("ExplainCardText") == panels.Explain.CardText && full.TextOf("ExplainJumpText") == "" && full.ItemsOf("ExplainLinksList")!.SequenceEqual(panels.Explain.LinkItems), "explain full card surface");
        var textOnly = OrderDetailSurfaces.ExplainCard(panels.Explain, OrderCardApply.TextOnly);
        check(textOnly.TextOf("ExplainCardText") == panels.Explain.CardText && textOnly.TextOf("ExplainJumpText") is null && textOnly.ItemsOf("ExplainLinksList") is null, "explain text-only card surface");
        var jumpText = panels.Explain.LinkJumpTextAt(0);
        check(jumpText is not null && OrderDetailSurfaces.ExplainJump(jumpText).TextOf("ExplainJumpText") == jumpText, "explain jump surface");
        check(OrderDetailSurfaces.ExplainJump(null).TextOf("ExplainJumpText") == "", "explain null jump becomes empty");
        panels.Repro.Verify("dir");
        var repro = OrderDetailSurfaces.Repro(panels.Repro);
        check(repro.TextOf("ReproStatusText") == panels.Repro.StatusText && repro.TextOf("ReproDigestText") == panels.Repro.DigestText, "repro surface texts");
        check(repro.ItemsOf("ReproOutputsList")!.SequenceEqual(panels.Repro.OutputItems) && repro.ItemsOf("ReproMissingList")!.SequenceEqual(panels.Repro.MissingItems)
            && repro.ItemsOf("ReproDivergenceList")!.SequenceEqual(panels.Repro.DivergenceItems), "repro surface lists");
        var reproCleared = OrderDetailSurfaces.ReproCleared();
        check(reproCleared.TextOf("ReproStatusText") == "" && reproCleared.TextOf("ReproDigestText") == "" && reproCleared.ItemsOf("ReproOutputsList") is { Count: 0 }
            && reproCleared.ItemsOf("ReproMissingList") is { Count: 0 } && reproCleared.ItemsOf("ReproDivergenceList") is { Count: 0 }, "repro cleared surface");
        check(OrderDetailSurfaces.ReproBundleDir("/tmp/b").TextOf("ReproBundlePathBox") == "/tmp/b" && OrderDetailSurfaces.ReproBundleDir(null).TextOf("ReproBundlePathBox") == "", "repro bundle dir surface");
    }

    private const string LockJson = """
    {"lock_digest":"ld","source":"run","lock_path":"/p","lock":{"packages":[{"kind":"k","id":"i","version":"1","digest":"dg"}],"capabilities":{"registry_digest":"rg","used":["x"]}},"upgrades":{"available_upgrades":[{"incompatible":true,"semver_relation":"major","change":"digest_drift","kind":"k","id":"i","locked_version":"1","current_version":"2"}]}}
    """;

    private const string LockVerifyJson = """
    {"ok":false,"lock_digest":"ld","computed_digest":"cd","registry_match":true,"digest_match":"x","normalized":true,"catalog_checked":true,"content_checked":false,"missing":[{"kind":"k","id":"i","version":"1","expected_digest":"e","reason":"缺","fix":"补"}],"issues":[{"code":"C","path":"$","message":"m","fix":"f"}]}
    """;

    private const string LockChangeJson = """
    {"old_lock_digest":"old","new_lock_digest":"new","change_revision":3,"by":"ui","reason":"r","diff":{"changed":[{"incompatible":false,"semver_relation":"minor","kind":"k","id":"i","before":{"version":"1","digest":"d1"},"after":{"version":"2","digest":"d2"}}]}}
    """;

    private const string ParamJson = """
    {"has_schema":true,"state":"draft","table":{"schema_digest":"sd","rows":[{"name":"a","title":"A","type":"string","required":true,"description":"说明"},{"name":"b","title":"","type":"boolean","required":false},{"name":"c","type":"enum","enum":["x","y"],"required":false}]},"check":{"effective":{"a":"hi","b":true,"c":"y"}}}
    """;

    private static void LockAndParam(Action<bool, string> check)
    {
        var fake = new FakeOrdersService { LockResult = Ok(LockJson), ParamsViewResult = Ok(ParamJson) };
        var panels = new OrderDetailPanelsViewModel(fake);
        panels.Lock.Show("po_test-0001");
        var lk = OrderDetailSurfaces.Lock(panels.Lock);
        check(lk.TextOf("LockDigestText") == panels.Lock.DigestText && lk.TextOf("LockStatusText") == panels.Lock.StatusText, "lock surface texts");
        check(lk.ItemsOf("LockPackagesList")!.SequenceEqual(panels.Lock.PackageItems) && lk.ItemsOf("LockUpgradesList")!.SequenceEqual(panels.Lock.UpgradeItems)
            && lk.ItemsOf("LockIssuesList")!.SequenceEqual(panels.Lock.IssueItems), "lock surface lists");
        var lc = OrderDetailSurfaces.LockCleared();
        check(lc.TextOf("LockDigestText") == "" && lc.TextOf("LockStatusText") == "" && lc.ItemsOf("LockPackagesList") is { Count: 0 }
            && lc.ItemsOf("LockUpgradesList") is { Count: 0 } && lc.ItemsOf("LockIssuesList") is { Count: 0 }, "lock cleared surface");
        panels.Lock.Verify("po_test-0001");
        check(OrderDetailSurfaces.Lock(panels.Lock).ItemsOf("LockIssuesList")!.SequenceEqual(panels.Lock.IssueItems), "lock verify surface issues");
        var form = panels.Param.Load("po_test-0001", "/mem/order.json");
        var ps = OrderDetailSurfaces.ParamForm(form);
        check(ps.TextOf("ParamStatusText") == form.StatusText && ps.EnabledOf("ParamSaveButton") == true && form.HasSchema && form.CanSave, "param form surface status/save enabled");
        var readOnly = new OrderParamFormView("po_x", false, false, "no schema", Array.Empty<OrderParamFieldView>());
        check(OrderDetailSurfaces.ParamForm(readOnly).EnabledOf("ParamSaveButton") == false, "param form surface disables save without schema");
        check(OrderDetailSurfaces.ParamStatus("保存被拒").TextOf("ParamStatusText") == "保存被拒" && OrderDetailSurfaces.ParamStatus(null).TextOf("ParamStatusText") == "", "param status surface");
    }

    private static void ActionsDriveVms(Action<bool, string> check)
    {
        var fake = new FakeOrdersService
        {
            DryRunResult = Ok(DryRunJson),
            CanBuildResult = Ok(CanBuildJson),
            ExplainHandler = (path, fragmentId) => fragmentId is null ? Ok(ExplainListJson) : Ok(ExplainCardJson),
            ReproResult = Ok(ReproExportJson),
            LockResult = Ok(LockJson),
            DetailResult = OrderDetailResult.Success(ReleasedView()),
        };
        var panels = new OrderDetailPanelsViewModel(fake);
        var host = new FakeHost();
        host.Texts["DryRunPlanPathBox"] = "  plan.json  ";
        OrderDetailActions.DryRun(panels, host, "/mem/order.json");
        check(fake.DryRunCalls == 1 && fake.DryRunRequests[0] == "/mem/order.json|plan.json", "dryrun action reads plan box and trims");
        check(LastText(host, "DryRunStatusText") == panels.DryRun.StatusText && LastText(host, "DryRunDigestText") == panels.DryRun.DigestText, "dryrun action applies status and content surface");
        var applied = host.Applied.Count;
        host.Texts["DryRunPlanPathBox"] = "   ";
        OrderDetailActions.DryRun(panels, host, "/mem/order.json");
        check(fake.DryRunCalls == 1 && host.Applied.Count == applied + 1 && LastText(host, "DryRunStatusText") == panels.DryRun.StatusText, "dryrun early return rebinds status only");
        host.Texts["DryRunPlanPathBox"] = "plan.json"; host.Texts["CanBuildInventoryPathBox"] = " inv.json ";
        OrderDetailActions.CanBuild(panels, host, "/mem/order.json");
        check(fake.CanBuildRequests[^1] == "/mem/order.json|plan.json|inv.json", "canbuild action reads both boxes and trims");
        check(LastText(host, "CanBuildVerdictText") == panels.CanBuild.VerdictText && LastText(host, "CanBuildDigestText") == panels.CanBuild.DigestText, "canbuild action applies verdict and content");
        host.Selected["CanBuildBlockersList"] = 0;
        OrderDetailActions.Blocker(panels, host, true);
        check(LastText(host, "CanBuildBlockerDetailText") == panels.CanBuild.BlockerDetails[0] && LastSelected(host, "DryRunSlotsList") == 0, "blocker action reads selection and selects jumped slot");
        OrderDetailActions.ToggleCanBuild(panels, host);
        check(LastShown(host, "CanBuildPanel") == panels.CanBuildVisible && LastText(host, "CanBuildToggleButton") == panels.CanBuildToggleText, "toggle action applies visibility and label");
        host.Selected["ExplainFragmentsList"] = 0;
        OrderDetailActions.ExplainLoad(panels, host, "/mem/order.json");
        check(LastText(host, "ExplainStatusText") == panels.Explain.StatusText && LastItems(host, "ExplainFragmentsList")!.SequenceEqual(panels.Explain.FragmentItems), "explain load action applies status and fragments");
        OrderDetailActions.ExplainCard(panels, host, "/mem/order.json");
        check(LastText(host, "ExplainCardText") == panels.Explain.CardText && LastItems(host, "ExplainLinksList")!.SequenceEqual(panels.Explain.LinkItems), "explain card action applies card and links");
        host.Selected["ExplainLinksList"] = 0;
        OrderDetailActions.ExplainLink(panels, host);
        check(LastText(host, "ExplainJumpText") == panels.Explain.LinkJumpTextAt(0), "explain link action applies jump text");
        OrderDetailActions.ExplainBack(panels, host);
        check(LastText(host, "ExplainJumpText") == "" && host.Focused[^1] == "ExplainFragmentsList", "explain back resets jump and focuses fragments");
        host.Texts["ReproOutDirBox"] = " /tmp/out "; host.Texts["ReproBundlePathBox"] = " /tmp/bundle "; host.Checks.Add("ReproConfirmGatesCheck");
        OrderDetailActions.ReproExport(panels, host, "po_test-0001", null);
        check(fake.ReproExportCalls == 1 && fake.ReproRequests.Contains("export|po_test-0001|/tmp/out") && LastText(host, "ReproBundlePathBox") == "/tmp/b", "repro export action reads out dir and shows bundle dir on success");
        fake.ReproResult = Ok(ReproVerifyJson);
        OrderDetailActions.ReproVerify(panels, host, null);
        check(fake.ReproVerifyCalls == 1 && LastText(host, "ReproStatusText") == panels.Repro.StatusText && LastItems(host, "ReproOutputsList")!.SequenceEqual(panels.Repro.OutputItems), "repro verify action applies result");
        fake.ReproResult = Ok(ReproRebuildJson);
        OrderDetailActions.ReproRebuild(panels, host, null);
        check(fake.ReproRebuildCalls == 1 && fake.LastRebuildConfirmGates == true && fake.ReproRequests[^1] == "rebuild|/tmp/bundle|/tmp/out|True", "repro rebuild action reads confirm checkbox and both boxes");
        fake.LockResult = Ok(LockJson);
        OrderDetailActions.LockShow(panels, host, "po_test-0001", null);
        check(fake.LockShowCalls == 1 && LastText(host, "LockStatusText") == panels.Lock.StatusText && LastItems(host, "LockPackagesList")!.SequenceEqual(panels.Lock.PackageItems), "lock show action applies lock surface");
        fake.LockResult = Ok(LockVerifyJson);
        OrderDetailActions.LockVerify(panels, host, "po_test-0001", null);
        check(fake.LockVerifyCalls == 1 && LastItems(host, "LockIssuesList")!.SequenceEqual(panels.Lock.IssueItems), "lock verify action applies issues");
        fake.LockResult = Ok(LockChangeJson);
        host.Texts["LockReasonBox"] = " 换锁原因 "; host.Checks.Add("LockConfirmCheck");
        OrderDetailActions.LockChangeLatest(panels, host, "po_test-0001", null);
        check(fake.LockChangeLatestCalls == 1 && fake.LastLockChangeReason == "换锁原因" && fake.LastLockChangeConfirm == true && fake.LastLockChangeBy == "ui", "lock change action reads reason and confirm");
        fake.LockResult = Ok(LockJson);
        host.Checks.Remove("LockConfirmCheck");
        OrderDetailActions.LockUpgrades(panels, host, "po_test-0001", null);
        check(fake.LockUpgradesCalls == 1 && LastText(host, "LockStatusText") == panels.Lock.StatusText, "lock upgrades action applies result");
        OrderDetailActions.Reflow(host, "");
        check(LastText(host, "ReflowJumpStatusText") == OrderPageText.OrderNotLoaded && host.Navigations.Count == 0, "reflow without order id shows status");
        OrderDetailActions.Reflow(host, "po_test-0001");
        check(host.Navigations.SequenceEqual(new[] { "po_test-0001" }), "reflow with order id navigates");
        var detailVm = new OrderDetailViewModel(fake);
        detailVm.Load("/data/orders/po_test-0002.json");
        fake.ReproResult = Ok(ReproVerifyJson);
        panels.Repro.Verify("dir");
        OrderDetailActions.DetailBound(panels, host, detailVm);
        check(LastText(host, "TitleText") == detailVm.TitleText && LastItems(host, "HistoryList")!.SequenceEqual(detailVm.HistoryItems), "detail bound action applies detail surface");
        check(panels.Repro.StatusText == "" && panels.Repro.OutputItems.Count == 0 && LastText(host, "ReproStatusText") == "", "detail bound clears repro vm and view");
    }
}