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
/// V6-47 AI 动作 = 类型化操作 Studio 页（静态面）：经 AiActionsService 调同一核心 op
/// action-kinds / preview / show / journal / sessions / replay / verify / apply / undo / redo / reject / session-undo。
/// 白名单只有 slot-edit / block-rewrite / suggestion-insert / query / validate；append-text 等未注册 kind 由 core NF-ACT-002 拒。
/// preview 只写 journal 的 preview 事件（不改 target）；apply 需勾选确认（NF-ACT-030 缺确认零写），复核 before_digest（过期 NF-ACT-020 零写）
/// 与契约后才写 target 并追加 apply；undo/redo/session-undo 同样需确认；reject 需非空原因（NF-ACT-031）且不改目标。
/// replay 从事件重建 target digest 并与 live 比对；verify 逐条列 issues（篡改 NF-ACT-040，seq/prev 断链 NF-ACT-041）。
/// 键盘 AccessKey/Tab/Enter/Escape + 读屏 AutomationProperties.Name/LiveSetting。
/// （本机 WinUI 构建 / UI smoke / 屏幕读屏器未跑，方案 §10 如实登记）。
/// </summary>
public sealed partial class AiActionsPage : Page
{
    public AiActionsPage()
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
        RootText.Text = "数据根：" + (AppServices.AiActions?.Root ?? "(未就绪)") +
            " · kinds/show/journal/sessions/replay/verify 只读不写；preview 只写 journal preview 事件（不改 target；query/validate 只读零写）；apply/undo/redo/session-undo 写 journal+target（需勾选确认）；reject 只写 journal 不改目标";
    }

    private void OnBack(object sender, RoutedEventArgs e)
    {
        if (Frame.CanGoBack) Frame.GoBack();
    }

    private void OnPageKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Escape && Frame.CanGoBack) { Frame.GoBack(); e.Handled = true; }
    }

    private void OnActionIdKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Enter) { OnShow(sender, e); e.Handled = true; }
    }

    private void ClearOutputs()
    {
        ErrorText.Text = "";
        VerdictText.Text = "";
        PreviewText.Text = "";
        ActionText.Text = "";
        JournalText.Text = "";
        ReplayText.Text = "";
        IssuesList.Items.Clear();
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

    private string RenderDiff(JsonObject diff)
    {
        var lines = new List<string>
        {
            "  diff: algorithm=" + S(diff["algorithm"]) + " · exact=" + S(diff["exact"]) + " · changed=" + S(diff["changed"]) +
                " · before_digest=" + S(diff["before_digest"]) + " · after_digest=" + S(diff["after_digest"]),
        };
        if (diff["stats"] is JsonObject st) lines.Add("  stats: +" + S(st["added"]) + " -" + S(st["removed"]) + " =" + S(st["equal"]));
        if (diff["hunks"] is JsonArray hs)
            foreach (var h in hs) if (h is JsonObject ho)
            {
                lines.Add("  @@ -" + S(ho["a_start"]) + "," + S(ho["a_count"]) + " +" + S(ho["b_start"]) + "," + S(ho["b_count"]) + " @@");
                if (ho["lines"] is JsonArray ls) foreach (var l in ls) if (l is JsonObject lo) lines.Add("  " + S(lo["op"]) + S(lo["text"]));
            }
        return string.Join("\n", lines);
    }

    private void RenderAction(JsonObject r)
    {
        var lines = new List<string>
        {
            "动作 " + S(r["action_id"]) + " · kind=" + S(r["kind"]) + " · status=" + S(r["status"]) + " · journaled=" + S(r["journaled"]) + " · read_only=" + S(r["read_only"]),
            "  session_id=" + S(r["session_id"]) + " · seq=" + S(r["seq"]) + " · target=" + S((r["target"] as JsonObject)?["path"]) + " · actor=" + S((r["actor"] as JsonObject)?["agent"]) + " · model=" + S((r["actor"] as JsonObject)?["model"]) + " · by=" + S(r["by"]),
            "  before_digest=" + S((r["preview"] as JsonObject)?["before_digest"]) + " · after_digest=" + S((r["preview"] as JsonObject)?["after_digest"]) + " · result_digest=" + S(r["result_digest"]),
            "  redo_count=" + S(r["redo_count"]) + " · already=" + S(r["already"]) + " · summary=" + S((r["preview"] as JsonObject)?["summary"]),
        };
        if (r["events"] is JsonArray evs) foreach (var ev in evs) if (ev is JsonObject eo)
            lines.Add("  event seq=" + S(eo["seq"]) + " " + S(eo["event"]) + " at=" + S(eo["at"]) + " by=" + S(eo["by"]));
        if (r["preview"] is JsonObject pv && pv["affected"] is JsonArray aff)
            foreach (var a in aff) if (a is JsonObject ao)
                lines.Add("  affected: " + S(ao["kind"]) + " " + S(ao["id"]) + " " + S(ao["op"]) + " @ " + S(ao["path"]) + " before=" + S(ao["before_digest"]) + " after=" + S(ao["after_digest"]));
        ActionText.Text = string.Join("\n", lines);
        if (r["preview"] is JsonObject p2 && p2["diff"] is JsonObject df) PreviewText.Text = RenderDiff(df);
        if (r["result"] is JsonObject res)
        {
            if (S(r["kind"]) == "query")
            {
                var ql = new List<string> { "query: " + S(res["query"]) + " · total=" + S(res["total"]) + " · count=" + S(res["count"]) + " · truncated=" + S(res["truncated"]) };
                if (res["hits"] is JsonArray hs) foreach (var h in hs) if (h is JsonObject ho)
                    ql.Add("  [" + S(ho["kind"]) + "] " + S(ho["id"]) + " @ " + S(ho["path"]) + ": " + S(ho["excerpt"]));
                PreviewText.Text = string.Join("\n", ql);
            }
            else if (S(r["kind"]) == "validate")
            {
                PreviewText.Text = "validate: valid=" + S(res["valid"]) + " · summary=" + (res["summary"]?.ToJsonString() ?? "{}");
                ShowIssues(res["issues"]);
            }
        }
    }

    private string Kind()
    {
        if (KindBox.SelectedItem is ComboBoxItem it) return (it.Content as string) ?? "slot-edit";
        return "slot-edit";
    }

    private static int? IntOrNull(string? raw)
    {
        if (string.IsNullOrWhiteSpace(raw)) return null;
        return int.TryParse(raw.Trim(), out var v) ? v : null;
    }

    private void OnKinds(object sender, RoutedEventArgs e)
    {
        if (AppServices.AiActions is null) { ErrorText.Text = "动作服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        ClearOutputs();
        var res = AppServices.AiActions.Kinds();
        if (res.Error is not null || res.Result is not JsonObject r) { ErrorText.Text = Err(res); return; }
        var lines = new List<string> { "已注册 AI 动作 kind " + S(r["count"]) + " 个 · kinds_digest=" + S(r["kinds_digest"]) + "（只读；白名单之外一律 NF-ACT-002 拒）" };
        if (r["kinds"] is JsonArray ka) foreach (var k in ka) if (k is JsonObject ko)
            lines.Add("  " + S(ko["kind"]) + (S(ko["mutating"]) == "true" ? " [mutating]" : " [只读]") + " · required=" + (ko["required_args"]?.ToJsonString() ?? "[]") + " · optional=" + (ko["optional_args"]?.ToJsonString() ?? "[]") + "\n    " + S(ko["description"]));
        lines.Add("没有 append-text / 直接写文本 op：写文本只能走 slot-edit / block-rewrite / suggestion-insert 的 preview→apply。");
        JournalText.Text = string.Join("\n", lines);
        VerdictText.Text = "白名单已加载（5 个注册 kind）";
    }

    private void OnPreview(object sender, RoutedEventArgs e)
    {
        if (AppServices.AiActions is null) { ErrorText.Text = "动作服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        ClearOutputs();
        var res = AppServices.AiActions.Preview(Kind(), TargetBox.Text, ArgsBox.Text, ActorBox.Text, ModelBox.Text, ProviderBox.Text, SessionBox.Text, GoalBox.Text);
        if (res.Error is not null || res.Result is not JsonObject r) { ErrorText.Text = Err(res); VerdictText.Text = "preview 被拒绝（零写 target）"; return; }
        RenderAction(r);
        if (r["session_id"] is not null && S(r["session_id"]).Length > 0 && SessionBox.Text.Trim().Length == 0) SessionBox.Text = S(r["session_id"]);
        if (r["action_id"] is not null && ActionIdBox.Text.Trim().Length == 0) ActionIdBox.Text = S(r["action_id"]);
        var ro = S(r["read_only"]) == "true";
        VerdictText.Text = ro ? "只读 kind：不写 journal、不建目录、不写 target（root 零变化）" : "preview 已写入 journal 的 preview 事件（target 尚未改动）；核对 before/after/diff 后勾选确认再点「应用 preview」";
        ShowIssues(null);
    }

    private void OnShow(object sender, RoutedEventArgs e)
    {
        if (AppServices.AiActions is null) { ErrorText.Text = "动作服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        ClearOutputs();
        var res = AppServices.AiActions.Show(ActionIdBox.Text, SessionBox.Text, IntOrNull(SeqBox.Text));
        if (res.Error is not null || res.Result is not JsonObject r) { ErrorText.Text = Err(res); return; }
        RenderAction(r);
        VerdictText.Text = "动作投影 status=" + S(r["status"]) + "（journal 是唯一真源；被改 journal 会拒绝）";
    }

    private void OnSessions(object sender, RoutedEventArgs e)
    {
        if (AppServices.AiActions is null) { ErrorText.Text = "动作服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        ClearOutputs();
        var res = AppServices.AiActions.Sessions();
        if (res.Error is not null || res.Result is not JsonObject r) { ErrorText.Text = Err(res); return; }
        var lines = new List<string> { "动作会话 " + S(r["count"]) + " 个 · invalid " + ((r["invalid"] as JsonArray)?.Count ?? 0) + " · sessions_digest=" + S(r["sessions_digest"]) };
        if (r["sessions"] is JsonArray sa) foreach (var s in sa) if (s is JsonObject so)
            lines.Add("  " + S(so["session_id"]) + " entries=" + S(so["entry_count"]) + " actions=" + S(so["action_count"]) + " previewed=" + S(so["previewed"]) + " applied=" + S(so["applied"]) + " undone=" + S(so["undone"]) + " rejected=" + S(so["rejected"]) + " updated_at=" + S(so["updated_at"]));
        if (r["invalid"] is JsonArray ia) foreach (var i in ia) if (i is JsonObject io)
            lines.Add("  [INVALID] " + S(io["path"]) + " " + S(io["code"]) + ": " + S(io["message"]) + " · fix: " + S(io["fix"]));
        JournalText.Text = string.Join("\n", lines);
        VerdictText.Text = "会话列表（只读）：坏/被改/缺 journal 的会话进 INVALID，不静默跳过";
    }

    private void OnJournal(object sender, RoutedEventArgs e)
    {
        if (AppServices.AiActions is null) { ErrorText.Text = "动作服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        ClearOutputs();
        var res = AppServices.AiActions.Journal(SessionBox.Text);
        if (res.Error is not null || res.Result is not JsonObject r) { ErrorText.Text = Err(res); return; }
        var lines = new List<string> { "journal session_id=" + S(r["session_id"]) + " · entries=" + ((r["entries"] as JsonArray)?.Count ?? 0) + " · head_digest=" + S(r["head_digest"]) + " · journal_digest=" + S(r["journal_digest"]) };
        if (r["entries"] is JsonArray ea) foreach (var en in ea) if (en is JsonObject eo)
            lines.Add("  #" + S(eo["seq"]) + " " + S(eo["event"]) + " " + S(eo["action_id"]) + " at=" + S(eo["at"]) + " by=" + S(eo["by"]) + " prev=" + S(eo["prev_digest"]) + " entry_digest=" + S(eo["entry_digest"]));
        JournalText.Text = string.Join("\n", lines);
        VerdictText.Text = "journal 只追加：entry_digest/head_digest/journal_digest 已复算通过；被改→NF-ACT-040；seq/prev 断链→NF-ACT-041";
    }

    private void OnReplay(object sender, RoutedEventArgs e)
    {
        if (AppServices.AiActions is null) { ErrorText.Text = "动作服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        ClearOutputs();
        var res = AppServices.AiActions.Replay(SessionBox.Text, IntOrNull(SeqBox.Text));
        if (res.Error is not null || res.Result is not JsonObject r) { ErrorText.Text = Err(res); return; }
        var lines = new List<string> { "replay session=" + S(r["session_id"]) + " · to_seq=" + S(r["to_seq"]) + "/" + S(r["total_seq"]) + " · ok=" + S(r["ok"]) + " · replay_digest=" + S(r["replay_digest"]) };
        if (r["steps"] is JsonArray sts) foreach (var st in sts) if (st is JsonObject so)
            lines.Add("  seq=" + S(so["seq"]) + " " + S(so["event"]) + " " + S(so["action_id"]) + " target=" + S(so["target_path"]) + " state_digest=" + S(so["state_digest"]));
        if (r["states"] is JsonArray sa) foreach (var s in sa) if (s is JsonObject so)
            lines.Add("  state " + S(so["path"]) + " replayed=" + S(so["replayed_digest"]) + " live=" + S(so["live_digest"]) + " matches_live=" + S(so["matches_live"]) + " matches_journal=" + S(so["matches_journal"]));
        var n = ShowIssues(r["issues"]);
        ReplayText.Text = string.Join("\n", lines);
        VerdictText.Text = n == 0 ? "replay 与执行一致：重建 digest == journal 记录 == live 文件摘要" : "replay 不一致：" + n + " 条 issue（目标漂移 NF-ACT-020 或 journal 被改 NF-ACT-040）";
    }

    private void OnVerify(object sender, RoutedEventArgs e)
    {
        if (AppServices.AiActions is null) { ErrorText.Text = "动作服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        ClearOutputs();
        var res = AppServices.AiActions.Verify(SessionBox.Text);
        if (res.Error is not null || res.Result is not JsonObject r) { ErrorText.Text = Err(res); return; }
        ReplayText.Text = "verify ok=" + S(r["ok"]) + " · checked_sessions=" + S(r["checked_sessions"]) + " · checked_entries=" + S(r["checked_entries"]) + " · verify_digest=" + S(r["verify_digest"]);
        var n = ShowIssues(r["issues"]);
        VerdictText.Text = n == 0 ? "核验通过：journal 摘要链 / 快照自洽 / live target 摘要一致" : "核验不过：" + n + " 条 issue（NF-ACT-040 被改 / NF-ACT-041 断链 / NF-ACT-020 漂移）";
    }

    private void OnApply(object sender, RoutedEventArgs e)
    {
        if (AppServices.AiActions is null) { ErrorText.Text = "动作服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        ClearOutputs();
        if (ConfirmCheckBox.IsChecked != true) { ErrorText.Text = "[NF-ACT-030] apply 被拒绝：缺少显式确认（请勾选确认框）；修复：核对 preview 的 before/after/diff 后勾选确认；零写"; return; }
        var res = AppServices.AiActions.Apply(ActionIdBox.Text, true);
        if (res.Error is not null || res.Result is not JsonObject r) { ErrorText.Text = Err(res); VerdictText.Text = "apply 被拒绝（target 未改动）"; return; }
        RenderAction(r);
        VerdictText.Text = "已应用：target 已写，journal 已追加 apply 事件；result_digest=" + S(r["result_digest"]) + " · already=" + S(r["already"]);
    }

    private void OnUndo(object sender, RoutedEventArgs e)
    {
        if (AppServices.AiActions is null) { ErrorText.Text = "动作服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        ClearOutputs();
        if (ConfirmCheckBox.IsChecked != true) { ErrorText.Text = "[NF-ACT-030] undo 被拒绝：缺少显式确认（请勾选确认框）；零写"; return; }
        var res = AppServices.AiActions.Undo(ActionIdBox.Text, SessionBox.Text, true);
        if (res.Error is not null || res.Result is not JsonObject r) { ErrorText.Text = Err(res); VerdictText.Text = "undo 被拒绝（target 未改动）"; return; }
        RenderAction(r);
        VerdictText.Text = "已撤销：target 恢复 preview.before_digest，journal 追加 undo 事件；status=" + S(r["status"]) + " · already=" + S(r["already"]);
    }

    private void OnRedo(object sender, RoutedEventArgs e)
    {
        if (AppServices.AiActions is null) { ErrorText.Text = "动作服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        ClearOutputs();
        if (ConfirmCheckBox.IsChecked != true) { ErrorText.Text = "[NF-ACT-030] redo 被拒绝：缺少显式确认（请勾选确认框）；零写"; return; }
        var res = AppServices.AiActions.Redo(ActionIdBox.Text, SessionBox.Text, true);
        if (res.Error is not null || res.Result is not JsonObject r) { ErrorText.Text = Err(res); VerdictText.Text = "redo 被拒绝（target 未改动）"; return; }
        RenderAction(r);
        VerdictText.Text = "已重做：target 回到 preview.after_digest，journal 追加 redo 事件；redo_count=" + S(r["redo_count"]) + " · already=" + S(r["already"]);
    }

    private void OnReject(object sender, RoutedEventArgs e)
    {
        if (AppServices.AiActions is null) { ErrorText.Text = "动作服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        ClearOutputs();
        if (string.IsNullOrWhiteSpace(ReasonBox.Text)) { ErrorText.Text = "[NF-ACT-031] reject 被拒绝：原因不能为空；修复：填写非空原因；零写"; return; }
        var res = AppServices.AiActions.Reject(ActionIdBox.Text, ReasonBox.Text);
        if (res.Error is not null || res.Result is not JsonObject r) { ErrorText.Text = Err(res); return; }
        RenderAction(r);
        VerdictText.Text = "preview 已拒绝（不改 target，只追加 reject 事件）；status=" + S(r["status"]) + " · reason=" + S(r["rejection_reason"]);
    }

    private void OnSessionUndo(object sender, RoutedEventArgs e)
    {
        if (AppServices.AiActions is null) { ErrorText.Text = "动作服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        ClearOutputs();
        if (ConfirmCheckBox.IsChecked != true) { ErrorText.Text = "[NF-ACT-030] session-undo 被拒绝：缺少显式确认（请勾选确认框）；零写"; return; }
        var toSeq = IntOrNull(ToSeqBox.Text) ?? 0;
        var res = AppServices.AiActions.SessionUndo(SessionBox.Text, toSeq, true);
        if (res.Error is not null || res.Result is not JsonObject r) { ErrorText.Text = Err(res); VerdictText.Text = "session-undo 被拒绝（零写）"; return; }
        var lines = new List<string>
        {
            "session-undo: session=" + S(r["session_id"]) + " · to_seq=" + S(r["to_seq"]) + " · changed=" + S(r["changed"]) + " · already=" + S(r["already"]) + " · entries_appended=" + S(r["entries_appended"]) + " · receipt_digest=" + S(r["receipt_digest"]),
            "  undone_action_ids=" + (r["undone_action_ids"]?.ToJsonString() ?? "[]"),
        };
        if (r["restored_states"] is JsonArray rs) foreach (var s in rs) if (s is JsonObject so)
            lines.Add("  restored " + S(so["path"]) + " digest=" + S(so["digest"]));
        PreviewText.Text = string.Join("\n", lines);
        VerdictText.Text = "整会话已撤销到 seq=" + S(r["to_seq"]) + "：journal 保留全部旧事件（append-only），每个 target 恢复到该 seq 的状态 digest";
    }
}
