using System;
using System.Collections.Generic;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core.Domain.Context;
using NFStudio.CoreClient;
using Windows.System;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-48 上下文装配单 Studio 页（静态面）：经 ContextService 调同一核心 op
/// context-assemble / context-show / context-list / context-verify。
/// 页面展示「AI 当时看到什么」：items（kind/ref/path/digest/text_digest/tokens/full_tokens/included/truncated/order/reason/source）、
/// decisions（included|truncated|dropped、before_tokens→after_tokens、reason）、skipped、token_budget/tokens_used、
/// token_estimate（nf-char-ceil-div4 v1）、context_text、context_digest；按 call_id 回看，verify 列出 issues（NF-CTX-040/041/042/043）。
/// 键盘 AccessKey/Tab/Enter/Escape + 读屏 AutomationProperties.Name/LiveSetting。
/// （本机 WinUI 构建 / UI smoke / 屏幕读屏器未跑，方案 §10 如实登记）。
/// </summary>
public sealed partial class ContextPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private readonly ContextPageViewModel _vm = new();
    public ContextPage()
    {
        InitializeComponent();
    }



    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        _svc = e.Parameter as ServiceGraph ?? _svc;
        base.OnNavigatedTo(e);
        RootText.Text = UxText.Format("UxCode_Context_RootTextFormat",
            _svc.Contexts?.Root ?? UxText.Get("UxCode_Context_RootNotReady"));
    }


    private void OnPageKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Escape && Frame.CanGoBack) { Frame.GoBack(); e.Handled = true; }
    }

    private void OnCallIdKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Enter) { OnShow(sender, e); e.Handled = true; }
    }

    private void ClearOutputs()
    {
        _vm.Clear();
        ErrorText.Text = "";
        VerdictText.Text = "";
        SummaryText.Text = "";
        DigestText.Text = "";
        DecisionsText.Text = "";
        SkippedText.Text = "";
        ContextTextBox.Text = "";
        ItemsList.Items.Clear();
        IssuesList.Items.Clear();
        ResetIssuesStates();
    }

    private void OnClear(object sender, RoutedEventArgs e)
    {
        ClearOutputs();
        HelpText.Visibility = Visibility.Collapsed;
    }

    private int ShowIssues()
    {
        IssuesList.Items.Clear();
        var n = 0;
        foreach (var i in _vm.Issues)
        {
            n++;
            IssuesList.Items.Add("[" + i.Code + "] " + i.Path + " — " + i.Message + " · fix: " + i.Fix);
        }
        if (n == 0) ShowIssuesEmpty(UxText.Get("UxCode_Context_NoIssues")); else ResetIssuesStates();
        return n;
    }

    private void RenderManifest(ContextManifestView m)
    {
        _vm.AcceptManifest(m);
        SummaryText.Text = UxText.Format("UxCode_Context_SummaryFormat", m.Id, m.CallId, m.TaskId,
            m.TokenBudget, m.TokensUsed, m.Strategy, m.TokenEstimate?.Method ?? "", m.TokenEstimate?.Version ?? "",
            m.At, m.By, m.ItemCount, m.SkippedCount);
        DigestText.Text = "context_digest=" + m.ContextDigest + " · task_digest=" + m.TaskDigest + " · id=" + m.Id;
        ItemsList.Items.Clear();
        foreach (var it in m.Items)
        {
            var state = it.Truncated ? "truncated" : (it.Included ? "included" : "dropped");
            ItemsList.Items.Add("#" + it.Order + " [" + it.Kind + "] " + it.Ref + " · " + state +
                " · tokens=" + it.Tokens + "/" + it.FullTokens + " · reason=" + it.Reason + " · source=" + it.Source +
                " · path=" + it.Path + " · digest=" + it.Digest + " · text_digest=" + it.TextDigest);
        }
        var dl = new List<string>();
        foreach (var d in m.Decisions)
        {
            dl.Add("  " + d.ItemRef + ": " + d.Action + " · before_tokens=" + d.BeforeTokens + " → after_tokens=" + d.AfterTokens + " · reason=" + d.Reason);
        }
        DecisionsText.Text = dl.Count == 0 ? UxText.Get("UxCode_Context_NoDecisions") : string.Join("\n", dl);
        var sl = new List<string>();
        foreach (var s in m.Skipped)
        {
            sl.Add("  " + s.Field + " · kind=" + s.Kind + " · id=" + s.Id + " · reason=" + s.Reason + " · path=" + s.Path + " · digest=" + s.Digest);
        }
        SkippedText.Text = sl.Count == 0 ? UxText.Get("UxCode_Context_NoSkipped") : string.Join("\n", sl);
        ContextTextBox.Text = m.ContextText;
        var cid = m.CallId;
        if (cid.Length > 0 && LookupCallIdBox.Text.Trim().Length == 0) LookupCallIdBox.Text = cid;
    }

    private void OnAssemble(object sender, RoutedEventArgs e)
    {
        if (_svc.Contexts is null) { ErrorText.Text = UxText.Format("UxCode_Context_ServiceNotReadyFormat", _svc.Error ?? UxText.Get("UxCode_Context_TryAgainLater")); return; }
        ClearOutputs();
        if (!long.TryParse((BudgetBox.Text ?? "").Trim(), out var budget) || budget < 0)
        {
            ErrorText.Text = UxText.Get("UxCode_Context_BudgetInvalidError");
            VerdictText.Text = UxText.Get("UxCode_Context_AssembleRejectedBudgetStatus");
            return;
        }
        var res = _svc.Contexts.Assemble(CallIdBox.Text, TaskIdBox.Text, TaskJsonBox.Text, budget, RefsJsonBox.Text, AtBox.Text, ByBox.Text);
        if (res.Error is not null || ContextViewParser.Manifest(res) is not { } m) { ErrorText.Text = Err(res); VerdictText.Text = UxText.Get("UxCode_Context_AssembleRejectedStatus"); return; }
        RenderManifest(m);
        VerdictText.Text = UxText.Format("UxCode_Context_AssembledFormat", m.CallId, m.TokensUsed, m.TokenBudget, m.ContextDigest);
        ShowIssues();
    }

    private void OnShow(object sender, RoutedEventArgs e)
    {
        if (_svc.Contexts is null) { ErrorText.Text = UxText.Format("UxCode_Context_ServiceNotReadyFormat", _svc.Error ?? UxText.Get("UxCode_Context_TryAgainLater")); return; }
        ClearOutputs();
        var res = _svc.Contexts.Show(LookupCallIdBox.Text);
        if (res.Error is not null || ContextViewParser.Manifest(res) is not { } m) { ErrorText.Text = Err(res); VerdictText.Text = UxText.Get("UxCode_Context_ShowFailedStatus"); return; }
        RenderManifest(m);
        VerdictText.Text = UxText.Format("UxCode_Context_ShowOkFormat", m.CallId);
        ShowIssues();
    }

    private void OnList(object sender, RoutedEventArgs e)
    {
        if (_svc.Contexts is null) { ErrorText.Text = UxText.Format("UxCode_Context_ServiceNotReadyFormat", _svc.Error ?? UxText.Get("UxCode_Context_TryAgainLater")); return; }
        ClearOutputs();
        var res = _svc.Contexts.List();
        if (res.Error is not null || ContextViewParser.Listing(res) is not { } r) { ErrorText.Text = Err(res); return; }
        _vm.AcceptList(r);
        ItemsList.Items.Clear();
        foreach (var m in r.Manifests)
        {
            ItemsList.Items.Add(m.CallId + " · id=" + m.Id + " · task=" + m.TaskId + " · tokens=" + m.TokensUsed + "/" + m.TokenBudget +
                " · items=" + m.ItemCount + " · included=" + m.IncludedCount + " · truncated=" + m.TruncatedCount + " · dropped=" + m.DroppedCount +
                " · context_digest=" + m.ContextDigest + " · at=" + m.At + " · by=" + m.By);
        }
        SummaryText.Text = UxText.Format("UxCode_Context_ListSummaryFormat", r.Count, r.InvalidCount, r.ListDigest);
        DigestText.Text = "list_digest=" + r.ListDigest;
        var lines = new List<string>();
        foreach (var i in r.Invalid)
        {
            lines.Add("  [INVALID] " + i.Path + " " + i.Code + ": " + i.Message + " · fix: " + i.Fix);
        }
        IssuesList.Items.Clear();
        if (lines.Count == 0) ShowInvalidEmpty(UxText.Get("UxCode_Context_NoInvalid")); else { ResetIssuesStates(); foreach (var l in lines) IssuesList.Items.Add(l); }
        VerdictText.Text = UxText.Get("UxCode_Context_ListStatus");
    }

    private void RenderVerify(ContextVerifyView r)
    {
        _vm.AcceptVerify(r);
        var lines = new List<string> { "verify ok=" + r.Ok + " · checked=" + r.Checked + " · verify_digest=" + r.VerifyDigest };
        foreach (var m in r.Manifests)
        {
            lines.Add("  " + (m.Ok ? "OK" : "BAD") + " " + m.Path + " · call_id=" + m.CallId + " · context_digest=" + m.ContextDigest);
        }
        DigestText.Text = string.Join("\n", lines);
        var n = ShowIssues();
        VerdictText.Text = n == 0 ? UxText.Get("UxCode_Context_VerifyPassedStatus") : UxText.Format("UxCode_Context_VerifyFailedFormat", n);
    }

    private void OnVerify(object sender, RoutedEventArgs e)
    {
        if (_svc.Contexts is null) { ErrorText.Text = UxText.Format("UxCode_Context_ServiceNotReadyFormat", _svc.Error ?? UxText.Get("UxCode_Context_TryAgainLater")); return; }
        ClearOutputs();
        var res = _svc.Contexts.Verify(LookupCallIdBox.Text);
        if (res.Error is not null || ContextViewParser.Verify(res) is not { } r) { ErrorText.Text = Err(res); return; }
        RenderVerify(r);
    }

    private void OnVerifyAll(object sender, RoutedEventArgs e)
    {
        if (_svc.Contexts is null) { ErrorText.Text = UxText.Format("UxCode_Context_ServiceNotReadyFormat", _svc.Error ?? UxText.Get("UxCode_Context_TryAgainLater")); return; }
        ClearOutputs();
        var res = _svc.Contexts.Verify(null);
        if (res.Error is not null || ContextViewParser.Verify(res) is not { } r) { ErrorText.Text = Err(res); return; }
        RenderVerify(r);
    }

    private void OnSelectContext(object sender, RoutedEventArgs e)
    {
        ContextTextBox.Focus(FocusState.Programmatic);
        ContextTextBox.SelectAll();
        VerdictText.Text = UxText.Get("UxCode_Context_SelectAllStatus");
    }

    private void OnToggleWrap(object sender, RoutedEventArgs e)
    {
        ContextTextBox.TextWrapping = ContextTextBox.TextWrapping == TextWrapping.Wrap ? TextWrapping.NoWrap : TextWrapping.Wrap;
        VerdictText.Text = UxText.Format("UxCode_Context_WrapToggledFormat", ContextTextBox.TextWrapping == TextWrapping.Wrap ? UxText.Get("UxCode_Context_WrapOn") : UxText.Get("UxCode_Context_WrapOff"));
    }

    private void OnHelp(object sender, RoutedEventArgs e)
    {
        HelpText.Visibility = HelpText.Visibility == Visibility.Visible ? Visibility.Collapsed : Visibility.Visible;
        VerdictText.Text = UxText.Get("UxCode_Context_HelpStatus");
    }

    private void OnFocusAssemble(object sender, RoutedEventArgs e) => CallIdBox.Focus(FocusState.Programmatic);
    private void OnFocusLookup(object sender, RoutedEventArgs e) => LookupCallIdBox.Focus(FocusState.Programmatic);
}
