using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.Orders;
using NFStudio.App.Core.Domain.Ui;

namespace NFStudio.App.Pages;

public sealed partial class OrderDetailPage
{
    private static void Fill(ListView list, IReadOnlyList<string> items)
    {
        list.Items.Clear();
        foreach (var item in items) list.Items.Add(item);
    }

    private static void RunOnEnter(KeyRoutedEventArgs e, Action action)
    {
        if (e.Key != Windows.System.VirtualKey.Enter) return;
        e.Handled = true;
        action();
    }

    private OrderDetailPanelsViewModel Panels()
    {
        if (_panels is null || !ReferenceEquals(_panels.Orders, _svc.Orders))
            _panels = new OrderDetailPanelsViewModel(_svc.Orders);
        return _panels;
    }

    private string OrderIdText => _detailVm?.OrderIdText ?? "";

    private void Load() => Load(_svc.Orders, _svc.Error);

    private void Load(ProductionOrderService? orders, string? coreError)
    {
        ClearLists();
        _detailVm = null;
        ShowLoading();
        if (orders is null)
        {
            StatusText.Text = OrderPageText.CoreNotReady(coreError);
            ShowReadFailure(PageStates.OrderDetailCoreNotReady(coreError));
            return;
        }
        if (string.IsNullOrWhiteSpace(_path))
        {
            StatusText.Text = OrderPageText.NoOrderPath;
            ShowReadFailure(PageStates.OrderDetailNoPath());
            return;
        }
        var vm = new OrderDetailViewModel(orders);
        vm.Load(_path);
        _detailVm = vm;
        if (vm.State != OrderUiState.Loaded || vm.View is null)
        {
            StatusText.Text = vm.ErrorMessage ?? OrderPageText.UnknownReadFailure;
            ShowReadFailure(PageStates.OrderDetailReadFailed(vm.ErrorMessage, vm.ErrorFix));
            return;
        }
        ShowDetail(vm);
    }

    private void ClearLists()
    {
        InputsList.Items.Clear();
        TargetsList.Items.Clear();
        GatesList.Items.Clear();
        RunsList.Items.Clear();
        HistoryList.Items.Clear();
        RecipeText.Text = "";
    }

    private void ApplyDetail(OrderDetailViewModel vm)
    {
        ClearRepro();
        TitleText.Text = vm.TitleText;
        StatusText.Text = vm.StatusLineText;
        MetaText.Text = vm.MetaText;
        NextActionText.Text = vm.NextActionText;
        LastErrorText.Text = vm.LastErrorText;
        DigestText.Text = vm.DigestText;
        AddressText.Text = vm.AddressText;
        RecipeText.Text = vm.RecipeText;
        Fill(InputsList, vm.InputItems);
        Fill(TargetsList, vm.TargetItems);
        Fill(GatesList, vm.GateItems);
        Fill(RunsList, vm.RunItems);
        Fill(HistoryList, vm.HistoryItems);
        BuildParamForm();
    }

    private void Reflow()
    {
        var orderId = OrderIdText;
        if (string.IsNullOrWhiteSpace(orderId)) { ReflowJumpStatusText.Text = OrderPageText.OrderNotLoaded; return; }
        Frame.Navigate(typeof(ReflowPage), orderId);
    }

    private async Task CopyAddressAsync()
    {
        var lease = PageOps.Begin();
        var text = OrderPageText.CopyAddressText(AddressText.Text);
        if (text.Length == 0) { CopyAddressStatusText.Text = OrderPageText.NoAddressToCopy; return; }
        Exception? lastCopyError = null;
        for (var copyAttempt = 0; copyAttempt < 3; copyAttempt++)
        {
            try
            {
                var pkg = new Windows.ApplicationModel.DataTransfer.DataPackage();
                pkg.SetText(text);
                Windows.ApplicationModel.DataTransfer.Clipboard.SetContent(pkg);
                if (!PageOps.IsCurrent(lease)) return;
                CopyAddressStatusText.Text = OrderPageText.Copied(text);
                return;
            }
            catch (Exception ex)
            {
                lastCopyError = ex;
                // A-05: don't block the UI thread; abort retry waits when the page is left.
                try { await Task.Delay(120, lease.Token); }
                catch (OperationCanceledException) { return; }
            }
        }
        if (!PageOps.IsCurrent(lease)) return;
        var copyMsg = lastCopyError?.Message;
        if (string.IsNullOrWhiteSpace(copyMsg)) copyMsg = lastCopyError?.GetType().Name + " 0x" + (lastCopyError?.HResult ?? 0).ToString("X8");
        CopyAddressStatusText.Text = OrderPageText.CopyFailed(copyMsg ?? "");
    }

