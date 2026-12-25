using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.Orders;

namespace NFStudio.App.Pages;

public sealed partial class OrderDetailPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private string _path = "";
    private OrderDetailViewModel? _detailVm;
    private OrderDetailPanelsViewModel? _panels;

    public OrderDetailPage()
    {
        InitializeComponent();
    }

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        _svc = e.Parameter as ServiceGraph ?? _svc;
        base.OnNavigatedTo(e);
        _path = e.Parameter as string ?? "";
        Load();
    }

    private void OnRefresh(object sender, RoutedEventArgs e)
    {
        Load(_svc.Orders, _svc.Error);
    }

    private void OnContinue(object sender, RoutedEventArgs e) => ContinueChain();

    private void OnReflow(object sender, RoutedEventArgs e) => Reflow();
    private async void OnCopyAddress(object sender, RoutedEventArgs e)
    {
        try { await CopyAddressAsync(); }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnCopyAddress"); }
    }
    private void OnDryRunPlanKeyDown(object sender, KeyRoutedEventArgs e) => RunOnEnter(e, RunDryRun);
    private void OnDryRun(object sender, RoutedEventArgs e) => RunDryRun();
    private void OnDryRunSlotSelected(object sender, SelectionChangedEventArgs e) => ShowDryRunSlotDetail();
    private void OnDryRunSlotClick(object sender, ItemClickEventArgs e) => ShowDryRunSlotDetail();
    private void OnDryRunSlotsKeyDown(object sender, KeyRoutedEventArgs e) => RunOnEnter(e, ShowDryRunSlotDetail);
    private void OnCanBuildToggle(object sender, RoutedEventArgs e) => ToggleCanBuild();
    private void OnCanBuild(object sender, RoutedEventArgs e) => RunCanBuild();
    private void OnCanBuildBlockerSelected(object sender, SelectionChangedEventArgs e) => ShowCanBuildBlockerDetail(false);
    private void OnCanBuildBlockerClick(object sender, ItemClickEventArgs e) => ShowCanBuildBlockerDetail(true);
    private void OnCanBuildBlockersKeyDown(object sender, KeyRoutedEventArgs e) => RunOnEnter(e, () => ShowCanBuildBlockerDetail(true));
    private void OnExplain(object sender, RoutedEventArgs e) => LoadExplain();
    private void OnExplainFragmentSelected(object sender, SelectionChangedEventArgs e) => ShowSelectedExplainCard();
    private void OnExplainFragmentClick(object sender, ItemClickEventArgs e) => ShowSelectedExplainCard();
    private void OnExplainFragmentsKeyDown(object sender, KeyRoutedEventArgs e) => RunOnEnter(e, ShowSelectedExplainCard);
    private void OnExplainLinkSelected(object sender, SelectionChangedEventArgs e) => ShowSelectedExplainLink();
    private void OnExplainLinksKeyDown(object sender, KeyRoutedEventArgs e) => RunOnEnter(e, ShowSelectedExplainLink);
    private void OnExplainBack(object sender, RoutedEventArgs e) => ExplainBack();
    private void OnParamSave(object sender, RoutedEventArgs e) => SaveParams();
    private void OnReproExport(object sender, RoutedEventArgs e) => ExportRepro();
    private void OnReproVerify(object sender, RoutedEventArgs e) => VerifyRepro();
    private void OnReproRebuild(object sender, RoutedEventArgs e) => RebuildRepro();
    private void OnLockShow(object sender, RoutedEventArgs e) => LockShow();
    private void OnLockUpgrades(object sender, RoutedEventArgs e) => LockUpgrades();
    private void OnLockVerify(object sender, RoutedEventArgs e) => LockVerify();
    private void OnLockChangeLatest(object sender, RoutedEventArgs e) => LockChangeLatest();

    // ---- V6-16 运行锁（只读展示 + 显式换锁；与 CLI/MCP 同 core op 同 lock_digest）----
    // 展示字段：lock_digest / semver_relation / incompatible / old_lock_digest / new_lock_digest / reason；
    // 只读展示不改锁；显式换锁（确认+原因）成功后提示「请重新 preflight」。JSON/文案在 Core OrderLockViewModel。
    private void ClearLock()
    {
        Panels().Lock.Clear();
        ClearLockView();
    }

    private void FillLockPackages() => Fill(LockPackagesList, Panels().Lock.PackageItems);
    private void FillLockUpgrades() => Fill(LockUpgradesList, Panels().Lock.UpgradeItems);
    private void FillLockIssues() => Fill(LockIssuesList, Panels().Lock.IssueItems);
}
