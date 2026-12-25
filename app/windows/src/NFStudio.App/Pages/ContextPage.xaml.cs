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
        RootText.Text = "数据根：" + (_svc.Contexts?.Root ?? "(未就绪)") +
            " · context-show/list/verify 只读不写；context-assemble 是唯一写 op（fs_write + capability edit + consent），保存 <root>/context-manifests/<call_id>.json；同 call_id 同 context_digest 幂等，不同内容 NF-CTX-005 冲突零写";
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
        if (n == 0) IssuesList.Items.Add("（无 issue）");
        return n;
    }

    private void RenderManifest(ContextManifestView m)
    {
        _vm.AcceptManifest(m);
        SummaryText.Text = "上下文清单 id=" + m.Id + " · call_id=" + m.CallId + " · task_id=" + m.TaskId +
            "\n  token_budget=" + m.TokenBudget + " · tokens_used=" + m.TokensUsed + " · strategy=" + m.Strategy +
            " · token_estimate=" + (m.TokenEstimate?.Method ?? "") + " v" + (m.TokenEstimate?.Version ?? "") + " · at=" + m.At + " · by=" + m.By +
            " · items=" + m.ItemCount + " · skipped=" + m.SkippedCount;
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
        DecisionsText.Text = dl.Count == 0 ? "（无 decisions）" : string.Join("\n", dl);
        var sl = new List<string>();
        foreach (var s in m.Skipped)
        {
            sl.Add("  " + s.Field + " · kind=" + s.Kind + " · id=" + s.Id + " · reason=" + s.Reason + " · path=" + s.Path + " · digest=" + s.Digest);
        }
        SkippedText.Text = sl.Count == 0 ? "（无 skipped）" : string.Join("\n", sl);
        ContextTextBox.Text = m.ContextText;
        var cid = m.CallId;
        if (cid.Length > 0 && LookupCallIdBox.Text.Trim().Length == 0) LookupCallIdBox.Text = cid;
    }

    private void OnAssemble(object sender, RoutedEventArgs e)
    {
        if (_svc.Contexts is null) { ErrorText.Text = "上下文服务未就绪：" + (_svc.Error ?? "请稍后重试"); return; }
        ClearOutputs();
        if (!long.TryParse((BudgetBox.Text ?? "").Trim(), out var budget) || budget < 0)
        {
            ErrorText.Text = "[NF-CTX-001] token_budget 必须是非负整数（必填；0 合法=全部 dropped；无默认无界预算）· 修复：在 token_budget 输入框填 0..2000000 的整数 · path=$.token_budget";
            VerdictText.Text = "装配被拒绝（缺/坏预算，零写）";
            return;
        }
        var res = _svc.Contexts.Assemble(CallIdBox.Text, TaskIdBox.Text, TaskJsonBox.Text, budget, RefsJsonBox.Text, AtBox.Text, ByBox.Text);
        if (res.Error is not null || ContextViewParser.Manifest(res) is not { } m) { ErrorText.Text = Err(res); VerdictText.Text = "装配被拒绝（零写）"; return; }
        RenderManifest(m);
        VerdictText.Text = "已保存上下文清单：context-assemble call_id=" + m.CallId + " → context-manifests/" + m.CallId + ".json · tokens_used=" + m.TokensUsed + "/" + m.TokenBudget + " · context_digest=" + m.ContextDigest;
        ShowIssues();
    }

    private void OnShow(object sender, RoutedEventArgs e)
    {
        if (_svc.Contexts is null) { ErrorText.Text = "上下文服务未就绪：" + (_svc.Error ?? "请稍后重试"); return; }
        ClearOutputs();
        var res = _svc.Contexts.Show(LookupCallIdBox.Text);
        if (res.Error is not null || ContextViewParser.Manifest(res) is not { } m) { ErrorText.Text = Err(res); VerdictText.Text = "查看失败（该 call_id 无清单或被改）"; return; }
        RenderManifest(m);
        VerdictText.Text = "AI 当时看到什么（call_id=" + m.CallId + "）：items / decisions / skipped / context_text 均来自保存的清单快照；被改清单会以 NF-CTX-040/041/042 拒绝";
        ShowIssues();
    }

    private void OnList(object sender, RoutedEventArgs e)
    {
        if (_svc.Contexts is null) { ErrorText.Text = "上下文服务未就绪：" + (_svc.Error ?? "请稍后重试"); return; }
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
        SummaryText.Text = "上下文清单 " + r.Count + " 份 · invalid=" + r.InvalidCount + " · list_digest=" + r.ListDigest;
        DigestText.Text = "list_digest=" + r.ListDigest;
        var lines = new List<string>();
        foreach (var i in r.Invalid)
        {
            lines.Add("  [INVALID] " + i.Path + " " + i.Code + ": " + i.Message + " · fix: " + i.Fix);
        }
        IssuesList.Items.Clear();
        if (lines.Count == 0) IssuesList.Items.Add("（无 invalid）"); else foreach (var l in lines) IssuesList.Items.Add(l);
        VerdictText.Text = "清单列表（只读）：坏/被改/文件名与 call_id 不符的清单进 invalid，不静默跳过";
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
        VerdictText.Text = n == 0 ? "核验通过：schema、context_digest/id 复算、tokens_used==estimate(context_text)<=token_budget、items/decisions 对齐全部一致" : "核验不过：" + n + " 条 issue（NF-CTX-040 被改 / 041 结构 / 042 JSON 坏 / 043 不自洽 / 004 缺失）";
    }

    private void OnVerify(object sender, RoutedEventArgs e)
    {
        if (_svc.Contexts is null) { ErrorText.Text = "上下文服务未就绪：" + (_svc.Error ?? "请稍后重试"); return; }
        ClearOutputs();
        var res = _svc.Contexts.Verify(LookupCallIdBox.Text);
        if (res.Error is not null || ContextViewParser.Verify(res) is not { } r) { ErrorText.Text = Err(res); return; }
        RenderVerify(r);
    }

    private void OnVerifyAll(object sender, RoutedEventArgs e)
    {
        if (_svc.Contexts is null) { ErrorText.Text = "上下文服务未就绪：" + (_svc.Error ?? "请稍后重试"); return; }
        ClearOutputs();
        var res = _svc.Contexts.Verify(null);
        if (res.Error is not null || ContextViewParser.Verify(res) is not { } r) { ErrorText.Text = Err(res); return; }
        RenderVerify(r);
    }

    private void OnSelectContext(object sender, RoutedEventArgs e)
    {
        ContextTextBox.Focus(FocusState.Programmatic);
        ContextTextBox.SelectAll();
        VerdictText.Text = "已全选 context_text（AI 当时看到的文本）；可复制审阅";
    }

    private void OnToggleWrap(object sender, RoutedEventArgs e)
    {
        ContextTextBox.TextWrapping = ContextTextBox.TextWrapping == TextWrapping.Wrap ? TextWrapping.NoWrap : TextWrapping.Wrap;
        VerdictText.Text = "上下文文本换行已切换：" + (ContextTextBox.TextWrapping == TextWrapping.Wrap ? "自动换行" : "不换行（横向滚动）");
    }

    private void OnHelp(object sender, RoutedEventArgs e)
    {
        HelpText.Visibility = HelpText.Visibility == Visibility.Visible ? Visibility.Collapsed : Visibility.Visible;
        VerdictText.Text = "口径：token_estimate=nf-char-ceil-div4 v1（ceil(Unicode 字符数/4)，空串=0）；tokens_used=ceil(context_text 字符数/4) <= token_budget；strategy=priority-v1（constraint → evidence → block → document，同 kind 收集顺序）；context_digest 不含 call_id/at/by/id；id=ctx_<digest[:16]>";
    }

    private void OnFocusAssemble(object sender, RoutedEventArgs e) => CallIdBox.Focus(FocusState.Programmatic);
    private void OnFocusLookup(object sender, RoutedEventArgs e) => LookupCallIdBox.Focus(FocusState.Programmatic);
}
