using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.Orders;

namespace NFStudio.App.Pages;

public sealed partial class OrderDetailPage : Page
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private string _path = "";
    private OrderDetailViewModel? _detailVm;
    private OrderDetailPanelsViewModel? _panels;
    private int _dryVersion = -1;
    private int _canBuildVersion = -1;
    private int _explainVersion = -1;

    public OrderDetailPage()
    {
        InitializeComponent();
    }

    private static void Fill(ListView list, IReadOnlyList<string> items)
    {
        list.Items.Clear();
        foreach (var item in items) list.Items.Add(item);
    }

    private OrderDetailPanelsViewModel Panels()
    {
        if (_panels is null || !ReferenceEquals(_panels.Orders, _svc.Orders))
            _panels = new OrderDetailPanelsViewModel(_svc.Orders);
        return _panels;
    }

    private string OrderIdText
    {
        get
        {
            var view = _detailVm?.View;
            return view is null ? "" : view.Id.Value;
        }
    }

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        _svc = e.Parameter as ServiceGraph ?? _svc;
        base.OnNavigatedTo(e);
        _path = e.Parameter as string ?? "";
        Load();
    }

    private void OnRefresh(object sender, RoutedEventArgs e) => Load();

    private void OnReflow(object sender, RoutedEventArgs e)
    {
        var orderId = OrderIdText;
        if (string.IsNullOrWhiteSpace(orderId)) { ReflowJumpStatusText.Text = "订单尚未载入"; return; }
        Frame.Navigate(typeof(ReflowPage), orderId);
    }

    private void OnCopyAddress(object sender, RoutedEventArgs e)
    {
        var text = (AddressText.Text ?? "").Replace("对象地址: ", "").Trim();
        if (text.Length == 0) { CopyAddressStatusText.Text = "没有地址可复制"; return; }
        Exception? lastCopyError = null;
        for (var copyAttempt = 0; copyAttempt < 3; copyAttempt++)
        {
            try
            {
                var pkg = new Windows.ApplicationModel.DataTransfer.DataPackage();
                pkg.SetText(text);
                Windows.ApplicationModel.DataTransfer.Clipboard.SetContent(pkg);
                CopyAddressStatusText.Text = "已复制: " + text;
                return;
            }
            catch (Exception ex)
            {
                lastCopyError = ex;
                Thread.Sleep(120);
            }
        }
        var copyMsg = lastCopyError?.Message;
        if (string.IsNullOrWhiteSpace(copyMsg)) copyMsg = lastCopyError?.GetType().Name + " 0x" + (lastCopyError?.HResult ?? 0).ToString("X8");
        CopyAddressStatusText.Text = "复制失败: " + copyMsg;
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

    private void Load()
    {
        ClearLists();
        _detailVm = null;
        var svc = _svc.Orders;
        if (svc is null)
        {
            StatusText.Text = "核心尚未就绪：" + (_svc.Error ?? "请稍后重试");
            return;
        }
        if (string.IsNullOrWhiteSpace(_path))
        {
            StatusText.Text = "没有生产单路径";
            return;
        }
        var vm = new OrderDetailViewModel(svc);
        vm.Load(_path);
        _detailVm = vm;
        if (vm.State != OrderUiState.Loaded || vm.View is null)
        {
            StatusText.Text = vm.ErrorMessage ?? "读取失败：未知错误";
            return;
        }
        ApplyDetail(vm.View);
    }

    private void ApplyDetail(OrderDetailView view)
    {
        ClearRepro();
        TitleText.Text = view.Title;
        StatusText.Text = view.StatusLine;
        MetaText.Text = view.MetaLine;
        NextActionText.Text = view.NextActionLine;
        LastErrorText.Text = view.LastErrorLine;
        DigestText.Text = view.DigestLine;
        AddressText.Text = view.AddressLine;
        RecipeText.Text = view.RecipeLine;
        Fill(InputsList, view.InputItems());
        Fill(TargetsList, view.TargetItems());
        Fill(GatesList, view.GateItems());
        Fill(RunsList, view.RunItems());
        Fill(HistoryList, view.HistoryItems());
        BuildParamForm();
    }

    // ---- V6-02 干跑（只读预演）：只改 DryRun* 控件，失败/成功都不动原页面 state ----
    private void OnDryRunPlanKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter)
        {
            e.Handled = true;
            RunDryRun();
        }
    }

    private void OnDryRun(object sender, RoutedEventArgs e) => RunDryRun();

    private void RunDryRun()
    {
        var vm = Panels().DryRun;
        vm.Run(_path, DryRunPlanPathBox.Text ?? "");
        DryRunStatusText.Text = vm.StatusText;
        if (vm.ContentVersion == _dryVersion) return;
        _dryVersion = vm.ContentVersion;
        DryRunDigestText.Text = vm.DigestText;
        DryRunSummaryText.Text = vm.SummaryText;
        DryRunSlotDetailText.Text = vm.SlotDetailText;
        Fill(DryRunSlotsList, vm.Slots);
        Fill(DryRunStepsList, vm.Steps);
        Fill(DryRunIssuesList, vm.Issues);
    }

    private void OnDryRunSlotSelected(object sender, SelectionChangedEventArgs e) => ShowDryRunSlotDetail();
    private void OnDryRunSlotClick(object sender, ItemClickEventArgs e) => ShowDryRunSlotDetail();

    private void OnDryRunSlotsKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter)
        {
            e.Handled = true;
            ShowDryRunSlotDetail();
        }
    }

    private void ShowDryRunSlotDetail()
    {
        DryRunSlotDetailText.Text = Panels().DryRun.SlotDetailAt(DryRunSlotsList.SelectedIndex);
    }

    // ---- V6-05 可满足性预检（只读）：只改 CanBuild* 控件；不建 run、不写盘 ----
    private void OnCanBuildToggle(object sender, RoutedEventArgs e)
    {
        var show = CanBuildPanel.Visibility != Visibility.Visible;
        CanBuildPanel.Visibility = show ? Visibility.Visible : Visibility.Collapsed;
        CanBuildToggleButton.Content = show ? "收起可满足性预检（V6-05）" : "展开可满足性预检（V6-05）";
    }

    private void OnCanBuild(object sender, RoutedEventArgs e) => RunCanBuild();

    private void RunCanBuild()
    {
        var vm = Panels().CanBuild;
        vm.Run(_path, DryRunPlanPathBox.Text ?? "", CanBuildInventoryPathBox.Text ?? "");
        CanBuildVerdictText.Text = vm.VerdictText;
        if (vm.ContentVersion == _canBuildVersion) return;
        _canBuildVersion = vm.ContentVersion;
        CanBuildDigestText.Text = vm.DigestText;
        CanBuildSummaryText.Text = vm.SummaryText;
        CanBuildBlockerDetailText.Text = vm.BlockerDetailText;
        CanBuildJumpText.Text = vm.JumpText;
        Fill(CanBuildRequirementsList, vm.RequirementItems);
        Fill(CanBuildBlockersList, vm.BlockerItems);
    }

    private void OnCanBuildBlockerSelected(object sender, SelectionChangedEventArgs e) => ShowCanBuildBlockerDetail(false);
    private void OnCanBuildBlockerClick(object sender, ItemClickEventArgs e) => ShowCanBuildBlockerDetail(true);

    private void OnCanBuildBlockersKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter)
        {
            e.Handled = true;
            ShowCanBuildBlockerDetail(true);
        }
    }

    private static int PtrIndex(string p, int start)
    {
        if (start < 0 || start >= p.Length) return -1;
        var end = p.IndexOf(']', start);
        if (end <= start) return -1;
        return int.TryParse(p.Substring(start, end - start), out var x) ? x : -1;
    }

    private static string JumpLabel(string p)
    {
        if (p.StartsWith("$.plan.slots[")) return "槽位 plan.slots[" + PtrIndex(p, "$.plan.slots[".Length) + "]";
        if (p.StartsWith("$.plan.steps[")) return "步骤 plan.steps[" + PtrIndex(p, "$.plan.steps[".Length) + "]";
        if (p.StartsWith("$.plan.assets[")) return "资产 plan.assets[" + PtrIndex(p, "$.plan.assets[".Length) + "]";
        if (p.StartsWith("$.plan.modules[")) return "模块 plan.modules[" + PtrIndex(p, "$.plan.modules[".Length) + "]";
        if (p.StartsWith("$.order.gates[")) return "门 order.gates[" + PtrIndex(p, "$.order.gates[".Length) + "]";
        if (p.StartsWith("$.order.inputs[")) return "输入 order.inputs[" + PtrIndex(p, "$.order.inputs[".Length) + "]";
        return "相关字段 " + p;
    }

    private void ShowCanBuildBlockerDetail(bool jump)
    {
        var vm = Panels().CanBuild;
        var i = CanBuildBlockersList.SelectedIndex;
        CanBuildBlockerDetailText.Text = vm.BlockerDetailAt(i);
        var p = vm.BlockerPathAt(i);
        if (p is null) { CanBuildJumpText.Text = ""; return; }
        if (!jump) { CanBuildJumpText.Text = "跳到：" + JumpLabel(p) + "（Enter 定位）"; return; }
        // 跳到相关槽/step：干跑列表已有结果时直接选中对应项；资产/模块/门按 pointer 文案定位。
        var idx = -1;
        if (p.StartsWith("$.plan.slots[")) idx = PtrIndex(p, "$.plan.slots[".Length);
        if (p.StartsWith("$.plan.slots[") && idx >= 0 && idx < DryRunSlotsList.Items.Count)
        {
            DryRunSlotsList.SelectedIndex = idx;
            ShowDryRunSlotDetail();
            CanBuildJumpText.Text = "跳到：槽位 plan.slots[" + idx + "] · 已在干跑槽列表定位（" + DryRunSlotsList.Items[idx] + "）";
            return;
        }
        if (p.StartsWith("$.plan.steps[") && idx >= 0 && idx < DryRunStepsList.Items.Count)
        {
            DryRunStepsList.SelectedIndex = idx;
            CanBuildJumpText.Text = "跳到：步骤 plan.steps[" + idx + "] · 已在干跑步骤列表定位";
            return;
        }
        CanBuildJumpText.Text = "跳到：" + JumpLabel(p) + "（按 path 定位；干跑列表未加载时先点「干跑」）";
    }

    // ---- V6-03 装配解释：来源卡（只读；全键盘可达） ----
    private void OnExplain(object sender, RoutedEventArgs e) => LoadExplain();

    private void LoadExplain()
    {
        var vm = Panels().Explain;
        vm.Load(_path);
        ExplainStatusText.Text = vm.StatusText;
        if (vm.ContentVersion == _explainVersion) return;
        _explainVersion = vm.ContentVersion;
        ExplainCardText.Text = vm.CardText;
        ExplainJumpText.Text = vm.JumpText;
        Fill(ExplainFragmentsList, vm.FragmentItems);
        Fill(ExplainLinksList, vm.LinkItems);
    }

    private void OnExplainFragmentSelected(object sender, SelectionChangedEventArgs e) => ShowExplainCardForIndex(ExplainFragmentsList.SelectedIndex);
    private void OnExplainFragmentClick(object sender, ItemClickEventArgs e) => ShowExplainCardForIndex(ExplainFragmentsList.SelectedIndex);

    private void OnExplainFragmentsKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter) { e.Handled = true; ShowExplainCardForIndex(ExplainFragmentsList.SelectedIndex); }
    }

    private void ShowExplainCardForIndex(int i)
    {
        var vm = Panels().Explain;
        var apply = vm.ShowCard(_path, i);
        if (apply == OrderCardApply.None) return;
        ExplainCardText.Text = vm.CardText;
        if (apply != OrderCardApply.Full) return;
        ExplainJumpText.Text = vm.JumpText;
        Fill(ExplainLinksList, vm.LinkItems);
    }

    private void OnExplainLinkSelected(object sender, SelectionChangedEventArgs e) => ShowExplainJumpForIndex(ExplainLinksList.SelectedIndex);

    private void OnExplainLinksKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter) { e.Handled = true; ShowExplainJumpForIndex(ExplainLinksList.SelectedIndex); }
    }

    private void ShowExplainJumpForIndex(int i)
    {
        var text = Panels().Explain.LinkJumpTextAt(i);
        if (text is not null) ExplainJumpText.Text = text;
    }

    private void OnExplainBack(object sender, RoutedEventArgs e)
    {
        ExplainJumpText.Text = "";
        Panels().Explain.ResetJump();
        ExplainFragmentsList.Focus(FocusState.Programmatic);
    }

    // ---------------- V6-09 装配参数：从 param-table 自动生成控件（不手写字段清单） ----------------
    private readonly Dictionary<string, Control> _paramControls = new();
    private string _paramOrderId = "";

    private void BuildParamForm()
    {
        _paramControls.Clear();
        ParamFormPanel.Children.Clear();
        ParamStatusText.Text = "";
        var svc = _svc.Orders;
        if (svc is null) return;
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

    private void OnParamSave(object sender, RoutedEventArgs e)
    {
        var svc = _svc.Orders;
        if (svc is null) { ParamStatusText.Text = "核心尚未就绪"; return; }
        var values = new List<OrderParamInput>();
        foreach (var kv in _paramControls)
        {
            if (kv.Value is ComboBox cb) values.Add(OrderParamInput.ForEnum(kv.Key, cb.SelectedItem as string));
            else if (kv.Value is CheckBox ck) values.Add(OrderParamInput.ForBoolean(kv.Key, ck.IsChecked == true));
            else if (kv.Value is TextBox tb) values.Add(OrderParamInput.ForJson(kv.Key, tb.Text ?? ""));
        }
        var saved = Panels().Param.Save(_paramOrderId, values);
        ParamStatusText.Text = Panels().Param.StatusText;
        if (saved) Load();
    }

    // ---------------- V6-10 一键复现包：导出 / 只读校验 / 全新 root 重建（同一 core op，同一报告/摘要） ----------------
    private void ClearRepro()
    {
        Panels().Repro.Clear();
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

    private void OnReproExport(object sender, RoutedEventArgs e)
    {
        ClearRepro();
        var svc = _svc.Orders;
        if (svc is null) { ReproStatusText.Text = "核心尚未就绪：" + (_svc.Error ?? "请稍后重试"); return; }
        var ok = Panels().Repro.Export(OrderIdText, (ReproOutDirBox.Text ?? "").Trim());
        ApplyRepro();
        if (ok) ReproBundlePathBox.Text = Panels().Repro.BundleDir;
    }

    private void OnReproVerify(object sender, RoutedEventArgs e)
    {
        ClearRepro();
        var svc = _svc.Orders;
        if (svc is null) { ReproStatusText.Text = "核心尚未就绪：" + (_svc.Error ?? "请稍后重试"); return; }
        Panels().Repro.Verify((ReproBundlePathBox.Text ?? "").Trim());
        ApplyRepro();
    }

    private void OnReproRebuild(object sender, RoutedEventArgs e)
    {
        ClearRepro();
        var svc = _svc.Orders;
        if (svc is null) { ReproStatusText.Text = "核心尚未就绪：" + (_svc.Error ?? "请稍后重试"); return; }
        var confirm = ReproConfirmGatesCheck.IsChecked == true;
        Panels().Repro.Rebuild((ReproBundlePathBox.Text ?? "").Trim(), (ReproOutDirBox.Text ?? "").Trim(), confirm);
        ApplyRepro();
    }

    // ---------------- V6-16 运行锁（只读展示 + 显式换锁；与 CLI/MCP 同 core op 同 lock_digest） ----------------
    // 展示绑定：lock_digest / source / lock_path / packages / capabilities / upgrades；升级提示含 semver_relation、
    // incompatible、change=digest_drift；校验含 ok / computed_digest / registry_match / digest_match / normalized /
    // catalog_checked / content_checked / missing / issues；换锁记录含 old_lock_digest / new_lock_digest /
    // change_revision / by / reason / diff.changed(before/after)。只读展示不改锁；显式换锁后提示「请重新 preflight」。
    // JSON 字段访问与文案在 Core 的 OrderLockViewModel + OrderPanelParser，页面只做控件映射。

    private void ClearLock()
    {
        Panels().Lock.Clear();
        LockDigestText.Text = "";
        LockStatusText.Text = "";
        LockPackagesList.Items.Clear();
        LockUpgradesList.Items.Clear();
        LockIssuesList.Items.Clear();
    }

    private void FillLockPackages() => Fill(LockPackagesList, Panels().Lock.PackageItems);
    private void FillLockUpgrades() => Fill(LockUpgradesList, Panels().Lock.UpgradeItems);
    private void FillLockIssues() => Fill(LockIssuesList, Panels().Lock.IssueItems);

    private void ApplyLock()
    {
        var vm = Panels().Lock;
        LockDigestText.Text = vm.DigestText;
        LockStatusText.Text = vm.StatusText;
        FillLockPackages();
        FillLockUpgrades();
        FillLockIssues();
    }

    private bool LockReady()
    {
        var svc = _svc.Orders;
        if (svc is not null && !string.IsNullOrWhiteSpace(OrderIdText)) return true;
        LockStatusText.Text = "核心/订单尚未就绪：" + (_svc.Error ?? "请先载入订单");
        return false;
    }

    private void OnLockShow(object sender, RoutedEventArgs e)
    {
        ClearLock();
        if (!LockReady()) return;
        Panels().Lock.Show(OrderIdText);
        ApplyLock();
    }

    private void OnLockUpgrades(object sender, RoutedEventArgs e)
    {
        ClearLock();
        if (!LockReady()) return;
        Panels().Lock.ShowUpgrades(OrderIdText);
        ApplyLock();
    }

    private void OnLockVerify(object sender, RoutedEventArgs e)
    {
        ClearLock();
        if (!LockReady()) return;
        Panels().Lock.Verify(OrderIdText);
        ApplyLock();
    }

    private void OnLockChangeLatest(object sender, RoutedEventArgs e)
    {
        ClearLock();
        if (!LockReady()) return;
        var reason = (LockReasonBox.Text ?? "").Trim();
        var confirm = LockConfirmCheck.IsChecked == true;
        Panels().Lock.ChangeLatest(OrderIdText, reason, confirm);
        ApplyLock();
    }
}
