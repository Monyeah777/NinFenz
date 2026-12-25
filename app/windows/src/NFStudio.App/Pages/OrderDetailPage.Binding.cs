using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using NFStudio.App.Core.Domain.Orders;
using NFStudio.App.Core.Domain.Ui;

namespace NFStudio.App.Pages;

/// <summary>A-03：OrderDetail 控件绑定（只做控件赋值/读取；状态、文案与写流程在 Domain/Orders 的 VM）。</summary>
public sealed partial class OrderDetailPage
{
    private readonly Dictionary<string, Control> _paramControls = new();
    private string _paramOrderId = "";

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
        var vm = Panels();
        vm.ToggleCanBuild();
        CanBuildPanel.Visibility = vm.CanBuildVisible ? Visibility.Visible : Visibility.Collapsed;
        CanBuildToggleButton.Content = vm.CanBuildToggleText;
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

    // ---------------- V6-09 装配参数：从 param-table 自动生成控件（不手写字段清单） ----------------
    private void BuildParamForm()
    {
        _paramControls.Clear();
        ParamFormPanel.Children.Clear();
        ParamStatusText.Text = "";
        if (_svc.Orders is null) return;
        var form = Panels().Param.Load(OrderIdText, _path);
        _paramOrderId = form.OrderId;
        if (!form.HasSchema)
        {
            ParamStatusText.Text = form.StatusText;
            ParamSaveButton.IsEnabled = false;
            return;
        }
        foreach (var field in form.Fields)
        {
            var label = new TextBlock { Text = field.Label, TextWrapping = TextWrapping.Wrap };
            Control ctl;
            if (field.Kind == OrderParamFieldKind.Enum)
            {
                var cb = new ComboBox();
                foreach (var option in field.Options) cb.Items.Add(option);
                cb.SelectedItem = field.SelectedOption;
                ctl = cb;
            }
            else if (field.Kind == OrderParamFieldKind.Boolean)
            {
                ctl = new CheckBox { IsChecked = field.Checked };
            }
            else
            {
                ctl = new TextBox { Text = field.Text };
            }
            Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(ctl, field.Name);
            Microsoft.UI.Xaml.Automation.AutomationProperties.SetAutomationId(ctl, "ParamField_" + field.Name);
            _paramControls[field.Name] = ctl;
            ParamFormPanel.Children.Add(label);
            ParamFormPanel.Children.Add(ctl);
        }
        ParamStatusText.Text = form.StatusText;
        ParamSaveButton.IsEnabled = form.CanSave;
    }

    private void SaveParams()
    {
        if (_detailVm is null) return;
        var values = new List<OrderParamInput>();
        foreach (var kv in _paramControls)
        {
            if (kv.Value is ComboBox cb) values.Add(OrderParamInput.ForEnum(kv.Key, cb.SelectedItem as string));
            else if (kv.Value is CheckBox ck) values.Add(OrderParamInput.ForBoolean(kv.Key, ck.IsChecked == true));
            else if (kv.Value is TextBox tb) values.Add(OrderParamInput.ForJson(kv.Key, tb.Text ?? ""));
        }
        if (!_detailVm.RequestSaveParams(_paramOrderId, values))
        {
            ParamStatusText.Text = _detailVm.ErrorMessage ?? "";
            return;
        }
        var saved = _detailVm.ConfirmSaveParams();
        if (saved is { Ok: true } && _detailVm.State == OrderUiState.Loaded && _detailVm.View is not null)
        {
            ShowDetail(_detailVm);
            return;
        }
        ParamStatusText.Text = _detailVm.ErrorMessage ?? "";
        if (_detailVm.State == OrderUiState.Error)
            ShowReadFailure(PageStates.OrderDetailReadFailed(_detailVm.ErrorMessage, _detailVm.ErrorFix));
    }
}
