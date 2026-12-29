using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using NFStudio.App.Core.Domain.Orders;
namespace NFStudio.App.Pages;
public sealed partial class OrdersPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private OrderListViewModel? _listVm;
    private OrdersGoalPanelViewModel? _goalVm;
    private OrdersAddressViewModel? _addressVm;
    public OrdersPage()
    {
        InitializeComponent(); InitializeTemplateListButton();
        LoadDeliveryForms();
        Loaded += OnRefresh; AttachScreenshotMode();
    }
    private async void OnRefresh(object sender, RoutedEventArgs e)
    {
        try { await RefreshListAsync(); }
        catch (Exception ex)
        {
            var stale = _listVm is null ? "" : "\n" + UxText.Get("UxCode_Orders_StaleResultHint");
            if (_listVm is not null && _listLoadedAt is { } at)
                stale += " " + UxText.Format("UxCode_Orders_StaleResultAtFormat", at.ToLocalTime().ToString("yyyy-MM-dd HH:mm"));
            ShowStatus(ex.Message + stale);
            App.ReportUiException(ex, "Orders.Refresh");
        }
    }
    private void OnEmptyStateCta(object sender, RoutedEventArgs e) => HandleEmptyStateCta();
    private void OnOrderKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key != Windows.System.VirtualKey.Enter || OrderList.SelectedIndex < 0 || _listVm is null) return;
        var idx = OrderList.SelectedIndex;
        if (idx >= _listVm.DisplayRows.Count) return;
        e.Handled = true;
        Frame.Navigate(typeof(OrderDetailPage), _listVm.DisplayRows[idx].Path);
    }
    private void OnOrderClick(object sender, ItemClickEventArgs e)
    {
        if (_listVm is null) return;
        if (e.ClickedItem is OrderListRow row)
            Frame.Navigate(typeof(OrderDetailPage), row.Path);
    }
    private void LoadDeliveryForms()
    {
        DeliveryFormBox.Items.Clear();
        foreach (var id in OrdersPageQueries.DeliveryFormIds(_svc.DeliveryForms)) DeliveryFormBox.Items.Add(id);
        if (DeliveryFormBox.Items.Count > 0) DeliveryFormBox.SelectedIndex = Math.Max(0, DeliveryFormBox.Items.IndexOf(NFStudio.App.Core.AppSettings.LastDeliveryFormId));
    }
    private void ApplyList()
    {
        var vm = _listVm;
        if (vm is null) return;
        ApplyScreenshotToList(vm);
        OrderList.ItemsSource = vm.DisplayRows;
        ApplyListChrome(vm);
    }
    private void OnNewOrder(object sender, RoutedEventArgs e)
    {
        var svc = _svc.Orders;
        if (svc is null) { ShowStatus(UxText.Format("UxCode_Orders_CoreNotReadyFormat", _svc.Error ?? UxText.Get("UxCode_PageUi_TryAgainLater"))); return; }
        if (_listVm is null || !ReferenceEquals(_listVm.Orders, svc)) _listVm = new OrderListViewModel(svc);
        var vm = _listVm;
        var formId = DeliveryFormBox.SelectedItem?.ToString() ?? "";
        if (!vm.ProposeCreate(NewTitleBox.Text ?? "", formId)) { ApplyList(); return; }
        _readVersion++;
        var result = vm.ConfirmCreate();
        ApplyList();
        if (result is { Ok: true } && vm.CreatedPath is { Length: > 0 } path)
        {
            NewTitleBox.Text = "";
            Frame.Navigate(typeof(OrderDetailPage), path);
        }
    }
    private OrdersGoalPanelViewModel GoalVm()
    {
        if (_goalVm is null || !ReferenceEquals(_goalVm.Orders, _svc.Orders))
            _goalVm = new OrdersGoalPanelViewModel(_svc.Orders);
        return _goalVm;
    }
    private void RenderGoal()
    {
        var vm = _goalVm;
        if (vm is null) return;
        FromGoalStatusText.Text = vm.StatusText;
        FromGoalDigestText.Text = vm.DigestText;
        FromGoalSummaryText.Text = vm.SummaryText;
        Fill(FromGoalRequirementsList, vm.RequirementItems);
        FromGoalRequirementDetailText.Text = vm.RequirementDetailText;
        FromGoalEditStatementBox.Text = vm.StatementEditText;
        Fill(FromGoalInputsList, vm.InputItems);
        Fill(FromGoalPathsList, vm.PathItems);
        FromGoalBuildHintText.Text = vm.BuildHintText;
        FromGoalBuildButton.IsEnabled = vm.CanBuild;
        FromGoalUndoButton.IsEnabled = vm.CanUndo;
        FromGoalResultText.Text = vm.ResultText;
    }
    private static void Fill(ListView list, IReadOnlyList<string> items)
    {
        list.Items.Clear();
        foreach (var item in items) list.Items.Add(item);
    }
    private void OnFromGoalToggle(object sender, RoutedEventArgs e)
    {
        var show = FromGoalPanel.Visibility != Visibility.Visible;
        FromGoalPanel.Visibility = show ? Visibility.Visible : Visibility.Collapsed;
        FromGoalToggleButton.Content = show ? UxText.Get("UxCode_Orders_GoalCollapse") : UxText.Get("UxCode_Orders_GoalExpand");
    }
    private void OnFromGoalAnalyze(object sender, RoutedEventArgs e)
    {
        GoalVm().Analyze(FromGoalSamplePathBox.Text ?? "", FromGoalSpecPathBox.Text ?? "", FromGoalCandidatesPathBox.Text ?? "");
        RenderGoal();
    }
    private void OnFromGoalReqSelected(object sender, SelectionChangedEventArgs e)
    {
        var vm = GoalVm();
        vm.SelectRequirement(FromGoalRequirementsList.SelectedIndex);
        FromGoalRequirementDetailText.Text = vm.RequirementDetailText;
        FromGoalEditStatementBox.Text = vm.StatementEditText;
    }
    private void OnFromGoalSaveStatement(object sender, RoutedEventArgs e)
    {
        GoalVm().SaveStatement(FromGoalRequirementsList.SelectedIndex, FromGoalEditStatementBox.Text ?? "");
        RenderGoal();
    }
    private void OnGoalSaveAccel(KeyboardAccelerator sender, KeyboardAcceleratorInvokedEventArgs args)
    {
        args.Handled = true;
        OnFromGoalSaveStatement(this, new RoutedEventArgs());
    }
    private void OnFromGoalAccept(object sender, RoutedEventArgs e) { GoalVm().Accept(FromGoalRequirementsList.SelectedIndex); RenderGoal(); }
    private void OnFromGoalReject(object sender, RoutedEventArgs e) { GoalVm().Reject(FromGoalRequirementsList.SelectedIndex); RenderGoal(); }
    private void OnFromGoalConfirmAll(object sender, RoutedEventArgs e) { GoalVm().ConfirmAll(); RenderGoal(); }
    private void OnFromGoalUndo(object sender, RoutedEventArgs e) { GoalVm().Undo(); RenderGoal(); }
    private void OnFromGoalSelectPath(object sender, RoutedEventArgs e) { GoalVm().SelectPath(FromGoalPathsList.SelectedIndex); RenderGoal(); }
    private void OnFromGoalBuild(object sender, RoutedEventArgs e)
    {
        var path = GoalVm().Build();
        RenderGoal();
        if (path is not null) Frame.Navigate(typeof(OrderDetailPage), path);
    }
    private void OnAddressOpen(object sender, RoutedEventArgs e)
    {
        if (_addressVm is null || !ReferenceEquals(_addressVm.Orders, _svc.Orders)) _addressVm = new OrdersAddressViewModel(_svc.Orders);
        var path = _addressVm.Resolve(AddressBox.Text ?? "");
        AddressOpenStatusText.Text = _addressVm.StatusText;
        if (path is not null) Frame.Navigate(typeof(OrderDetailPage), path);
    }
}