    // ---- V6-02 干跑（只读预演）：只改 DryRun* 控件，失败/成功都不动原页面 state ----
    private void RunDryRun()
    {
        var changed = Panels().RunDryRun(_path, DryRunPlanPathBox.Text ?? "");
        DryRunStatusText.Text = Panels().DryRun.StatusText;
        if (changed) BindDryRun();
    }

    private void BindDryRun()
    {
        var vm = Panels().DryRun;
        DryRunDigestText.Text = vm.DigestText;
        DryRunSummaryText.Text = vm.SummaryText;
        DryRunSlotDetailText.Text = vm.SlotDetailText;
        Fill(DryRunSlotsList, vm.Slots);
        Fill(DryRunStepsList, vm.Steps);
        Fill(DryRunIssuesList, vm.Issues);
    }

    private void ShowDryRunSlotDetail()
    {
        DryRunSlotDetailText.Text = Panels().DryRun.SlotDetailAt(DryRunSlotsList.SelectedIndex);
    }

    // ---- V6-05 可满足性预检（只读）：只改 CanBuild* 控件；不建 run、不写盘 ----
    private void ToggleCanBuild()
    {
        var show = CanBuildPanel.Visibility != Visibility.Visible;
        CanBuildPanel.Visibility = show ? Visibility.Visible : Visibility.Collapsed;
        CanBuildToggleButton.Content = show ? "收起可满足性预检（V6-05）" : "展开可满足性预检（V6-05）";
    }

    private void RunCanBuild()
    {
        var changed = Panels().RunCanBuild(_path, DryRunPlanPathBox.Text ?? "", CanBuildInventoryPathBox.Text ?? "");
        CanBuildVerdictText.Text = Panels().CanBuild.VerdictText;
        if (changed) BindCanBuild();
    }

    private void BindCanBuild()
    {
        var vm = Panels().CanBuild;
        CanBuildDigestText.Text = vm.DigestText;
        CanBuildSummaryText.Text = vm.SummaryText;
        CanBuildBlockerDetailText.Text = vm.BlockerDetailText;
        CanBuildJumpText.Text = vm.JumpText;
        Fill(CanBuildRequirementsList, vm.RequirementItems);
        Fill(CanBuildBlockersList, vm.BlockerItems);
    }

    private void ShowCanBuildBlockerDetail(bool jump)
    {
        var r = Panels().JumpToBlocker(CanBuildBlockersList.SelectedIndex, jump);
        CanBuildBlockerDetailText.Text = r.DetailText;
        CanBuildJumpText.Text = r.JumpText;
        if (!r.SelectSlot) return;
        DryRunSlotsList.SelectedIndex = r.SlotIndex;
        ShowDryRunSlotDetail();
    }

    // ---- V6-03 装配解释：来源卡（只读；全键盘可达） ----
    private void LoadExplain()
    {
        var changed = Panels().LoadExplain(_path);
        ExplainStatusText.Text = Panels().Explain.StatusText;
        if (changed) BindExplain();
    }

    private void BindExplain()
    {
        var vm = Panels().Explain;
        ExplainCardText.Text = vm.CardText;
        ExplainJumpText.Text = vm.JumpText;
        Fill(ExplainFragmentsList, vm.FragmentItems);
        Fill(ExplainLinksList, vm.LinkItems);
    }

    private void ShowSelectedExplainCard() => ShowExplainCardForIndex(ExplainFragmentsList.SelectedIndex);

