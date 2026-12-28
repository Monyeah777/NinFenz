using NFStudio.App.Core.Domain.Orders;

namespace NFStudio.App.Core.Tests;

/// <summary>A-03 ViewModel 测试：Loading/Loaded/Error/Confirm 四态 + 未确认不写 + 错误显示。</summary>
internal static class OrderViewModelTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            ListVm(check);
            ListUx(check);
            DetailVm(check);
            DetailWriteConfirm(check);
            PanelServiceViaInterface(check);
        }
        catch (Exception ex)
        {
            check(false, "OrderViewModelTests crashed: " + ex.Message);
        }
    }

    private static OrderRowView Row(string id = "po_test-0001", OrderState state = OrderState.Draft) =>
        new(OrderId.Parse(id), "测试单", state, 1, "release", "2026-12-24T00:00:00Z", "", "/mem/" + id + ".json");

    private static void ListVm(Action<bool, string> check)
    {
        var row = Row();
        var fake = new FakeOrdersService { ListResult = new OrderListSnapshot(new[] { row }, new[] { new OrderIssueView("bad.json", "坏文件") }) };
        var vm = new OrderListViewModel(fake);
        check(vm.State == OrderUiState.Loading, "list vm starts loading");
        vm.Refresh();
        check(vm.State == OrderUiState.Loaded && vm.Rows.Count == 1 && vm.Invalid.Count == 1, "list vm loaded rows and invalid");
        check(fake.ListCalls == 1, "list vm calls list once");
        check(vm.StatusText.Contains("共 1 张生产单", StringComparison.Ordinal) && vm.StatusText.Contains("1 个文件无效", StringComparison.Ordinal), "list vm status text");
        check(vm.InvalidText.Contains("bad.json", StringComparison.Ordinal) && vm.InvalidText.Contains("坏文件", StringComparison.Ordinal), "list vm invalid text");
        check(vm.Rows[0].DisplayText == "● draft · 测试单 · po_test-0001 · r1 · 下一步 release · 2026-12-24T00:00:00Z", "list row display text");
        var emptyFake = new FakeOrdersService();
        var empty = new OrderListViewModel(emptyFake);
        empty.Refresh();
        check(empty.State == OrderUiState.Loaded && empty.Rows.Count == 0 && empty.StatusText.StartsWith("还没有生产单", StringComparison.Ordinal), "list vm empty state");
        var errorFake = new FakeOrdersService { ListException = new IOException("磁盘不可读") };
        var errorVm = new OrderListViewModel(errorFake);
        errorVm.Refresh();
        check(errorVm.State == OrderUiState.Error && errorVm.ErrorMessage is not null && errorVm.ErrorMessage.Contains("磁盘不可读", StringComparison.Ordinal), "list vm error state");
        check(errorVm.StatusText == errorVm.ErrorMessage, "list vm error displays message");

        ConfirmCreate(check);
    }

    private static void ConfirmCreate(Action<bool, string> check)
    {
        var fake = new FakeOrdersService { CreateResult = new OrderCreateResult(true, "/mem/po_new.json", null) };
        var vm = new OrderListViewModel(fake);
        vm.Refresh();
        check(vm.ProposeCreate("新单", "longform"), "propose create accepted");
        check(vm.State == OrderUiState.Confirm && vm.PendingCreate is not null && vm.PendingCreate.Title == "新单" && vm.PendingCreate.DeliveryFormId == "longform", "propose create enters confirm");
        check(fake.CreateCalls == 0, "propose create does not write before confirmation");
        vm.CancelCreate();
        check(vm.State == OrderUiState.Loaded && vm.PendingCreate is null && fake.CreateCalls == 0, "cancel create returns loaded without write");
        check(vm.ProposeCreate("新单", "longform"), "propose create again accepted");
        var created = vm.ConfirmCreate();
        check(created is not null && created.Ok && fake.CreateCalls == 1 && fake.CreateRequests.Count == 1, "confirm create writes once");
        check(fake.CreateRequests[0].Title == "新单" && fake.CreateRequests[0].DeliveryFormId == "longform", "confirm create passes title and form");
        check(vm.State == OrderUiState.Loaded && vm.CreatedPath == "/mem/po_new.json" && vm.PendingCreate is null, "confirm create refreshes to loaded with path");
        check(fake.ListCalls == 2, "confirm create refreshes list");

        var missingForm = new FakeOrdersService();
        var missingVm = new OrderListViewModel(missingForm);
        missingVm.Refresh();
        check(!missingVm.ProposeCreate("新单", ""), "propose create without form rejected");
        check(missingVm.State == OrderUiState.Error && missingForm.CreateCalls == 0 && missingVm.StatusText.Contains("交付形态", StringComparison.Ordinal), "missing form shows error without write");

        var failing = new FakeOrdersService { CreateResult = new OrderCreateResult(false, "", new OrderFailure("NF-E-003", "标题不能为空", "填写标题")) };
        var failingVm = new OrderListViewModel(failing);
        failingVm.Refresh();
        check(failingVm.ProposeCreate("", "longform"), "propose empty title reaches confirm");
        var failed = failingVm.ConfirmCreate();
        check(failed is not null && !failed.Ok && failingVm.State == OrderUiState.Error && failingVm.StatusText == "新建失败：标题不能为空" && failingVm.ErrorMessage == failingVm.StatusText, "create failure shows error");
        check(failingVm.PendingCreate is null && failingVm.Rows.Count == 0, "create failure clears pending only");

        var throwing = new FakeOrdersService { CreateException = new InvalidOperationException("写入失败") };
        var throwingVm = new OrderListViewModel(throwing);
        throwingVm.Refresh();
        check(throwingVm.ProposeCreate("新单", "longform"), "throwing create reaches confirm");
        var thrown = throwingVm.ConfirmCreate();
        check(thrown is not null && !thrown.Ok && throwingVm.State == OrderUiState.Error && throwingVm.StatusText.Contains("写入失败", StringComparison.Ordinal), "create exception becomes error state");

        var wrongState = new FakeOrdersService();
        var wrongVm = new OrderListViewModel(wrongState);
        wrongVm.Refresh();
        check(wrongVm.ConfirmCreate() is null && wrongVm.State == OrderUiState.Error && wrongState.CreateCalls == 0, "confirm without pending does not write");
    }

    private static OrderRowView ListRow(string id, string title, OrderState state, string nextAction, string updatedAt) =>
        new(OrderId.Parse(id), title, state, 2, nextAction, updatedAt, "", "/mem/" + id + ".json");

    private static void ListUx(Action<bool, string> check)
    {
        var now = new DateTimeOffset(2026, 12, 24, 22, 0, 0, TimeSpan.Zero);
        var rows = new[]
        {
            ListRow("po_alpha-0001", "Alpha 标准说明书", OrderState.Draft, "bind_inputs", "2026-12-24T20:00:00Z"),
            ListRow("po_beta-0002", "Beta 交付包", OrderState.Draft, "add_target", "2026-12-24T21:30:00Z"),
            ListRow("po_gamma-0003", "Gamma 草稿", OrderState.Draft, "release", "2026-12-23T22:00:00Z"),
            ListRow("po_delta-0004", "Delta 运行单", OrderState.Released, "inspect_runs", "2026-12-20T10:00:00Z"),
            ListRow("po_epsilon-0005", "Epsilon 已交付", OrderState.Closed, "archive", "2026-12-19T10:00:00Z"),
            ListRow("po_zeta-0006", "Zeta 坏单", OrderState.Draft, "bogus_action", "2026-12-24T21:00:00Z"),
            ListRow("po_eta-0007", "Eta 归档单", OrderState.Archived, "none", "2026-12-18T10:00:00Z"),
        };
        var fake = new FakeOrdersService { ListResult = new OrderListSnapshot(rows, Array.Empty<OrderIssueView>()) };
        var vm = new OrderListViewModel(fake, () => now);
        vm.Refresh();
        check(vm.DisplayRows.Count == 7 && vm.TotalCount == 7 && vm.VisibleCount == 7, "list ux shows all rows by default");
        check(vm.DisplayRows[0].Id == "po_beta-0002" && vm.DisplayRows[1].Id == "po_zeta-0006" && vm.DisplayRows[2].Id == "po_alpha-0001", "list ux default sort updated new to old");
        check(vm.ListSummaryText == "共 7 条" && !vm.ShowEmptyState && !vm.HasActiveQuery, "list ux summary and empty flag");
        OrderListRow Card(string id) => vm.DisplayRows.First(card => card.Id == id);
        var alpha = Card("po_alpha-0001");
        check(alpha.Status == OrderListStatus.NeedsInput && alpha.StatusLabel == "需要输入" && !alpha.AutomationName.Contains("/5"), "list ux card needs-input progress");
        check(alpha.Subtitle.Contains("绑定输入", StringComparison.Ordinal) && alpha.UpdatedText == "2 小时前" && alpha.ActionText == "继续 →" && alpha.AutomationName.Contains("Alpha 标准说明书", StringComparison.Ordinal), "list ux card wording and relative time");
        var beta = Card("po_beta-0002");
        check(beta.Status == OrderListStatus.NeedsInput && beta.Subtitle.Contains("添加目标", StringComparison.Ordinal), "list ux add-target progress");
        var gamma = Card("po_gamma-0003");
        check(gamma.Status == OrderListStatus.Draft && gamma.StatusLabel == "草稿" && gamma.UpdatedText == "昨天" && gamma.Subtitle.Contains("释放", StringComparison.Ordinal), "list ux draft release card");
        var delta = Card("po_delta-0004");
        check(delta.Status == OrderListStatus.HasRuns && delta.StatusLabel == "有运行记录" && !delta.AutomationName.Contains("运行中") && delta.Subtitle.Contains("检查运行", StringComparison.Ordinal), "list ux released running card");
        check(delta.UpdatedText == delta.UpdatedAtValue.ToLocalTime().ToString("MM-dd", System.Globalization.CultureInfo.InvariantCulture), "list ux older date text");
        var epsilon = Card("po_epsilon-0005");
        check(epsilon.Status == OrderListStatus.Closed && epsilon.StatusLabel == "已关闭" && epsilon.AutomationName.StartsWith("已关闭，", StringComparison.Ordinal) && epsilon.ActionText == "查看证据" && epsilon.Subtitle.Contains("归档", StringComparison.Ordinal), "list ux closed status is independent of title and delivery");
        var eta = Card("po_eta-0007");
        check(eta.Status == OrderListStatus.Archived && !eta.AutomationName.Contains("已交付") && eta.Subtitle.StartsWith("已归档", StringComparison.Ordinal), "list ux archive is independent of delivery");
        var zeta = Card("po_zeta-0006");
        check(zeta.Status == OrderListStatus.Blocked && zeta.StatusLabel == "阻断" && zeta.ActionText == "查看原因 →" && zeta.Subtitle.Contains("检查生产单", StringComparison.Ordinal), "list ux unknown next action becomes blocked");
        check(alpha.AddressText == "nf://order/po_alpha-0001" && alpha.StatusGlyph.Length > 0, "list ux address meta and glyph");

        vm.SetSearch("说明书");
        check(vm.DisplayRows.Count == 1 && vm.DisplayRows[0].Id == "po_alpha-0001" && vm.ListSummaryText == "显示 1 / 共 7 条 · 搜索：说明书" && vm.HasActiveQuery, "list ux search by title");
        vm.SetSearch("po_beta");
        check(vm.DisplayRows.Count == 1 && vm.DisplayRows[0].Id == "po_beta-0002", "list ux search by id");
        vm.SetSearch("nf://order/po_gamma-0003");
        check(vm.DisplayRows.Count == 1 && vm.DisplayRows[0].Id == "po_gamma-0003", "list ux search by object address");
        vm.SetSearch("  no-such-order  ");
        check(vm.DisplayRows.Count == 0 && vm.ShowEmptyState && vm.HasActiveQuery && vm.EmptyStateTitle == "没有符合这些条件的生产单" && vm.EmptyStateCtaText == "清除筛选" && vm.EmptyAction == OrderListEmptyAction.ClearFilters && vm.ListSummaryText == "显示 0 / 共 7 条 · 搜索：no-such-order", "list ux no-match empty state");
        vm.ClearFilters();
        check(vm.DisplayRows.Count == 7 && vm.SearchText == "" && vm.FilterIndex == 0 && !vm.ShowEmptyState && !vm.HasActiveQuery, "list ux clear filters restores all");

        vm.SetFilter(1);
        check(vm.DisplayRows.Count == 2 && vm.DisplayRows.All(card => card.Status == OrderListStatus.NeedsInput), "list ux filter needs-input");
        vm.SetSearch("beta");
        check(vm.DisplayRows.Count == 1 && vm.DisplayRows[0].Id == "po_beta-0002", "list ux search combines with status filter");
        vm.ClearFilters();
        vm.SetFilter(2); check(vm.DisplayRows.Count == 1 && vm.DisplayRows[0].Id == "po_gamma-0003", "list ux filter draft");
        vm.SetFilter(3); check(vm.DisplayRows.Count == 1 && vm.DisplayRows[0].Id == "po_delta-0004", "list ux filter running");
        vm.SetFilter(4); check(vm.DisplayRows.Count == 1 && vm.DisplayRows[0].Id == "po_zeta-0006", "list ux filter blocked");
        vm.SetFilter(5); check(vm.DisplayRows.Single().Status == OrderListStatus.Closed, "list ux filter closed");
        vm.SetFilter(6); check(vm.DisplayRows.Single().Status == OrderListStatus.Archived, "list ux filter archived");
        vm.SetFilter(99);
        check(vm.FilterIndex == 0 && vm.DisplayRows.Count == 7, "list ux out-of-range filter falls back to all");

        vm.SetSort(1);
        check(vm.DisplayRows[0].Id == "po_eta-0007" && vm.DisplayRows[^1].Id == "po_beta-0002", "list ux sort updated old to new");
        vm.SetSort(2);
        check(vm.DisplayRows[0].Title.StartsWith("Alpha", StringComparison.Ordinal) && vm.DisplayRows[^1].Title.StartsWith("Zeta", StringComparison.Ordinal), "list ux sort title ascending");
        vm.SetSort(3);
        check(vm.DisplayRows[0].Title.StartsWith("Zeta", StringComparison.Ordinal) && vm.DisplayRows[^1].Title.StartsWith("Alpha", StringComparison.Ordinal), "list ux sort title descending");
        vm.SetSort(99);
        check(vm.SortIndex == 0 && vm.DisplayRows[0].Id == "po_beta-0002", "list ux out-of-range sort falls back to updated desc");

        vm.SetFilter(1); vm.SetSort(2); vm.SetSearch("a");
        vm.Refresh();
        check(vm.FilterIndex == 1 && vm.SortIndex == 2 && vm.SearchText == "a" && vm.DisplayRows.Count == 2 && vm.DisplayRows.All(card => card.Status == OrderListStatus.NeedsInput), "list ux search/filter/sort survive refresh");
        vm.ClearFilters();

        var empty = new OrderListViewModel(new FakeOrdersService(), () => now);
        empty.Refresh();
        check(empty.ShowEmptyState && empty.EmptyAction == OrderListEmptyAction.NewOrder && empty.EmptyStateTitle == "还没有生产单" && empty.EmptyStateCtaText == "新建生产单" && empty.ListSummaryText == "共 0 条", "list ux empty list state");

        var odd = new OrderListViewModel(new FakeOrdersService { ListResult = new OrderListSnapshot(new[] { ListRow("po_odd-0008", "Odd", OrderState.Draft, "release", "not-a-date") }, Array.Empty<OrderIssueView>()) }, () => now);
        odd.Refresh();
        check(odd.DisplayRows[0].UpdatedText == "not-a-date", "list ux invalid updated time stays readable");

        var failing = new FakeOrdersService { ListResult = new OrderListSnapshot(rows, Array.Empty<OrderIssueView>()) };
        var errorVm = new OrderListViewModel(failing, () => now);
        errorVm.Refresh();
        failing.ListException = new IOException("磁盘不可读");
        errorVm.Refresh();
        check(errorVm.State == OrderUiState.Error && errorVm.DisplayRows.Count == 0 && !errorVm.ShowEmptyState, "list ux error hides stale cards and empty state");
    }

    private static void DetailVm(Action<bool, string> check)
    {
        var path = "/mem/po_test-0001.json";
        var detail = OrderDetailView.From(OrderParser.Parse(OrderTestData.ValidOrder("released")), path);
        var fake = new FakeOrdersService { DetailResult = OrderDetailResult.Success(detail) };
        var vm = new OrderDetailViewModel(fake);
        check(vm.State == OrderUiState.Loading, "detail vm starts loading");
        vm.Load(path);
        check(vm.State == OrderUiState.Loaded && ReferenceEquals(vm.View, detail) && fake.DetailCalls == 1 && fake.DetailPaths[0] == path, "detail vm loaded");
        check(vm.ErrorMessage is null && vm.ErrorCode is null, "detail vm loaded clears error");
        check(vm.RequestReload(), "detail request reload enters confirm");
        check(vm.State == OrderUiState.Confirm && fake.DetailCalls == 1, "detail confirm waits before reading");
        vm.CancelConfirm();
        check(vm.State == OrderUiState.Loaded && fake.DetailCalls == 1 && ReferenceEquals(vm.View, detail), "detail cancel confirm restores loaded");
        check(vm.RequestReload(), "detail request reload again");
        vm.ConfirmReload();
        check(vm.State == OrderUiState.Loaded && fake.DetailCalls == 2, "detail confirm reload reads again");

        fake.DetailResult = OrderDetailResult.Fail(new OrderFailure("NF-ORD-006", "生产单不存在：x", "检查路径"));
        vm.Load("missing.json");
        check(vm.State == OrderUiState.Error && vm.View is null && vm.ErrorCode == "NF-ORD-006" && vm.ErrorFix == "检查路径", "detail vm error state");
        check(vm.ErrorMessage == "读取失败：生产单不存在：x" && vm.Path == "missing.json", "detail vm error displays message and keeps path");
        check(!vm.RequestReload() && vm.State == OrderUiState.Error, "detail error cannot enter confirm");

        fake.DetailException = new IOException("磁盘坏了");
        vm.Load(path);
        check(vm.State == OrderUiState.Error && vm.ErrorMessage is not null && vm.ErrorMessage.Contains("磁盘坏了", StringComparison.Ordinal), "detail exception becomes error state");
        fake.DetailException = null;
        fake.DetailResult = OrderDetailResult.Success(detail);
        vm.Load(path);
        check(vm.State == OrderUiState.Loaded && ReferenceEquals(vm.View, detail), "detail error recovers on next load");
        check(vm.RequestReload(), "detail reload before failing confirm");
        fake.DetailResult = OrderDetailResult.Fail(new OrderFailure("NF-ORD-007", "生产单文件损坏", "从备份恢复"));
        vm.ConfirmReload();
        check(vm.State == OrderUiState.Error && vm.View is null && vm.ErrorCode == "NF-ORD-007", "detail confirm reload failure becomes error");
    }

    private static void DetailWriteConfirm(Action<bool, string> check)
    {
        var path = "/mem/po_test-0001.json";
        var detail = OrderDetailView.From(OrderParser.Parse(OrderTestData.ValidOrder("draft")), path);
        var fake = new FakeOrdersService { DetailResult = OrderDetailResult.Success(detail) };
        var vm = new OrderDetailViewModel(fake);
        vm.Load(path);
        var inputs = new[] { OrderParamInput.ForEnum("tone", "活泼"), OrderParamInput.ForJson("depth", "3") };

        check(vm.RequestSaveParams("po_test-0001", inputs), "detail save request accepted");
        check(vm.State == OrderUiState.Confirm && vm.Pending == OrderDetailPending.SaveParams && vm.PendingSave is not null, "detail save waits for confirm");
        check(vm.PendingSave is not null && vm.PendingSave.Inputs.Count == 2, "detail pending save keeps typed inputs");
        check(fake.SaveParamsCalls == 0 && fake.DetailCalls == 1, "detail save request does not write or reload");
        vm.CancelConfirm();
        check(vm.State == OrderUiState.Loaded && vm.Pending == OrderDetailPending.None && vm.PendingSave is null, "detail cancel save restores loaded");
        check(fake.SaveParamsCalls == 0 && fake.DetailCalls == 1, "detail cancel save does not write");

        check(vm.RequestSaveParams("po_test-0001", inputs), "detail save request accepted again");
        var saved = vm.ConfirmSaveParams();
        check(saved is { Ok: true } && fake.SaveParamsCalls == 1, "detail confirm save writes once through IOrdersService");
        check(fake.SaveParamRequests.Count == 1 && fake.SaveParamRequests[0].OrderId == "po_test-0001" && fake.SaveParamRequests[0].Inputs.Count == 2, "detail confirm save passes order id and inputs");
        check(fake.SaveParamRequests[0].Inputs[0].Name == "tone" && fake.SaveParamRequests[0].Inputs[0].Text == "活泼" && fake.SaveParamRequests[0].Inputs[1].Name == "depth" && fake.SaveParamRequests[0].Inputs[1].Text == "3", "detail confirm save keeps typed input values");
        check(vm.State == OrderUiState.Loaded && fake.DetailCalls == 2 && vm.View is not null && vm.Pending == OrderDetailPending.None && vm.PendingSave is null, "detail confirm save reloads to loaded");
        check(vm.WriteStatusText == "已保存参数（草稿）", "detail confirm save keeps old success copy");

        check(vm.RequestSaveParams("po_test-0001", inputs), "detail save request before reload guard");
        var beforeReloadGuard = fake.DetailCalls;
        vm.ConfirmReload();
        check(vm.State == OrderUiState.Confirm && fake.DetailCalls == beforeReloadGuard && fake.SaveParamsCalls == 1, "confirm reload does not consume pending save");
        vm.CancelConfirm();
        check(vm.RequestReload() && vm.Pending == OrderDetailPending.Reload && vm.PendingSave is null, "detail reload pending tracked");
        vm.ConfirmReload();
        check(vm.State == OrderUiState.Loaded && fake.DetailCalls == beforeReloadGuard + 1 && fake.SaveParamsCalls == 1, "confirm reload reads without writing");

        fake.SaveParamsResult = new OrderWriteResult(false, new OrderFailure("NF-E-003", "模拟写入被拒", "改参数后重试"));
        check(vm.RequestSaveParams("po_test-0001", inputs), "detail failing save request accepted");
        var failed = vm.ConfirmSaveParams();
        check(failed is not null && !failed.Ok && fake.SaveParamsCalls == 2, "detail confirm save returns failed result");
        check(vm.State == OrderUiState.Error && vm.View is null && vm.ErrorCode == "NF-E-003" && vm.Pending == OrderDetailPending.None && vm.PendingSave is null, "detail save failure becomes error and clears pending");
        check(vm.ErrorMessage == "无法保存参数：模拟写入被拒 · 改参数后重试 · NF-E-003", "detail save failure keeps old rejected copy");
        check(fake.DetailCalls == beforeReloadGuard + 1, "detail save failure does not reload");

        fake.SaveParamsResult = new OrderWriteResult(true, null);
        vm.Load(path);
        fake.SaveParamsException = new IOException("写入失败");
        check(vm.RequestSaveParams("po_test-0001", inputs), "detail exception save request accepted");
        var thrown = vm.ConfirmSaveParams();
        check(thrown is not null && !thrown.Ok && vm.State == OrderUiState.Error, "detail save exception becomes error result");
        check(vm.ErrorMessage is not null && vm.ErrorMessage.Contains("写入失败", StringComparison.Ordinal) && vm.PendingSave is null, "detail save exception shows message and clears pending");
        check(fake.SaveParamsCalls == 3, "detail save exception called service once");
        fake.SaveParamsException = null;

        vm.Load(path);
        var beforeNoPending = fake.SaveParamsCalls;
        check(vm.Pending == OrderDetailPending.None, "detail loaded has no pending action");
        var none = vm.ConfirmSaveParams();
        check(none is null && vm.State == OrderUiState.Error && fake.SaveParamsCalls == beforeNoPending, "confirm without pending does not write");
        check(vm.ErrorMessage == "没有待确认的参数保存请求", "confirm without pending shows request guard copy");
        check(!vm.RequestSaveParams("po_test-0001", inputs) && fake.SaveParamsCalls == beforeNoPending, "request save after error is refused without write");

        vm.Load(path);
        check(vm.RequestReload(), "detail reload before save race guard");
        check(!vm.RequestSaveParams("po_test-0001", inputs) && vm.Pending == OrderDetailPending.Reload, "request save while confirm refused");
        check(fake.SaveParamsCalls == beforeNoPending, "refused request save does not write");
        vm.CancelConfirm();
    }

    private static void PanelServiceViaInterface(Action<bool, string> check)
    {
        var fake = new FakeOrdersService();
        var panels = new OrderDetailPanelsViewModel(fake);
        check(ReferenceEquals(panels.Orders, fake), "panels vm exposes injected IOrdersService");
        panels.LoadExplain("order.json");
        check(fake.ExplainCalls == 1 && fake.ExplainRequests.Count == 1, "explain call goes through IOrdersService fake");
        panels.RunDryRun("order.json", "plan.json");
        check(fake.DryRunCalls == 1 && fake.DryRunRequests.Count == 1, "dryrun call goes through IOrdersService fake");
        panels.RunCanBuild("order.json", "plan.json", "inv.json");
        check(fake.CanBuildCalls == 1 && fake.CanBuildRequests.Count == 1, "canbuild call goes through IOrdersService fake");
        panels.Param.Load("po_x", "order.json");
        check(fake.ParamsViewCalls == 1 && fake.ParamsViewPaths.Count == 1, "param load goes through IOrdersService fake");
        panels.Repro.Export("po_x", "out");
        panels.Repro.Verify("dir");
        panels.Repro.Rebuild("dir", "out", true);
        check(fake.ReproExportCalls == 1 && fake.ReproVerifyCalls == 1 && fake.ReproRebuildCalls == 1 && fake.LastRebuildConfirmGates == true, "repro flows go through IOrdersService fake");
        panels.Lock.Show("po_x");
        panels.Lock.ShowUpgrades("po_x");
        panels.Lock.Verify("po_x");
        panels.Lock.ChangeLatest("po_x", "why", true);
        check(fake.LockShowCalls == 1 && fake.LockUpgradesCalls == 1 && fake.LockVerifyCalls == 1 && fake.LockChangeLatestCalls == 1, "lock flows go through IOrdersService fake");
        check(fake.LastLockChangeReason == "why" && fake.LastLockChangeBy == "ui" && fake.LastLockChangeConfirm == true, "lock change keeps reason/by/confirm through fake");
        check(fake.SaveParamsCalls == 0, "panel reads never call parameter write");
        check(panels.ToggleCanBuild() && panels.CanBuildVisible && panels.CanBuildToggleText.Contains("收起", StringComparison.Ordinal), "canbuild toggle state in VM");
        check(!panels.ToggleCanBuild() && !panels.CanBuildVisible && panels.CanBuildToggleText.Contains("展开", StringComparison.Ordinal), "canbuild toggle returns to collapsed");
    }
}
