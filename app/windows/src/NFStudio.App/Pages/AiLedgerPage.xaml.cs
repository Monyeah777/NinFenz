using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.Json.Nodes;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.CoreClient;
using Windows.System;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-52 AI 运行史料 Studio 页（静态面）：经 AiLedgerService 调同一核心 op：
/// ai-ledger-append / ai-ledger-history / ai-ledger-trace / ai-ledger-verify / ai-ledger-export。
/// 页面展示：史料列表（按对象/路径/摘要/任务/候选/动作筛选）、追源详情（subject 活文件 / task / context manifest+proof /
/// provider 能力卡 / candidate / action / acceptance accepted_by）、账本复核（被改 ok=false + issues）、导出 JSON/CSV（file_sha256/export_digest/manifest）。
/// 键盘 AccessKey/Tab/Enter/Escape + 读屏 AutomationProperties.Name/LiveSetting。
/// （本机 WinUI 构建 / UI smoke / 屏幕读屏器未跑，方案 §10 如实登记。）
/// </summary>
public sealed partial class AiLedgerPage : Page
{
    private readonly List<JsonObject> _records = new();

    public AiLedgerPage()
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
        RootText.Text = "数据根：" + (AppServices.AiLedger?.Root ?? "(未就绪)") +
            " · ai-ledger-history/trace/verify 只读不写；ai-ledger-append / ai-ledger-export 是写 op（fs_write + capability edit + consent；还需 confirm=true + 非空 reason）；账本被改 fail-closed；导出不改原对象";
    }

    private void OnBack(object sender, RoutedEventArgs e)
    {
        if (Frame.CanGoBack) Frame.GoBack();
    }

    private void OnPageKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Escape && Frame.CanGoBack) { Frame.GoBack(); e.Handled = true; }
    }

    private void OnObjectKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Enter) { OnHistory(sender, e); e.Handled = true; }
    }

    private void OnRecordKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Enter) { OnTrace(sender, e); e.Handled = true; }
    }

    private void ShowError(CoreResponse r)
    {
        var msg = Err(r);
        ErrorText.Text = msg;
        FailureReasonText.Text = "失败原因与修复：" + msg;
        AutomationProperties.SetName(FailureReasonText, "失败原因与修复：" + msg);
    }

    private void ClearErrors()
    {
        ErrorText.Text = "";
        FailureReasonText.Text = "";
    }

    private void OnClear(object sender, RoutedEventArgs e)
    {
        ErrorText.Text = "";
        FailureReasonText.Text = "";
        AppendResultText.Text = "";
        HistoryText.Text = "";
        TraceText.Text = "";
        VerifyText.Text = "";
        ExportText.Text = "";
        HistoryList.Items.Clear();
        _records.Clear();
        AutomationProperties.SetName(FailureReasonText, "失败原因与修复：已清空；未删除账本，未修改数据根或原对象");
    }

    private void OnHelp(object sender, RoutedEventArgs e)
    {
        HelpText.Visibility = HelpText.Visibility == Visibility.Visible ? Visibility.Collapsed : Visibility.Visible;
        AutomationProperties.SetName(HelpText, "帮助已切换；AI 运行史料 append-only 账本；同对象多记录按时间；追源一跳回查上下文与接受人；缺失状态不伪造");
    }

    private static string RecordLine(JsonObject r)
    {
        var subject = r["subject"] as JsonObject;
        var prov = r["provider"] as JsonObject;
        var usage = r["usage"] as JsonObject;
        var acc = r["acceptance"] as JsonObject;
        var source = r["source"] as JsonObject;
        var aids = r["action_ids"] is JsonArray aa ? "[" + string.Join(",", aa.Select(x => S(x))) + "]" : "[]";
        return "#" + S(r["ledger_seq"]) + " " + S(r["id"]) + " · at=" + S(r["at"]) +
            " · subject=" + S(subject?["kind"]) + ":" + S(subject?["id"]) + " (" + S(subject?["path"]) + ")" +
            " · before=" + S(subject?["digest_before"]) + " → after=" + S(subject?["digest_after"]) +
            " · provider=" + S(prov?["id"]) + "(" + S(prov?["kind"]) + ") card=" + S(prov?["card_id"]) + "/" + S(prov?["card_digest"]) +
            " · model=" + S(r["model"]) + " · prompt_version=" + S(r["prompt_version"]) +
            " · context_manifest_id=" + S(r["context_manifest_id"]) + " context_digest=" + S(r["context_digest"]) +
            " · tokens=" + S(usage?["prompt_tokens"]) + "/" + S(usage?["completion_tokens"]) + "/" + S(usage?["total_tokens"]) +
            " cost=" + S(usage?["cost"]) + " " + S(usage?["unit"]) + " src=" + S(usage?["source"]) +
            " · output_digest=" + S(r["output_digest"]) + " · task_id=" + S(r["task_id"]) + " task_digest=" + S(r["task_digest"]) +
            " · candidate_id=" + S(r["candidate_id"]) + " action_ids=" + aids +
            " · accepted_by=" + S(acc?["accepted_by"]) + " accepted_at=" + S(acc?["accepted_at"]) + " acceptance_digest=" + S(acc?["acceptance_digest"]) +
            " · source=" + S(source?["kind"]) + ":" + S(source?["id"]) + " " + S(source?["path"]) +
            " · record_digest=" + S(r["record_digest"]);
    }

    // ---------------------------------------------------------------- append

    private void OnAppend(object sender, RoutedEventArgs e)
    {
        if (AppServices.AiLedger is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var r = AppServices.AiLedger.Append(SourceKindBox.Text ?? "", SourceIdBox.Text ?? "", AppendConfirmCheck.IsChecked == true, AppendReasonBox.Text ?? "");
        if (!r.Ok) { AppendResultText.Text = "追加史料失败（fail-closed 零写）：" + Err(r); ShowError(r); return; }
        var c = r.StructuredContent;
        AppendResultText.Text = (S(c?["added"]) == "true" || S(c?["already"]) == "true"
                ? (S(c?["already"]) == "true" ? "同来源同内容已有史料（幂等 already=true）" : "已追加史料记录")
                : "史料回执") +
            "：record_id=" + S(c?["record_id"]) + " · seq=" + S(c?["seq"]) + " · count=" + S(c?["count"]) +
            " · ledger_digest=" + S(c?["ledger_digest"]) + " · head_digest=" + S(c?["head_digest"]) +
            " · append_digest=" + S(c?["append_digest"]) + "\n" + RecordLine(c?["record"] as JsonObject ?? new JsonObject());
        ClearErrors();
        AutomationProperties.SetName(AppendResultText, AppendResultText.Text);
    }

    // ---------------------------------------------------------------- history

    private void OnHistory(object sender, RoutedEventArgs e)
    {
        if (AppServices.AiLedger is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var r = AppServices.AiLedger.History(ObjectBox.Text ?? "", KindBox.Text ?? "", IdBox.Text ?? "", PathBox.Text ?? "",
            PathPrefixBox.Text ?? "", DigestBox.Text ?? "", TaskIdBox.Text ?? "", CandidateIdBox.Text ?? "", ActionIdBox.Text ?? "");
        if (!r.Ok) { HistoryText.Text = "查询史料失败：" + Err(r); ShowError(r); return; }
        var c = r.StructuredContent;
        HistoryText.Text = "史料 " + S(c?["count"]) + "/" + S(c?["total"]) + " 条 · ledger_digest=" + S(c?["ledger_digest"]) +
            " · head_digest=" + S(c?["head_digest"]) + " · list_digest=" + S(c?["list_digest"]) +
            " · filters=" + (c?["selection"]?.ToJsonString() ?? "{}");
        HistoryList.Items.Clear();
        _records.Clear();
        if (c?["records"] is JsonArray arr)
        {
            foreach (var x in arr)
            {
                if (x is not JsonObject o) continue;
                _records.Add(o);
                var subject = o["subject"] as JsonObject;
                var prov = o["provider"] as JsonObject;
                var acc = o["acceptance"] as JsonObject;
                HistoryList.Items.Add("#" + S(o["ledger_seq"]) + " · " + S(o["id"]) + " · " + S(o["at"]) + " · " +
                    S(subject?["kind"]) + ":" + S(subject?["id"]) + " · " + S(prov?["id"]) + "/" + S(o["model"]) +
                    " · accepted_by=" + S(acc?["accepted_by"]) + " · " + S(o["record_digest"]));
            }
        }
        ClearErrors();
        AutomationProperties.SetName(HistoryText, HistoryText.Text);
    }

    private void OnHistorySelected(object sender, SelectionChangedEventArgs e)
    {
        var i = HistoryList.SelectedIndex;
        if (i >= 0 && i < _records.Count)
        {
            RecordIdBox.Text = S(_records[i]["id"]);
            TraceText.Text = RecordLine(_records[i]);
        }
    }

    // ---------------------------------------------------------------- trace

    private void OnTrace(object sender, RoutedEventArgs e)
    {
        if (AppServices.AiLedger is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var r = AppServices.AiLedger.Trace(RecordIdBox.Text ?? "", ObjectBox.Text ?? "", KindBox.Text ?? "", IdBox.Text ?? "",
            PathBox.Text ?? "", PathPrefixBox.Text ?? "", DigestBox.Text ?? "", TaskIdBox.Text ?? "", CandidateIdBox.Text ?? "", ActionIdBox.Text ?? "");
        if (!r.Ok) { TraceText.Text = "追源失败：" + Err(r); ShowError(r); return; }
        var c = r.StructuredContent;
        var lines = new List<string>
        {
            "追源 " + S(c?["count"]) + " 条 · ledger_digest=" + S(c?["ledger_digest"]) + " · head_digest=" + S(c?["head_digest"]) + " · trace_digest=" + S(c?["trace_digest"]),
        };
        if (c?["items"] is JsonArray items)
        {
            foreach (var x in items)
            {
                if (x is not JsonObject it) continue;
                var rec = it["record"] as JsonObject;
                var ledger = it["ledger"] as JsonObject;
                var live = it["subject_live"] as JsonObject;
                var task = it["task"] as JsonObject;
                var ctx = it["context"] as JsonObject;
                var prov = it["provider"] as JsonObject;
                lines.Add("记录 " + S(it["record_id"]) + " · ledger seq=" + S(ledger?["seq"]) + " verified=" + S(ledger?["verified"]) + " entry_digest=" + S(ledger?["entry_digest"]) +
                    " · trace_digest=" + S(it["trace_digest"]));
                lines.Add("  subject_live: exists=" + S(live?["exists"]) + " path=" + S(live?["path"]) + " digest=" + S(live?["digest"]) + " matches_recorded_after=" + S(live?["matches_digest_after"]));
                lines.Add("  task: status=" + S(task?["status"]) + " task_id=" + S(task?["task_id"]) + " task_digest=" + S(task?["task_digest"]) + " actual=" + S(task?["actual_digest"]) + " path=" + S(task?["path"]));
                lines.Add("  context: status=" + S(ctx?["status"]) + " manifest_id=" + S(ctx?["context_manifest_id"]) + " call_id=" + S(ctx?["call_id"]) +
                    " context_digest=" + S(ctx?["context_digest"]) + " digest_matches=" + S(ctx?["digest_matches"]) +
                    " manifest_path=" + S(ctx?["manifest_path"]) + " manifest_digest=" + S(ctx?["manifest_digest"]) + " · proof=" + S(ctx?["proof"]));
                lines.Add("  provider: status=" + S(prov?["status"]) + " provider_id=" + S(prov?["provider_id"]) + " kind=" + S(prov?["kind"]) +
                    " card_id=" + S(prov?["card_id"]) + " card_digest=" + S(prov?["card_digest"]) + " actual=" + S(prov?["actual_digest"]) + " path=" + S(prov?["path"]));
                lines.Add("  candidate: " + (it["candidate"]?.ToJsonString() ?? "-"));
                lines.Add("  action: " + (it["action"]?.ToJsonString() ?? "-"));
                lines.Add("  acceptance: " + (it["acceptance"]?.ToJsonString() ?? "-"));
                if (rec is not null) lines.Add("  record: " + RecordLine(rec));
            }
        }
        TraceText.Text = string.Join("\n", lines);
        ClearErrors();
        AutomationProperties.SetName(TraceText, TraceText.Text);
    }

    // ---------------------------------------------------------------- verify

    private void OnVerify(object sender, RoutedEventArgs e)
    {
        if (AppServices.AiLedger is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var r = AppServices.AiLedger.Verify();
        if (!r.Ok) { VerifyText.Text = "账本复核失败：" + Err(r); ShowError(r); return; }
        var c = r.StructuredContent;
        var lines = new List<string>
        {
            "账本复核 ok=" + S(c?["ok"]) + " · count=" + S(c?["count"]) +
            " · ledger_digest=" + S(c?["ledger_digest"]) + " · recomputed_ledger_digest=" + S(c?["recomputed_ledger_digest"]) +
            " · head_digest=" + S(c?["head_digest"]) + " · recomputed_head_digest=" + S(c?["recomputed_head_digest"]) +
            " · verify_digest=" + S(c?["verify_digest"]),
        };
        if (c?["issues"] is JsonArray issues)
        {
            foreach (var x in issues)
            {
                if (x is not JsonObject it) continue;
                lines.Add("[ISSUE] " + S(it["code"]) + " @ " + S(it["path"]) + ": " + S(it["message"]) + " · fix: " + S(it["fix"]));
            }
        }
        VerifyText.Text = string.Join("\n", lines);
        ClearErrors();
        AutomationProperties.SetName(VerifyText, VerifyText.Text);
    }

    // ---------------------------------------------------------------- export

    private void OnExport(object sender, RoutedEventArgs e)
    {
        if (AppServices.AiLedger is null) { ErrorText.Text = "核心服务未就绪"; return; }
        var r = AppServices.AiLedger.Export(FormatBox.Text ?? "", OutPathBox.Text ?? "", ExportConfirmCheck.IsChecked == true, ExportReasonBox.Text ?? "",
            ObjectBox.Text ?? "", KindBox.Text ?? "", IdBox.Text ?? "", PathBox.Text ?? "", PathPrefixBox.Text ?? "", DigestBox.Text ?? "",
            TaskIdBox.Text ?? "", CandidateIdBox.Text ?? "", ActionIdBox.Text ?? "");
        if (!r.Ok) { ExportText.Text = "导出史料失败（零写）：" + Err(r); ShowError(r); return; }
        var c = r.StructuredContent;
        ExportText.Text = "已导出史料 " + S(c?["count"]) + " 条 · format=" + S(c?["format"]) +
            " · file=" + S(c?["file"]) + " · manifest=" + S(c?["manifest_file"]) +
            " · file_sha256=" + S(c?["file_sha256"]) + " · export_digest=" + S(c?["export_digest"]) +
            " · manifest_digest=" + S(c?["manifest_digest"]) + " · ledger_digest=" + S(c?["ledger_digest"]) +
            " · head_digest=" + S(c?["head_digest"]) + " · filters=" + (c?["filters"]?.ToJsonString() ?? "{}") +
            " · record_digests=" + (c?["record_digests"]?.ToJsonString() ?? "[]");
        ClearErrors();
        AutomationProperties.SetName(ExportText, ExportText.Text);
    }
}