    private void ShowExplainCardForIndex(int i)
    {
        var vm = Panels().Explain;
        var apply = Panels().ShowExplainCard(_path, i);
        if (apply == OrderCardApply.None) return;
        ExplainCardText.Text = vm.CardText;
        if (apply != OrderCardApply.Full) return;
        ExplainJumpText.Text = vm.JumpText;
        Fill(ExplainLinksList, vm.LinkItems);
    }

    private void ShowSelectedExplainLink() => ShowExplainJumpForIndex(ExplainLinksList.SelectedIndex);

    private void ShowExplainJumpForIndex(int i)
    {
        var text = Panels().Explain.LinkJumpTextAt(i);
        if (text is not null) ExplainJumpText.Text = text;
    }

    private void ExplainBack()
    {
        ExplainJumpText.Text = "";
        Panels().Explain.ResetJump();
        ExplainFragmentsList.Focus(FocusState.Programmatic);
    }

    // ---- V6-10 一键复现包：导出 / 只读校验 / 全新 root 重建（同一 core op，同一报告/摘要） ----
    private void ClearRepro()
    {
        Panels().Repro.Clear();
        ClearReproView();
    }

    private void ClearReproView()
    {
        ReproOutputsList.Items.Clear();
        ReproMissingList.Items.Clear();
        ReproDivergenceList.Items.Clear();
        ReproDigestText.Text = "";
        ReproStatusText.Text = "";
    }

    private void ApplyRepro()
    {
        var vm = Panels().Repro;
        ReproStatusText.Text = vm.StatusText;
        ReproDigestText.Text = vm.DigestText;
        Fill(ReproOutputsList, vm.OutputItems);
        Fill(ReproMissingList, vm.MissingItems);
        Fill(ReproDivergenceList, vm.DivergenceItems);
    }

    private void ExportRepro()
    {
        ClearReproView();
        var ok = Panels().Repro.Export(OrderIdText, (ReproOutDirBox.Text ?? "").Trim(), _svc.Error);
        ApplyRepro();
        if (ok) ReproBundlePathBox.Text = Panels().Repro.BundleDir;
    }

    private void VerifyRepro()
    {
        ClearReproView();
        Panels().Repro.Verify((ReproBundlePathBox.Text ?? "").Trim(), _svc.Error);
        ApplyRepro();
    }

    private void RebuildRepro()
    {
        ClearReproView();
        var confirm = ReproConfirmGatesCheck.IsChecked == true;
        Panels().Repro.Rebuild((ReproBundlePathBox.Text ?? "").Trim(), (ReproOutDirBox.Text ?? "").Trim(), confirm, _svc.Error);
        ApplyRepro();
    }

    // ---- V6-16 运行锁：面板状态在 Core OrderLockViewModel，页面只做控件映射 ----
    private void ClearLockView()
    {
        LockDigestText.Text = "";
        LockStatusText.Text = "";
        LockPackagesList.Items.Clear();
        LockUpgradesList.Items.Clear();
        LockIssuesList.Items.Clear();
    }

    private void ApplyLock()
    {
        var vm = Panels().Lock;
        LockDigestText.Text = vm.DigestText;
        LockStatusText.Text = vm.StatusText;
        FillLockPackages();
        FillLockUpgrades();
        FillLockIssues();
    }

    private void LockShow()
    {
        ClearLock();
        Panels().Lock.Show(OrderIdText, _svc.Error);
        ApplyLock();
    }

    private void LockUpgrades()
    {
        ClearLock();
        Panels().Lock.ShowUpgrades(OrderIdText, _svc.Error);
        ApplyLock();
    }

    private void LockVerify()
    {
        ClearLock();
        Panels().Lock.Verify(OrderIdText, _svc.Error);
        ApplyLock();
    }

    private void LockChangeLatest()
    {
        ClearLock();
        var reason = (LockReasonBox.Text ?? "").Trim();
        var confirm = LockConfirmCheck.IsChecked == true;
        Panels().Lock.ChangeLatest(OrderIdText, reason, confirm, _svc.Error);
        ApplyLock();
    }
}
