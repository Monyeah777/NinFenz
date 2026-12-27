using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.Orders;
namespace NFStudio.App.Pages;

public sealed partial class OrderDetailPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current; private string _path = "";
    private OrderDetailViewModel? _detailVm; private OrderDetailPanelsViewModel? _panels;
    public OrderDetailPage() { InitializeComponent(); }
    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        _svc = e.Parameter as ServiceGraph ?? _svc; base.OnNavigatedTo(e);
        _path = e.Parameter as string ?? ""; Load();
    }
    private void OnRefresh(object sender, RoutedEventArgs e) => Load(_svc.Orders, _svc.Error);
    private void OnContinue(object sender, RoutedEventArgs e) => ContinueChain();
    private void OnReflow(object sender, RoutedEventArgs e) => OrderDetailActions.Reflow(Host, OrderIdText);
    private async void OnCopyAddress(object sender, RoutedEventArgs e) { try { await CopyAddressAsync(); } catch (Exception uiEx) { App.ReportUiException(uiEx, "OnCopyAddress"); } }
    private void OnDryRunPlanKeyDown(object sender, KeyRoutedEventArgs e) => UiInput.OnEnter(e, () => OrderDetailActions.DryRun(Panels(), Host, _path));
    private void OnDryRun(object sender, RoutedEventArgs e) => OrderDetailActions.DryRun(Panels(), Host, _path);
    private void OnDryRunSlotSelected(object sender, SelectionChangedEventArgs e) => OrderDetailActions.DryRunSlot(Panels(), Host);
    private void OnDryRunSlotClick(object sender, ItemClickEventArgs e) => OrderDetailActions.DryRunSlot(Panels(), Host);
    private void OnDryRunSlotsKeyDown(object sender, KeyRoutedEventArgs e) => UiInput.OnEnter(e, () => OrderDetailActions.DryRunSlot(Panels(), Host));
    private void OnCanBuildToggle(object sender, RoutedEventArgs e) => OrderDetailActions.ToggleCanBuild(Panels(), Host);
    private void OnCanBuild(object sender, RoutedEventArgs e) => OrderDetailActions.CanBuild(Panels(), Host, _path);
    private void OnCanBuildBlockerSelected(object sender, SelectionChangedEventArgs e) => OrderDetailActions.Blocker(Panels(), Host, false);
    private void OnCanBuildBlockerClick(object sender, ItemClickEventArgs e) => OrderDetailActions.Blocker(Panels(), Host, true);
    private void OnCanBuildBlockersKeyDown(object sender, KeyRoutedEventArgs e) => UiInput.OnEnter(e, () => OrderDetailActions.Blocker(Panels(), Host, true));
    private void OnExplain(object sender, RoutedEventArgs e) => OrderDetailActions.ExplainLoad(Panels(), Host, _path);
    private void OnExplainFragmentSelected(object sender, SelectionChangedEventArgs e) => OrderDetailActions.ExplainCard(Panels(), Host, _path);
    private void OnExplainFragmentClick(object sender, ItemClickEventArgs e) => OrderDetailActions.ExplainCard(Panels(), Host, _path);
    private void OnExplainFragmentsKeyDown(object sender, KeyRoutedEventArgs e) => UiInput.OnEnter(e, () => OrderDetailActions.ExplainCard(Panels(), Host, _path));
    private void OnExplainLinkSelected(object sender, SelectionChangedEventArgs e) => OrderDetailActions.ExplainLink(Panels(), Host);
    private void OnExplainLinksKeyDown(object sender, KeyRoutedEventArgs e) => UiInput.OnEnter(e, () => OrderDetailActions.ExplainLink(Panels(), Host));
    private void OnExplainBack(object sender, RoutedEventArgs e) => OrderDetailActions.ExplainBack(Panels(), Host);
    private void OnParamSave(object sender, RoutedEventArgs e) => SaveParams();
    private void OnReproExport(object sender, RoutedEventArgs e) => OrderDetailActions.ReproExport(Panels(), Host, OrderIdText, _svc.Error);
    private void OnReproVerify(object sender, RoutedEventArgs e) => OrderDetailActions.ReproVerify(Panels(), Host, _svc.Error);
    private void OnReproRebuild(object sender, RoutedEventArgs e) => OrderDetailActions.ReproRebuild(Panels(), Host, _svc.Error);
    private void OnLockShow(object sender, RoutedEventArgs e) => OrderDetailActions.LockShow(Panels(), Host, OrderIdText, _svc.Error);
    private void OnLockUpgrades(object sender, RoutedEventArgs e) => OrderDetailActions.LockUpgrades(Panels(), Host, OrderIdText, _svc.Error);
    private void OnLockVerify(object sender, RoutedEventArgs e) => OrderDetailActions.LockVerify(Panels(), Host, OrderIdText, _svc.Error);
    private void OnLockChangeLatest(object sender, RoutedEventArgs e) => OrderDetailActions.LockChangeLatest(Panels(), Host, OrderIdText, _svc.Error);
    // ---- V6-16 运行锁（只读展示 + 显式换锁；与 CLI/MCP 同 core op 同 lock_digest）----
    // 展示字段：lock_digest / semver_relation / incompatible / old_lock_digest / new_lock_digest / reason；
    // 只读展示不改锁；显式换锁（确认+原因）成功后提示「请重新 preflight」。ClearLock/FillLockPackages/FillLockUpgrades/FillLockIssues 已迁 Core OrderDetailSurfaces/OrderDetailActions。
}