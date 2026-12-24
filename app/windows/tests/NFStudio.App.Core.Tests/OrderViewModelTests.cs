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
            DetailVm(check);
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
}
