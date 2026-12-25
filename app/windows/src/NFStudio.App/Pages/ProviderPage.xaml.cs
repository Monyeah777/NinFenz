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
        RootText.Text = "数据根：" + (_svc.Providers?.Root ?? "(未就绪)") +
            " · provider-card-list/show/validate、route-plan/show/list/verify 只读不写；provider-card-save / route-save / provider-needs-attach 是写 op（fs_write + capability edit + consent；attach-needs 还要 confirm+reason）；不联网、不调用真实 provider；换 provider 不改 task/recipe 做法或摘要";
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
        if (_svc.Providers is null || _vm is null) { ErrorText.Text = "能力卡服务未就绪：" + (_svc.Error ?? "请稍后重试"); return; }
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
        if (_svc.Providers is null || _vm is null) { ErrorText.Text = "能力卡服务未就绪：" + (_svc.Error ?? "请稍后重试"); return; }
        ErrorText.Text = "";
        var call = _vm.Show(ProviderIdBox.Text);
        if (call.Response.Error is not null || call.Value is not { } c) { ErrorText.Text = Err(call.Response); CardSummaryText.Text = "查看失败（能力卡不存在或被改）"; return; }
        RenderCard(c);
    }

    private void OnValidate(object sender, RoutedEventArgs e)
    {
        if (_svc.Providers is null || _vm is null) { ErrorText.Text = "能力卡服务未就绪：" + (_svc.Error ?? "请稍后重试"); return; }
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
        if (_svc.Providers is null || _vm is null) { ErrorText.Text = "能力卡服务未就绪：" + (_svc.Error ?? "请稍后重试"); return; }
        ErrorText.Text = "";
        if (CardJsonBox.Text.Trim().Length == 0) { ErrorText.Text = "请先在能力卡 JSON 输入框填写 nf-provider-capability/1 能力卡"; return; }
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
        if (CandidateList.Items.Count == 0) CandidateList.Items.Add("（无 provider 能力卡；先用 provider-card-save 保存本地/在线能力卡）");
        if (MissingList.Items.Count == 0) MissingList.Items.Add("（无缺项：候选满足全部 needs，或没有候选）");
        foreach (var i in r.InvalidProviders) InvalidList.Items.Add(ProviderText.InvalidLine(i));
        if (CandidateList.Items.Count > 0 && _candidates.Count > 0) CandidateList.SelectedIndex = 0;
        else CandidateDetailText.Text = "";
    }

    private void OnPlan(object sender, RoutedEventArgs e)
    {
        if (_svc.Providers is null || _vm is null) { ErrorText.Text = "能力卡服务未就绪：" + (_svc.Error ?? "请稍后重试"); return; }
        ClearOutputs();
        if (NeedsBox.Text.Trim().Length == 0 && RequestBox.Text.Trim().Length == 0)
        {
            ErrorText.Text = "请填 needs JSON（required_capabilities/min_context_tokens/min_privacy_level/requires_offline/max_cost），或 nf-routing-request/1 JSON";
            return;
        }
        var call = NeedsBox.Text.Trim().Length > 0 ? _vm.Plan(NeedsBox.Text) : _vm.PlanFromRequest(RequestBox.Text);
        if (call.Response.Error is not null || call.Value is not { } r) { ErrorText.Text = Err(call.Response); return; }
        RenderPlan(r);
        if (PlanIdBox.Text.Trim().Length == 0) PlanIdBox.Text = r.Id;
    }

    private void OnSavePlan(object sender, RoutedEventArgs e)
    {
        if (_svc.Providers is null || _vm is null) { ErrorText.Text = "能力卡服务未就绪：" + (_svc.Error ?? "请稍后重试"); return; }
        ErrorText.Text = "";
        if (NeedsBox.Text.Trim().Length == 0) { ErrorText.Text = "保存路线计划需要 needs JSON（NeedsBox）"; return; }
        var call = _vm.SavePlan(NeedsBox.Text);
        if (call.Response.Error is not null || call.Value is not { } r) { ErrorText.Text = Err(call.Response); return; }
        RenderPlan(r);
        AttachSummaryText.Text = ProviderText.PlanSaved(r);
        PlanIdBox.Text = r.Id;
    }

    private void OnShowPlan(object sender, RoutedEventArgs e)
    {
        if (_svc.Providers is null || _vm is null) { ErrorText.Text = "能力卡服务未就绪：" + (_svc.Error ?? "请稍后重试"); return; }
        ErrorText.Text = "";
        if (PlanIdBox.Text.Trim().Length == 0) { ErrorText.Text = "请填 plan_id（rp_…）或先计算/列出计划"; return; }
        var call = _vm.ShowPlan(PlanIdBox.Text);
        if (call.Response.Error is not null || call.Value is not { } r) { ErrorText.Text = Err(call.Response); return; }
        RenderPlan(r);
    }

    private void OnListPlans(object sender, RoutedEventArgs e)
    {
        if (_svc.Providers is null || _vm is null) { ErrorText.Text = "能力卡服务未就绪：" + (_svc.Error ?? "请稍后重试"); return; }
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
        if (_svc.Providers is null || _vm is null) { ErrorText.Text = "能力卡服务未就绪：" + (_svc.Error ?? "请稍后重试"); return; }
        ErrorText.Text = "";
        var json = PlanJsonBox.Text.Trim();
        ProviderCall<ProviderVerifyView> call = json.Length > 0 ? _vm.Verify(null, json) : _vm.Verify(PlanIdBox.Text, null);
        if (call.Response.Error is not null || call.Value is not { } r) { ErrorText.Text = Err(call.Response); return; }
        VerifyText.Text = ProviderText.Verify(r);
    }

    private void OnAttach(object sender, RoutedEventArgs e)
    {
        if (_svc.Providers is null || _vm is null) { ErrorText.Text = "能力卡服务未就绪：" + (_svc.Error ?? "请稍后重试"); return; }
        ErrorText.Text = "";
        AttachSummaryText.Text = "";
        var tid = TaskIdBox.Text.Trim();
        var rp = RecipePathBox.Text.Trim();
        if (tid.Length == 0 && rp.Length == 0) { ErrorText.Text = "挂接 needs 需要 task_id（st_…）或 recipe_path（root 内相对路径）"; return; }
        if (NeedsBox.Text.Trim().Length == 0) { ErrorText.Text = "挂接 needs 需要 needs JSON（NeedsBox 只含能力/上下文/隐私/离线/成本）"; return; }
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
        VerifyText.Text = "口径：隐私顺序 public<organization<private<local_only；eligible=missing 为空；missing 逐项 need/value/required/actual/message；score=100+privacy_rank*10+(offline?10)+(local?10)+min(20,floor((context_limit-min_context_tokens)/1024))-min(20,cost.amount)-(degraded?5)；chosen=eligible 中 score 降序→cost 升序→context_limit 降序→provider_id 升序第一；无合格→chosen=null 不静默 fallback；无效卡→blocked=true chosen=null；plan_digest 不含 id/source/plan_digest；catalog_digest 覆盖每次 provider_id+provider_digest。";
    }
}
