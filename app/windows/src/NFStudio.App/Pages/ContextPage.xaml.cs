using System;
using System.Collections.Generic;
using System.Text.Json.Nodes;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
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
public sealed partial class ContextPage : Page
{
    public ContextPage()
    {
        InitializeComponent();
    }

    private static string S(JsonNode? n)
    {
        if (n is null) return "";
        try { return n.GetValue<string>() ?? ""; } catch { return n.ToJsonString(); }
    }

    private static string Err(CoreResponse r) =>
        "[" + (r.Error?.Code ?? "NF-E") + "] " + (r.Error?.Message ?? "核心调用失败") +
        " · 修复：" + (r.Error?.Fix ?? "检查输入与数据根") +
        (string.IsNullOrWhiteSpace(r.Error?.Path) ? "" : " · path=" + r.Error!.Path);

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        base.OnNavigatedTo(e);
        RootText.Text = "数据根：" + (AppServices.Contexts?.Root ?? "(未就绪)") +
            " · context-show/list/verify 只读不写；context-assemble 是唯一写 op（fs_write + capability edit + consent），保存 <root>/context-manifests/<call_id>.json；同 call_id 同 context_digest 幂等，不同内容 NF-CTX-005 冲突零写";
    }

    private void OnBack(object sender, RoutedEventArgs e)
    {
        if (Frame.CanGoBack) Frame.GoBack();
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

    private int ShowIssues(JsonNode? issues)
    {
        IssuesList.Items.Clear();
        var n = 0;
        if (issues is JsonArray arr)
        {
            foreach (var node in arr)
            {
                if (node is not JsonObject i) continue;
                n++;
                IssuesList.Items.Add("[" + S(i["code"]) + "] " + S(i["path"]) + " — " + S(i["message"]) + " · fix: " + S(i["fix"]));
            }
        }
        if (n == 0) IssuesList.Items.Add("（无 issue）");
        return n;
    }

    private void RenderManifest(JsonObject m)
    {
        var items = m["items"] as JsonArray;
        var decisions = m["decisions"] as JsonArray;
        var skipped = m["skipped"] as JsonArray;
        var te = m["token_estimate"] as JsonObject;
        SummaryText.Text = "上下文清单 id=" + S(m["id"]) + " · call_id=" + S(m["call_id"]) + " · task_id=" + S(m["task_id"]) +
            "\n  token_budget=" + S(m["token_budget"]) + " · tokens_used=" + S(m["tokens_used"]) + " · strategy=" + S(m["strategy"]) +
            " · token_estimate=" + S(te?["method"]) + " v" + S(te?["version"]) + " · at=" + S(m["at"]) + " · by=" + S(m["by"]) +
            " · items=" + (items?.Count ?? 0) + " · skipped=" + (skipped?.Count ?? 0);
        DigestText.Text = "context_digest=" + S(m["context_digest"]) + " · task_digest=" + S(m["task_digest"]) + " · id=" + S(m["id"]);
        ItemsList.Items.Clear();
        if (items is not null)
        {
            foreach (var node in items)
            {
                if (node is not JsonObject it) continue;
                var state = S(it["truncated"]) == "true" ? "truncated" : (S(it["included"]) == "true" ? "included" : "dropped");
                ItemsList.Items.Add("#" + S(it["order"]) + " [" + S(it["kind"]) + "] " + S(it["ref"]) + " · " + state +
                    " · tokens=" + S(it["tokens"]) + "/" + S(it["full_tokens"]) + " · reason=" + S(it["reason"]) + " · source=" + S(it["source"]) +
                    " · path=" + S(it["path"]) + " · digest=" + S(it["digest"]) + " · text_digest=" + S(it["text_digest"]));
            }
        }
        var dl = new List<string>();
        if (decisions is not null)
        {
            foreach (var node in decisions)
            {
                if (node is not JsonObject d) continue;
                dl.Add("  " + S(d["item_ref"]) + ": " + S(d["action"]) + " · before_tokens=" + S(d["before_tokens"]) + " → after_tokens=" + S(d["after_tokens"]) + " · reason=" + S(d["reason"]));
            }
        }
        DecisionsText.Text = dl.Count == 0 ? "（无 decisions）" : string.Join("\n", dl);
        var sl = new List<string>();
        if (skipped is not null)
        {
            foreach (var node in skipped)
            {
                if (node is not JsonObject s) continue;
                sl.Add("  " + S(s["field"]) + " · kind=" + S(s["kind"]) + " · id=" + S(s["id"]) + " · reason=" + S(s["reason"]) + " · path=" + S(s["path"]) + " · digest=" + S(s["digest"]));
            }
        }
        SkippedText.Text = sl.Count == 0 ? "（无 skipped）" : string.Join("\n", sl);
        ContextTextBox.Text = S(m["context_text"]);
        var cid = S(m["call_id"]);
        if (cid.Length > 0 && LookupCallIdBox.Text.Trim().Length == 0) LookupCallIdBox.Text = cid;
    }

    private void OnAssemble(object sender, RoutedEventArgs e)
    {
        if (AppServices.Contexts is null) { ErrorText.Text = "上下文服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        ClearOutputs();
        if (!long.TryParse((BudgetBox.Text ?? "").Trim(), out var budget) || budget < 0)
        {
            ErrorText.Text = "[NF-CTX-001] token_budget 必须是非负整数（必填；0 合法=全部 dropped；无默认无界预算）· 修复：在 token_budget 输入框填 0..2000000 的整数 · path=$.token_budget";
            VerdictText.Text = "装配被拒绝（缺/坏预算，零写）";
            return;
        }
        var res = AppServices.Contexts.Assemble(CallIdBox.Text, TaskIdBox.Text, TaskJsonBox.Text, budget, RefsJsonBox.Text, AtBox.Text, ByBox.Text);
        if (res.Error is not null || res.Result is not JsonObject m) { ErrorText.Text = Err(res); VerdictText.Text = "装配被拒绝（零写）"; return; }
        RenderManifest(m);
        VerdictText.Text = "已保存上下文清单：context-assemble call_id=" + S(m["call_id"]) + " → context-manifests/" + S(m["call_id"]) + ".json · tokens_used=" + S(m["tokens_used"]) + "/" + S(m["token_budget"]) + " · context_digest=" + S(m["context_digest"]);
        ShowIssues(null);
    }

    private void OnShow(object sender, RoutedEventArgs e)
    {
        if (AppServices.Contexts is null) { ErrorText.Text = "上下文服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        ClearOutputs();
        var res = AppServices.Contexts.Show(LookupCallIdBox.Text);
        if (res.Error is not null || res.Result is not JsonObject m) { ErrorText.Text = Err(res); VerdictText.Text = "查看失败（该 call_id 无清单或被改）"; return; }
        RenderManifest(m);
        VerdictText.Text = "AI 当时看到什么（call_id=" + S(m["call_id"]) + "）：items / decisions / skipped / context_text 均来自保存的清单快照；被改清单会以 NF-CTX-040/041/042 拒绝";
        ShowIssues(null);
    }

    private void OnList(object sender, RoutedEventArgs e)
    {
        if (AppServices.Contexts is null) { ErrorText.Text = "上下文服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        ClearOutputs();
        var res = AppServices.Contexts.List();
        if (res.Error is not null || res.Result is not JsonObject r) { ErrorText.Text = Err(res); return; }
        ItemsList.Items.Clear();
        if (r["manifests"] is JsonArray ma)
        {
            foreach (var node in ma)
            {
                if (node is not JsonObject m) continue;
                ItemsList.Items.Add(S(m["call_id"]) + " · id=" + S(m["id"]) + " · task=" + S(m["task_id"]) + " · tokens=" + S(m["tokens_used"]) + "/" + S(m["token_budget"]) +
                    " · items=" + S(m["item_count"]) + " · included=" + S(m["included_count"]) + " · truncated=" + S(m["truncated_count"]) + " · dropped=" + S(m["dropped_count"]) +
                    " · context_digest=" + S(m["context_digest"]) + " · at=" + S(m["at"]) + " · by=" + S(m["by"]));
            }
        }
        SummaryText.Text = "上下文清单 " + S(r["count"]) + " 份 · invalid=" + ((r["invalid"] as JsonArray)?.Count ?? 0) + " · list_digest=" + S(r["list_digest"]);
        DigestText.Text = "list_digest=" + S(r["list_digest"]);
        var lines = new List<string>();
        if (r["invalid"] is JsonArray ia)
        {
            foreach (var node in ia)
            {
                if (node is not JsonObject i) continue;
                lines.Add("  [INVALID] " + S(i["path"]) + " " + S(i["code"]) + ": " + S(i["message"]) + " · fix: " + S(i["fix"]));
            }
        }
        IssuesList.Items.Clear();
        if (lines.Count == 0) IssuesList.Items.Add("（无 invalid）"); else foreach (var l in lines) IssuesList.Items.Add(l);
        VerdictText.Text = "清单列表（只读）：坏/被改/文件名与 call_id 不符的清单进 invalid，不静默跳过";
    }

    private void RenderVerify(JsonObject r)
    {
        var lines = new List<string> { "verify ok=" + S(r["ok"]) + " · checked=" + S(r["checked"]) + " · verify_digest=" + S(r["verify_digest"]) };
        if (r["manifests"] is JsonArray ma)
        {
            foreach (var node in ma)
            {
                if (node is not JsonObject m) continue;
                lines.Add("  " + (S(m["ok"]) == "true" ? "OK" : "BAD") + " " + S(m["path"]) + " · call_id=" + S(m["call_id"]) + " · context_digest=" + S(m["context_digest"]));
            }
        }
        DigestText.Text = string.Join("\n", lines);
        var n = ShowIssues(r["issues"]);
        VerdictText.Text = n == 0 ? "核验通过：schema、context_digest/id 复算、tokens_used==estimate(context_text)<=token_budget、items/decisions 对齐全部一致" : "核验不过：" + n + " 条 issue（NF-CTX-040 被改 / 041 结构 / 042 JSON 坏 / 043 不自洽 / 004 缺失）";
    }

    private void OnVerify(object sender, RoutedEventArgs e)
    {
        if (AppServices.Contexts is null) { ErrorText.Text = "上下文服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        ClearOutputs();
        var res = AppServices.Contexts.Verify(LookupCallIdBox.Text);
        if (res.Error is not null || res.Result is not JsonObject r) { ErrorText.Text = Err(res); return; }
        RenderVerify(r);
    }

    private void OnVerifyAll(object sender, RoutedEventArgs e)
    {
        if (AppServices.Contexts is null) { ErrorText.Text = "上下文服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        ClearOutputs();
        var res = AppServices.Contexts.Verify(null);
        if (res.Error is not null || res.Result is not JsonObject r) { ErrorText.Text = Err(res); return; }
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
