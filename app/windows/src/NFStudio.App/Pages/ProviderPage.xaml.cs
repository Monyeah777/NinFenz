using System;
using System.Collections.Generic;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core.Domain.Provider;
using NFStudio.CoreClient;
using Windows.System;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-50 供应商能力卡 / 模型无关路由 Studio 页（静态面）：经 ProviderService 调同一核心 op
/// provider-card-list/show/validate/save、route-plan/save/show/list/verify、provider-needs-attach。
/// 页面展示：能力卡（LOCAL/ONLINE、capabilities、context_limit、cost、privacy_level、offline、limits、stats、provider_digest）、
/// 路由候选表（全列 local+online、eligible、chosen、score、met、missing 缺项、why）、chosen/null、
/// 缺项原因（缺能力/上下文不足/隐私不足/不能离线/超成本/不可用）、plan_digest/catalog/stale 复核。
/// 键盘 AccessKey/Tab/Enter/Escape + 读屏 AutomationProperties.Name/LiveSetting。
/// A-02：读/展示路径全部经 Domain/Provider 的 typed view/parser/VM；页面不碰 JSON 节点。
/// （本机 WinUI 构建 / UI smoke / 屏幕读屏器未跑，方案 §10 如实登记）。
/// </summary>
public sealed partial class ProviderPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private ProviderPageViewModel? _vm;
    private readonly List<ProviderCardView> _providers = new();
    private readonly List<ProviderCandidateView> _candidates = new();
    private readonly List<ProviderPlanRowView> _plans = new();

    public ProviderPage()
    {
        InitializeComponent();
    }



    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        _svc = e.Parameter as ServiceGraph ?? _svc;
        _vm = _svc.Providers is null ? null : new ProviderPageViewModel(_svc.Providers);
        base.OnNavigatedTo(e);
        RootText.Text = UxText.Format("UxCode_Provider_RootTextFormat",
            _svc.Providers?.Root ?? UxText.Get("UxCode_Provider_RootNotReady"));
    }


    private void OnPageKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Escape && Frame.CanGoBack) { Frame.GoBack(); e.Handled = true; }
    }

    private void OnProviderIdKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Enter) { OnShow(sender, e); e.Handled = true; }
    }

    private void OnNeedsKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Enter) { OnPlan(sender, e); e.Handled = true; }
    }

    private void OnPlanIdKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Enter) { OnShowPlan(sender, e); e.Handled = true; }
    }

    private void ClearOutputs()
    {
        ErrorText.Text = "";
        ProviderSummaryText.Text = "";
        CardSummaryText.Text = "";
        LocalOnlineText.Text = "";
        ChosenText.Text = "";
        PlanDigestText.Text = "";
        CandidateDetailText.Text = "";
        VerifyText.Text = "";
        AttachSummaryText.Text = "";
        CandidateList.Items.Clear();
        _candidates.Clear();
        MissingList.Items.Clear();
        InvalidList.Items.Clear();
        PlanList.Items.Clear();
        _plans.Clear();
        ResetCandidateState();
        ResetMissingState();
    }

    private void OnClear(object sender, RoutedEventArgs e)
    {
        ClearOutputs();
        HelpText.Visibility = Visibility.Collapsed;
    }

    private void RenderCard(ProviderCardView c, bool prefix = false)
    {
        CardSummaryText.Text = ProviderText.Card(c, prefix);
    }

    private void OnList(object sender, RoutedEventArgs e)
    {
        if (_svc.Providers is null || _vm is null) { ErrorText.Text = UxText.Format("UxCode_Provider_ServiceNotReadyFormat", _svc.Error ?? UxText.Get("UxCode_Provider_TryAgainLater")); return; }
        ClearOutputs();
        ProviderCall<ProviderListView> call = _vm.List();
        if (call.Response.Error is not null || call.Value is not { } r) { ErrorText.Text = Err(call.Response); return; }
        ProviderList.Items.Clear();
        _providers.Clear();
        foreach (var p in r.Providers)
        {
            _providers.Add(p);
            ProviderList.Items.Add(ProviderText.ListLine(p));
        }
        ProviderSummaryText.Text = ProviderText.ListSummary(r);
        foreach (var i in r.Invalid) InvalidList.Items.Add(ProviderText.InvalidLine(i));
    }

    private void OnProviderSelected(object sender, SelectionChangedEventArgs e)
    {
        var idx = ProviderList.SelectedIndex;
        if (idx >= 0 && idx < _providers.Count) ProviderIdBox.Text = _providers[idx].Id;
    }

    private void OnShow(object sender, RoutedEventArgs e)
    {
        if (_svc.Providers is null || _vm is null) { ErrorText.Text = UxText.Format("UxCode_Provider_ServiceNotReadyFormat", _svc.Error ?? UxText.Get("UxCode_Provider_TryAgainLater")); return; }
        ErrorText.Text = "";
        var call = _vm.Show(ProviderIdBox.Text);
        if (call.Response.Error is not null || call.Value is not { } c) { ErrorText.Text = Err(call.Response); CardSummaryText.Text = UxText.Get("UxCode_Provider_ShowFailedStatus"); return; }
        RenderCard(c);
    }

    private void OnValidate(object sender, RoutedEventArgs e)
    {
        if (_svc.Providers is null || _vm is null) { ErrorText.Text = UxText.Format("UxCode_Provider_ServiceNotReadyFormat", _svc.Error ?? UxText.Get("UxCode_Provider_TryAgainLater")); return; }
        ErrorText.Text = "";
        var json = CardJsonBox.Text.Trim();
        ProviderCall<ProviderValidateView> call = json.Length > 0 ? _vm.Validate(json, null) : _vm.Validate(null, ProviderIdBox.Text);
        if (call.Response.Error is not null || call.Value is not { } r) { ErrorText.Text = Err(call.Response); return; }
        var lines = new List<string> { ProviderText.ValidateHeader(r) };
        if (r.Card is { } card) RenderCard(card);
        foreach (var i in r.Issues) lines.Add(ProviderText.IssueLine(i));
        ProviderSummaryText.Text = string.Join("\n", lines);
    }

    private void OnSaveCard(object sender, RoutedEventArgs e)
    {
        if (_svc.Providers is null || _vm is null) { ErrorText.Text = UxText.Format("UxCode_Provider_ServiceNotReadyFormat", _svc.Error ?? UxText.Get("UxCode_Provider_TryAgainLater")); return; }
        ErrorText.Text = "";
        if (CardJsonBox.Text.Trim().Length == 0) { ErrorText.Text = UxText.Get("UxCode_Provider_CardJsonRequiredError"); return; }
        var call = _vm.SaveCard(CardJsonBox.Text);
        if (call.Response.Error is not null || call.Value is not { } c) { ErrorText.Text = Err(call.Response); return; }
        RenderCard(c);
        ProviderSummaryText.Text = ProviderText.CardSaved(c);
    }

    private void RenderPlan(ProviderPlanView r)
    {
        LocalOnlineText.Text = ProviderText.PlanCounts(r);
        ChosenText.Text = ProviderText.Chosen(r);
        PlanDigestText.Text = ProviderText.PlanDigest(r);
        CandidateList.Items.Clear();
        MissingList.Items.Clear();
        InvalidList.Items.Clear();
        _candidates.Clear();
        foreach (var c in r.Candidates)
        {
            _candidates.Add(c);
            CandidateList.Items.Add(ProviderText.CandidateLine(c));
            foreach (var m in c.Missing) MissingList.Items.Add(ProviderText.MissingLine(c, m));
        }
        if (CandidateList.Items.Count == 0) ShowCandidateEmpty(UxText.Get("UxCode_Provider_NoCandidateCards")); else ResetCandidateState();
        if (MissingList.Items.Count == 0) ShowMissingEmpty(UxText.Get("UxCode_Provider_NoMissingNeeds")); else ResetMissingState();
        foreach (var i in r.InvalidProviders) InvalidList.Items.Add(ProviderText.InvalidLine(i));
        if (CandidateList.Items.Count > 0 && _candidates.Count > 0) CandidateList.SelectedIndex = 0;
        else CandidateDetailText.Text = "";
    }

    private void OnPlan(object sender, RoutedEventArgs e)
    {
        if (_svc.Providers is null || _vm is null) { ErrorText.Text = UxText.Format("UxCode_Provider_ServiceNotReadyFormat", _svc.Error ?? UxText.Get("UxCode_Provider_TryAgainLater")); return; }
        ClearOutputs();
        if (NeedsBox.Text.Trim().Length == 0 && RequestBox.Text.Trim().Length == 0)
        {
            ErrorText.Text = UxText.Get("UxCode_Provider_NeedsJsonRequiredError");
            return;
        }
        var call = NeedsBox.Text.Trim().Length > 0 ? _vm.Plan(NeedsBox.Text) : _vm.PlanFromRequest(RequestBox.Text);
        if (call.Response.Error is not null || call.Value is not { } r) { ErrorText.Text = Err(call.Response); return; }
        RenderPlan(r);
        if (PlanIdBox.Text.Trim().Length == 0) PlanIdBox.Text = r.Id;
    }

    private void OnSavePlan(object sender, RoutedEventArgs e)
    {
        if (_svc.Providers is null || _vm is null) { ErrorText.Text = UxText.Format("UxCode_Provider_ServiceNotReadyFormat", _svc.Error ?? UxText.Get("UxCode_Provider_TryAgainLater")); return; }
        ErrorText.Text = "";
        if (NeedsBox.Text.Trim().Length == 0) { ErrorText.Text = UxText.Get("UxCode_Provider_SavePlanNeedsRequiredError"); return; }
        var call = _vm.SavePlan(NeedsBox.Text);
        if (call.Response.Error is not null || call.Value is not { } r) { ErrorText.Text = Err(call.Response); return; }
        RenderPlan(r);
        AttachSummaryText.Text = ProviderText.PlanSaved(r);
        PlanIdBox.Text = r.Id;
    }

    private void OnShowPlan(object sender, RoutedEventArgs e)
    {
        if (_svc.Providers is null || _vm is null) { ErrorText.Text = UxText.Format("UxCode_Provider_ServiceNotReadyFormat", _svc.Error ?? UxText.Get("UxCode_Provider_TryAgainLater")); return; }
        ErrorText.Text = "";
        if (PlanIdBox.Text.Trim().Length == 0) { ErrorText.Text = UxText.Get("UxCode_Provider_PlanIdRequiredError"); return; }
        var call = _vm.ShowPlan(PlanIdBox.Text);
        if (call.Response.Error is not null || call.Value is not { } r) { ErrorText.Text = Err(call.Response); return; }
        RenderPlan(r);
    }

    private void OnListPlans(object sender, RoutedEventArgs e)
    {
        if (_svc.Providers is null || _vm is null) { ErrorText.Text = UxText.Format("UxCode_Provider_ServiceNotReadyFormat", _svc.Error ?? UxText.Get("UxCode_Provider_TryAgainLater")); return; }
        ErrorText.Text = "";
        var call = _vm.ListPlans();
        if (call.Response.Error is not null || call.Value is not { } r) { ErrorText.Text = Err(call.Response); return; }
        PlanList.Items.Clear();
        _plans.Clear();
        foreach (var p in r.Plans)
        {
            _plans.Add(p);
            PlanList.Items.Add(ProviderText.PlanRowLine(p));
        }
        VerifyText.Text = ProviderText.PlanListSummary(r);
        foreach (var i in r.Invalid) InvalidList.Items.Add(ProviderText.PlanInvalidLine(i));
    }

    private void OnPlanSelected(object sender, SelectionChangedEventArgs e)
    {
        var idx = PlanList.SelectedIndex;
        if (idx >= 0 && idx < _plans.Count) PlanIdBox.Text = _plans[idx].Id;
    }

    private void OnCandidateSelected(object sender, SelectionChangedEventArgs e)
    {
        var idx = CandidateList.SelectedIndex;
        if (idx < 0 || idx >= _candidates.Count) { CandidateDetailText.Text = ""; return; }
        CandidateDetailText.Text = ProviderText.CandidateDetail(_candidates[idx]);
    }

    private void OnVerify(object sender, RoutedEventArgs e)
    {
        if (_svc.Providers is null || _vm is null) { ErrorText.Text = UxText.Format("UxCode_Provider_ServiceNotReadyFormat", _svc.Error ?? UxText.Get("UxCode_Provider_TryAgainLater")); return; }
        ErrorText.Text = "";
        var json = PlanJsonBox.Text.Trim();
        ProviderCall<ProviderVerifyView> call = json.Length > 0 ? _vm.Verify(null, json) : _vm.Verify(PlanIdBox.Text, null);
        if (call.Response.Error is not null || call.Value is not { } r) { ErrorText.Text = Err(call.Response); return; }
        VerifyText.Text = ProviderText.Verify(r);
    }

    private void OnAttach(object sender, RoutedEventArgs e)
    {
        if (_svc.Providers is null || _vm is null) { ErrorText.Text = UxText.Format("UxCode_Provider_ServiceNotReadyFormat", _svc.Error ?? UxText.Get("UxCode_Provider_TryAgainLater")); return; }
        ErrorText.Text = "";
        AttachSummaryText.Text = "";
        var tid = TaskIdBox.Text.Trim();
        var rp = RecipePathBox.Text.Trim();
        if (tid.Length == 0 && rp.Length == 0) { ErrorText.Text = UxText.Get("UxCode_Provider_AttachTargetRequiredError"); return; }
        if (NeedsBox.Text.Trim().Length == 0) { ErrorText.Text = UxText.Get("UxCode_Provider_AttachNeedsRequiredError"); return; }
        var target = tid.Length > 0 ? "task" : "recipe";
        ProviderCall<ProviderAttachView> call = _vm.AttachNeeds(target, tid.Length > 0 ? tid : null, tid.Length > 0 ? null : rp,
            NeedsBox.Text, ConfirmCheck.IsChecked == true, ReasonBox.Text);
        if (call.Response.Error is not null || call.Value is not { } r) { ErrorText.Text = Err(call.Response); return; }
        AttachSummaryText.Text = ProviderText.AttachSummary(r);
        if (r.TargetKind == "task" && r.TargetId != r.PreviousTargetId) TaskIdBox.Text = r.TargetId;
    }

    private void OnHelp(object sender, RoutedEventArgs e)
    {
        HelpText.Visibility = HelpText.Visibility == Visibility.Visible ? Visibility.Collapsed : Visibility.Visible;
        VerifyText.Text = UxText.Get("UxCode_Provider_HelpText");
    }
}
