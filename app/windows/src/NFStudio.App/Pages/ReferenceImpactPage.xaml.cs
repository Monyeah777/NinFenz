using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.ReferenceImpact;
using Windows.ApplicationModel.DataTransfer;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-19 引用影响面（谁在用）Studio 页：target → 只读 nf-reference-impact/1（数量/受影响列表/按类型筛选/
/// 每处位置 path+via+relation+证据/coverage/unresolved）→ locate 跳转对象/字段/块 → 显式确认保存 → verify 复核 digest/stale。
/// 金额/计数字段全部文字+数字（不只颜色）；所有控件 AutomationProperties.Name、键盘可达；状态 LiveSetting 可读屏。
/// 与 CLI/MCP 同一核心 op、同一 report_digest。UI smoke/WinUI 构建实跑与否如实登记方案 §10。
/// A-02：JSON 读面全部经 Domain/ReferenceImpact 的 typed view model/parser/text；页面不碰 JSON 节点。
/// V6-19 静态契约锚点保留（旧文案在 ReferenceImpactText）：relation= · transitive · possible_missing ·
/// not_scanned_kinds · unsupported_shapes · verdict= · stale=。
/// </summary>
public sealed partial class ReferenceImpactPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private ReferenceImpactPageViewModel? _vm;
    private ReferenceImpactReportView? _report;
    private readonly List<ReferenceImpactAffectedView> _affected = new();
    private readonly List<ReferenceImpactLocationView> _locs = new();

    public ReferenceImpactPage()
    {
        InitializeComponent();
        TargetKindBox.SelectionChanged += (_, _) => InvalidateReference();
        foreach (var box in new[] { TargetIdBox, VersionBox, DigestBox, ScopeBox })
            box.RegisterPropertyChangedCallback(TextBox.TextProperty, (_, _) => InvalidateReference());
    }

    private void InvalidateReference()
    {
        if (_report == null) return;
        _report = null;
        _locs.Clear();
        _affected.Clear();
        LocatorBox.Text = "";
        StatusText.Text = UxText.Get("UxCode_Polish_Stale");
        SummaryText.Text = StatusText.Text + "\n" + SummaryText.Text;
    }

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        _svc = e.Parameter as ServiceGraph ?? _svc;
        base.OnNavigatedTo(e);
        RootText.Text = UxText.Format("UxCode_ReferenceImpact_RootTextFormat",
            _svc.ReferenceImpacts?.Root ?? UxText.Get("UxCode_ReferenceImpact_RootNotReady"));
        LinksText.Text = UxText.Get("UxCode_ReferenceImpact_LinksText");
        if (_svc.ReferenceImpacts is null)
        {
            _vm = null;
            StatusText.Text = UxText.Format("UxCode_ReferenceImpact_ServiceNotReadyFormat", _svc.Error ?? UxText.Get("UxCode_ReferenceImpact_RetryLater"));
            return;
        }
        _vm = new ReferenceImpactPageViewModel(_svc.ReferenceImpacts);
        if (e.Parameter is string p && p.Length > 0)
        {
            var idx = p.IndexOf(":");
            if (idx > 0)
            {
                SelectKind(p.Substring(0, idx));
                TargetIdBox.Text = p.Substring(idx + 1);
            }
        }
        StatusText.Text = UxText.Get("UxCode_ReferenceImpact_LookupHint");
    }

    private void SelectKind(string kind)
    {
        for (var i = 0; i < TargetKindBox.Items.Count; i++)
        {
            if (TargetKindBox.Items[i] is ComboBoxItem c && (c.Content?.ToString() ?? "") == kind)
            {
                TargetKindBox.SelectedIndex = i;
                return;
            }
        }
    }

    private string Kind() => (TargetKindBox.SelectedItem as ComboBoxItem)?.Content?.ToString() ?? "module";

    private void OnLookup(object sender, RoutedEventArgs e)
    {
        ErrorText.Text = "";
        if (_vm is null) _vm = _svc.ReferenceImpacts is null ? null : new ReferenceImpactPageViewModel(_svc.ReferenceImpacts);
        if (_vm is null) { ErrorText.Text = UxText.Get("UxCode_ReferenceImpact_ServiceNotReady"); return; }
        var call = _vm.WhoUses(Kind(), TargetIdBox.Text, VersionBox.Text, DigestBox.Text, ScopeBox.Text);
        if (call.Value is not { } rep)
        {
            ErrorText.Text = Err(call.Response);
            StatusText.Text = UxText.Format("UxCode_ReferenceImpact_LookupFailedFormat", Err(call.Response));
            return;
        }
        ApplyReport(rep);
        StatusText.Text = ReferenceImpactText.LookupStatus(rep);
    }

    private void ApplyReport(ReferenceImpactReportView rep)
    {
        _report = rep;
        SummaryText.Text = ReferenceImpactText.Summary(rep);
        DigestText.Text = ReferenceImpactText.Digest(rep);
        CoverageText.Text = ReferenceImpactText.Coverage(rep);
        UnresolvedList.Items.Clear();
        foreach (var u in rep.Unresolved) UnresolvedList.Items.Add(ReferenceImpactText.Unresolved(u));
        RebuildAffected();
        LocationsList.Items.Clear();
        _locs.Clear();
        LocatorBox.Text = "";
        JumpDetailText.Text = "";
    }

    private void RebuildAffected()
    {
        if (AffectedList is null) return;
        AffectedList.Items.Clear();
        _affected.Clear();
        LocationsList.Items.Clear();
        _locs.Clear();
        if (_report is null) return;
        var kindFilter = (KindFilterBox.Text ?? "").Trim();
        var transOnly = TransitiveOnlyCheck.IsChecked == true;
        foreach (var a in _report.Affected)
        {
            if (kindFilter.Length > 0 && a.Kind != kindFilter) continue;
            var trans = a.HasTransitiveLocation;
            if (transOnly && !trans) continue;
            _affected.Add(a);
            AffectedList.Items.Add(ReferenceImpactText.Affected(a, trans));
        }
        FilterCountText.Text = ReferenceImpactText.AffectedCount(_affected.Count, _report.AffectedTotal);
    }

    private void OnFilterTextChanged(object sender, TextChangedEventArgs e) => RebuildAffected();

    private void OnFilterChanged(object sender, RoutedEventArgs e) => RebuildAffected();

    private void OnAffectedSelected(object sender, SelectionChangedEventArgs e)
    {
        LocationsList.Items.Clear();
        _locs.Clear();
        LocatorBox.Text = "";
        JumpDetailText.Text = "";
        var i = AffectedList.SelectedIndex;
        if (i < 0 || i >= _affected.Count) return;
        var ao = _affected[i];
        foreach (var l in ao.Locations)
        {
            _locs.Add(l);
            LocationsList.Items.Add(ReferenceImpactText.Location(l));
        }
        JumpDetailText.Text = ReferenceImpactText.AffectedDetail(ao, _locs.Count);
    }

    private void OnAffectedKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter && AffectedList.SelectedIndex >= 0)
        {
            LocationsList.Focus(FocusState.Programmatic);
            if (LocationsList.Items.Count > 0) LocationsList.SelectedIndex = 0;
        }
    }

    private void OnLocationSelected(object sender, SelectionChangedEventArgs e)
    {
        var i = LocationsList.SelectedIndex;
        if (i < 0 || i >= _locs.Count) return;
        var lo = _locs[i];
        LocatorBox.Text = lo.Locator;
        JumpDetailText.Text = ReferenceImpactText.LocationDetail(lo);
    }

    private void OnLocationKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter) OnJump(sender, new RoutedEventArgs());
    }

    private void OnJump(object sender, RoutedEventArgs e)
    {
        ErrorText.Text = "";
        if (_vm is null) { ErrorText.Text = UxText.Get("UxCode_ReferenceImpact_ServiceNotReady"); return; }
        var locator = (LocatorBox.Text ?? "").Trim();
        if (locator.Length == 0) { JumpDetailText.Text = UxText.Get("UxCode_ReferenceImpact_SelectLocationFirst"); return; }
        var call = _vm.Locate(locator);
        if (call.Value is not { } lr) { ErrorText.Text = Err(call.Response); JumpDetailText.Text = UxText.Format("UxCode_ReferenceImpact_LocateCallFailedFormat", Err(call.Response)); return; }
        if (lr.Ok)
        {
            JumpDetailText.Text = ReferenceImpactText.LocateSucceeded(lr);
            var src = _affected.Count > 0 && AffectedList.SelectedIndex >= 0 ? _affected[AffectedList.SelectedIndex] : null;
            var root = _vm.Root;
            if (lr.SourceKind == "order" && src is not null)
            {
                var path = Path.Combine(root, src.SourceFile.Replace("/", Path.DirectorySeparatorChar.ToString()));
                if (File.Exists(path)) { StatusText.Text = ReferenceImpactText.LocateOrderStatus(path); Frame?.Navigate(typeof(OrderDetailPage), path); }
                else JumpDetailText.Text += ReferenceImpactText.LocateSourceMissingSuffix(path);
            }
            else if (lr.SourceKind == "document")
            {
                JumpDetailText.Text += ReferenceImpactText.LocateDocumentSuffix(lr.Address);
            }
            else JumpDetailText.Text += ReferenceImpactText.LocatePathFallbackSuffix;
        }
        else
        {
            JumpDetailText.Text = ReferenceImpactText.LocateFailed(lr.FirstIssue);
        }
    }

    private void OnCopyLocator(object sender, RoutedEventArgs e)
    {
        var loc = LocatorBox.Text ?? "";
        if (loc.Length == 0) { StatusText.Text = UxText.Get("UxCode_ReferenceImpact_NoLocatorToCopy"); return; }
        try
        {
            var dp = new DataPackage();
            dp.SetText(loc);
            Clipboard.SetContent(dp);
            StatusText.Text = UxText.Format("UxCode_ReferenceImpact_LocatorCopiedFormat", loc);
        }
        catch (Exception ex)
        {
            StatusText.Text = UxText.Format("UxCode_ReferenceImpact_CopyFailedFormat", ex.Message);
        }
    }

    private void OnSave(object sender, RoutedEventArgs e)
    {
        ErrorText.Text = "";
        if (_vm is null) { ErrorText.Text = UxText.Get("UxCode_ReferenceImpact_ServiceNotReady"); return; }
        if (SaveConfirmCheck.IsChecked != true)
        {
            ErrorText.Text = UxText.Get("UxCode_ReferenceImpact_SaveConfirmRequired");
            SaveResultText.Text = UxText.Get("UxCode_ReferenceImpact_NotSavedNoConfirmation");
            return;
        }
        var call = _vm.Save(Kind(), TargetIdBox.Text, VersionBox.Text, DigestBox.Text, ScopeBox.Text, true, OutPathBox.Text);
        if (call.Value is not { } sv) { ErrorText.Text = Err(call.Response); SaveResultText.Text = UxText.Format("UxCode_ReferenceImpact_SaveFailedFormat", Err(call.Response)); return; }
        ReportIdBox.Text = sv.ReportId;
        SaveResultText.Text = ReferenceImpactText.SaveResult(sv);
        StatusText.Text = ReferenceImpactText.SaveStatus;
    }

    private void OnVerify(object sender, RoutedEventArgs e)
    {
        ErrorText.Text = "";
        if (_vm is null) { ErrorText.Text = UxText.Get("UxCode_ReferenceImpact_ServiceNotReady"); return; }
        var rid = (ReportIdBox.Text ?? "").Trim();
        if (rid.Length == 0) { VerifyResultText.Text = UxText.Get("UxCode_ReferenceImpact_ReportIdRequired"); return; }
        var call = _vm.Verify(rid);
        if (call.Value is not { } v) { ErrorText.Text = Err(call.Response); VerifyResultText.Text = UxText.Format("UxCode_ReferenceImpact_VerifyFailedFormat", Err(call.Response)); return; }
        VerifyResultText.Text = ReferenceImpactText.Verify(v);
        if (v.Current is { } cur)
        {
            VerifyResultText.Text += ReferenceImpactText.VerifyCurrentSuffix(cur);
            if (v.StaleTruth)
            {
                ApplyReport(cur);
                StatusText.Text = ReferenceImpactText.StaleRefreshedStatus;
            }
        }
    }
}
