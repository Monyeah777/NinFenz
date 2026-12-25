using System;
using System.Collections.Generic;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.AiActions;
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
public sealed partial class AiActionsPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private readonly AiActionsPageViewModel _vm = new();
    public AiActionsPage()
    {
        InitializeComponent();
    }



    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        _svc = e.Parameter as ServiceGraph ?? _svc;
        base.OnNavigatedTo(e);
        RootText.Text = "数据根：" + (_svc.AiActions?.Root ?? "(未就绪)") +
            " · kinds/show/journal/sessions/replay/verify 只读不写；preview 只写 journal preview 事件（不改 target；query/validate 只读零写）；apply/undo/redo/session-undo 写 journal+target（需勾选确认）；reject 只写 journal 不改目标";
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
        _vm.Reset();
        ErrorText.Text = "";
        VerdictText.Text = "";
        PreviewText.Text = "";
        ActionText.Text = "";
        JournalText.Text = "";
        ReplayText.Text = "";
        IssuesList.Items.Clear();
    }

    private int ShowIssues(IReadOnlyList<AiActionIssue>? issues)
    {
        IssuesList.Items.Clear();
        var n = 0;
        if (issues is not null)
        {
            foreach (var i in issues)
            {
                n++;
                IssuesList.Items.Add("[" + i.Code + "] " + i.Path + " — " + i.Message + " · fix: " + i.Fix);
            }
        }
        if (n == 0) IssuesList.Items.Add("（无 issue）");
        return n;
    }

    private string RenderDiff(AiActionDiff diff)
    {
        var lines = new List<string>
        {
            "  diff: algorithm=" + diff.Algorithm + " · exact=" + diff.Exact + " · changed=" + diff.Changed +
                " · before_digest=" + diff.BeforeDigest + " · after_digest=" + diff.AfterDigest,
        };
        if (diff.Stats is { } st) lines.Add("  stats: +" + st.Added + " -" + st.Removed + " =" + st.Equal);
        foreach (var h in diff.Hunks)
        {
            lines.Add("  @@ -" + h.AStart + "," + h.ACount + " +" + h.BStart + "," + h.BCount + " @@");
            foreach (var l in h.Lines) lines.Add("  " + l.Op + l.Text);
        }
        return string.Join("\n", lines);
    }

    private void RenderAction(AiActionView r)
    {
        _vm.ApplyAction(r);
        var lines = new List<string>
        {
            "动作 " + r.ActionId + " · kind=" + r.Kind + " · status=" + r.Status + " · journaled=" + r.Journaled + " · read_only=" + r.ReadOnlyText,
            "  session_id=" + r.SessionId + " · seq=" + r.Seq + " · target=" + (r.Target?.Path ?? "") + " · actor=" + (r.Actor?.Agent ?? "") + " · model=" + (r.Actor?.Model ?? "") + " · by=" + r.By,
            "  before_digest=" + (r.Preview?.BeforeDigest ?? "") + " · after_digest=" + (r.Preview?.AfterDigest ?? "") + " · result_digest=" + r.ResultDigest,
            "  redo_count=" + r.RedoCount + " · already=" + r.Already + " · summary=" + (r.Preview?.Summary ?? ""),
        };
        foreach (var eo in r.Events)
            lines.Add("  event seq=" + eo.Seq + " " + eo.Event + " at=" + eo.At + " by=" + eo.By);
        if (r.Preview is { } pv)
            foreach (var ao in pv.Affected)
                lines.Add("  affected: " + ao.Kind + " " + ao.Id + " " + ao.Op + " @ " + ao.Path + " before=" + ao.BeforeDigest + " after=" + ao.AfterDigest);
        ActionText.Text = string.Join("\n", lines);
        if (r.Preview?.Diff is { } df) PreviewText.Text = RenderDiff(df);
        if (r.Result is { } res)
        {
            if (r.Kind == "query")
            {
                var ql = new List<string> { "query: " + res.Query + " · total=" + res.Total + " · count=" + res.Count + " · truncated=" + res.Truncated };
                foreach (var ho in res.Hits)
                    ql.Add("  [" + ho.Kind + "] " + ho.Id + " @ " + ho.Path + ": " + ho.Excerpt);
                PreviewText.Text = string.Join("\n", ql);
            }
            else if (r.Kind == "validate")
            {
                PreviewText.Text = "validate: valid=" + res.Valid + " · summary=" + res.SummaryRaw;
                ShowIssues(res.Issues);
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
        if (_svc.AiActions is null) { ErrorText.Text = "动作服务未就绪：" + (_svc.Error ?? "请稍后重试"); return; }
        ClearOutputs();
        var res = _svc.AiActions.Kinds();
        if (res.Error is not null || AiActionsViewParser.Kinds(res) is not { } r) { ErrorText.Text = Err(res); return; }
        var lines = new List<string> { "已注册 AI 动作 kind " + r.Count + " 个 · kinds_digest=" + r.KindsDigest + "（只读；白名单之外一律 NF-ACT-002 拒）" };
        foreach (var ko in r.Kinds)
            lines.Add("  " + ko.Kind + (ko.Mutating ? " [mutating]" : " [只读]") + " · required=" + ko.RequiredArgsRaw + " · optional=" + ko.OptionalArgsRaw + "\n    " + ko.Description);
        lines.Add("没有 append-text / 直接写文本 op：写文本只能走 slot-edit / block-rewrite / suggestion-insert 的 preview→apply。");
        JournalText.Text = string.Join("\n", lines);
        VerdictText.Text = "白名单已加载（5 个注册 kind）";
    }

    private void OnPreview(object sender, RoutedEventArgs e)
    {
        if (_svc.AiActions is null) { ErrorText.Text = "动作服务未就绪：" + (_svc.Error ?? "请稍后重试"); return; }
        ClearOutputs();
        var res = _svc.AiActions.Preview(Kind(), TargetBox.Text, ArgsBox.Text, ActorBox.Text, ModelBox.Text, ProviderBox.Text, SessionBox.Text, GoalBox.Text);
        if (res.Error is not null || AiActionsViewParser.Action(res) is not { } r) { ErrorText.Text = Err(res); VerdictText.Text = "preview 被拒绝（零写 target）"; return; }
        RenderAction(r);
        if (_vm.ShouldFillSession(SessionBox.Text)) SessionBox.Text = _vm.SessionFillText;
        if (_vm.ShouldFillActionId(ActionIdBox.Text)) ActionIdBox.Text = _vm.ActionIdFillText;
        var ro = r.ReadOnly;
        VerdictText.Text = ro ? "只读 kind：不写 journal、不建目录、不写 target（root 零变化）" : "preview 已写入 journal 的 preview 事件（target 尚未改动）；核对 before/after/diff 后勾选确认再点「应用 preview」";
        ShowIssues(null);
    }

    private void OnShow(object sender, RoutedEventArgs e)
    {
        if (_svc.AiActions is null) { ErrorText.Text = "动作服务未就绪：" + (_svc.Error ?? "请稍后重试"); return; }
        ClearOutputs();
        var res = _svc.AiActions.Show(ActionIdBox.Text, SessionBox.Text, IntOrNull(SeqBox.Text));
        if (res.Error is not null || AiActionsViewParser.Action(res) is not { } r) { ErrorText.Text = Err(res); return; }
        RenderAction(r);
        VerdictText.Text = "动作投影 status=" + r.Status + "（journal 是唯一真源；被改 journal 会拒绝）";
    }

    private void OnSessions(object sender, RoutedEventArgs e)
    {
        if (_svc.AiActions is null) { ErrorText.Text = "动作服务未就绪：" + (_svc.Error ?? "请稍后重试"); return; }
        ClearOutputs();
        var res = _svc.AiActions.Sessions();
        if (res.Error is not null || AiActionsViewParser.Sessions(res) is not { } r) { ErrorText.Text = Err(res); return; }
        var lines = new List<string> { "动作会话 " + r.Count + " 个 · invalid " + r.InvalidCount + " · sessions_digest=" + r.SessionsDigest };
        foreach (var so in r.Sessions)
            lines.Add("  " + so.SessionId + " entries=" + so.EntryCount + " actions=" + so.ActionCount + " previewed=" + so.Previewed + " applied=" + so.Applied + " undone=" + so.Undone + " rejected=" + so.Rejected + " updated_at=" + so.UpdatedAt);
        foreach (var io in r.Invalid)
            lines.Add("  [INVALID] " + io.Path + " " + io.Code + ": " + io.Message + " · fix: " + io.Fix);
        JournalText.Text = string.Join("\n", lines);
        VerdictText.Text = "会话列表（只读）：坏/被改/缺 journal 的会话进 INVALID，不静默跳过";
    }

    private void OnJournal(object sender, RoutedEventArgs e)
    {
        if (_svc.AiActions is null) { ErrorText.Text = "动作服务未就绪：" + (_svc.Error ?? "请稍后重试"); return; }
        ClearOutputs();
        var res = _svc.AiActions.Journal(SessionBox.Text);
        if (res.Error is not null || AiActionsViewParser.Journal(res) is not { } r) { ErrorText.Text = Err(res); return; }
        var lines = new List<string> { "journal session_id=" + r.SessionId + " · entries=" + r.EntryCount + " · head_digest=" + r.HeadDigest + " · journal_digest=" + r.JournalDigest };
        foreach (var eo in r.Entries)
            lines.Add("  #" + eo.Seq + " " + eo.Event + " " + eo.ActionId + " at=" + eo.At + " by=" + eo.By + " prev=" + eo.PrevDigest + " entry_digest=" + eo.EntryDigest);
        JournalText.Text = string.Join("\n", lines);
        VerdictText.Text = "journal 只追加：entry_digest/head_digest/journal_digest 已复算通过；被改→NF-ACT-040；seq/prev 断链→NF-ACT-041";
    }

    private void OnReplay(object sender, RoutedEventArgs e)
    {
        if (_svc.AiActions is null) { ErrorText.Text = "动作服务未就绪：" + (_svc.Error ?? "请稍后重试"); return; }
        ClearOutputs();
        var res = _svc.AiActions.Replay(SessionBox.Text, IntOrNull(SeqBox.Text));
        if (res.Error is not null || AiActionsViewParser.Replay(res) is not { } r) { ErrorText.Text = Err(res); return; }
        var lines = new List<string> { "replay session=" + r.SessionId + " · to_seq=" + r.ToSeq + "/" + r.TotalSeq + " · ok=" + r.Ok + " · replay_digest=" + r.ReplayDigest };
        foreach (var so in r.Steps)
            lines.Add("  seq=" + so.Seq + " " + so.Event + " " + so.ActionId + " target=" + so.TargetPath + " state_digest=" + so.StateDigest);
        foreach (var so in r.States)
            lines.Add("  state " + so.Path + " replayed=" + so.ReplayedDigest + " live=" + so.LiveDigest + " matches_live=" + so.MatchesLive + " matches_journal=" + so.MatchesJournal);
        var n = ShowIssues(r.Issues);
        ReplayText.Text = string.Join("\n", lines);
        VerdictText.Text = n == 0 ? "replay 与执行一致：重建 digest == journal 记录 == live 文件摘要" : "replay 不一致：" + n + " 条 issue（目标漂移 NF-ACT-020 或 journal 被改 NF-ACT-040）";
    }

    private void OnVerify(object sender, RoutedEventArgs e)
    {
        if (_svc.AiActions is null) { ErrorText.Text = "动作服务未就绪：" + (_svc.Error ?? "请稍后重试"); return; }
        ClearOutputs();
        var res = _svc.AiActions.Verify(SessionBox.Text);
        if (res.Error is not null || AiActionsViewParser.Verify(res) is not { } r) { ErrorText.Text = Err(res); return; }
        ReplayText.Text = "verify ok=" + r.Ok + " · checked_sessions=" + r.CheckedSessions + " · checked_entries=" + r.CheckedEntries + " · verify_digest=" + r.VerifyDigest;
        var n = ShowIssues(r.Issues);
        VerdictText.Text = n == 0 ? "核验通过：journal 摘要链 / 快照自洽 / live target 摘要一致" : "核验不过：" + n + " 条 issue（NF-ACT-040 被改 / NF-ACT-041 断链 / NF-ACT-020 漂移）";
    }

    private void OnApply(object sender, RoutedEventArgs e)
    {
        if (_svc.AiActions is null) { ErrorText.Text = "动作服务未就绪：" + (_svc.Error ?? "请稍后重试"); return; }
        ClearOutputs();
        if (ConfirmCheckBox.IsChecked != true) { ErrorText.Text = "[NF-ACT-030] apply 被拒绝：缺少显式确认（请勾选确认框）；修复：核对 preview 的 before/after/diff 后勾选确认；零写"; return; }
        var res = _svc.AiActions.Apply(ActionIdBox.Text, true);
        if (res.Error is not null || AiActionsViewParser.Action(res) is not { } r) { ErrorText.Text = Err(res); VerdictText.Text = "apply 被拒绝（target 未改动）"; return; }
        RenderAction(r);
        VerdictText.Text = "已应用：target 已写，journal 已追加 apply 事件；result_digest=" + r.ResultDigest + " · already=" + r.Already;
        ShellActivity.NotifyActionJournalChanged();
    }

    private void OnUndo(object sender, RoutedEventArgs e)
    {
        if (_svc.AiActions is null) { ErrorText.Text = "动作服务未就绪：" + (_svc.Error ?? "请稍后重试"); return; }
        ClearOutputs();
        if (ConfirmCheckBox.IsChecked != true) { ErrorText.Text = "[NF-ACT-030] undo 被拒绝：缺少显式确认（请勾选确认框）；零写"; return; }
        var res = _svc.AiActions.Undo(ActionIdBox.Text, SessionBox.Text, true);
        if (res.Error is not null || AiActionsViewParser.Action(res) is not { } r) { ErrorText.Text = Err(res); VerdictText.Text = "undo 被拒绝（target 未改动）"; return; }
        RenderAction(r);
        VerdictText.Text = "已撤销：target 恢复 preview.before_digest，journal 追加 undo 事件；status=" + r.Status + " · already=" + r.Already;
        ShellActivity.NotifyActionJournalChanged();
    }

    private void OnRedo(object sender, RoutedEventArgs e)
    {
        if (_svc.AiActions is null) { ErrorText.Text = "动作服务未就绪：" + (_svc.Error ?? "请稍后重试"); return; }
        ClearOutputs();
        if (ConfirmCheckBox.IsChecked != true) { ErrorText.Text = "[NF-ACT-030] redo 被拒绝：缺少显式确认（请勾选确认框）；零写"; return; }
        var res = _svc.AiActions.Redo(ActionIdBox.Text, SessionBox.Text, true);
        if (res.Error is not null || AiActionsViewParser.Action(res) is not { } r) { ErrorText.Text = Err(res); VerdictText.Text = "redo 被拒绝（target 未改动）"; return; }
        RenderAction(r);
        VerdictText.Text = "已重做：target 回到 preview.after_digest，journal 追加 redo 事件；redo_count=" + r.RedoCount + " · already=" + r.Already;
        ShellActivity.NotifyActionJournalChanged();
    }

    private void OnReject(object sender, RoutedEventArgs e)
    {
        if (_svc.AiActions is null) { ErrorText.Text = "动作服务未就绪：" + (_svc.Error ?? "请稍后重试"); return; }
        ClearOutputs();
        if (string.IsNullOrWhiteSpace(ReasonBox.Text)) { ErrorText.Text = "[NF-ACT-031] reject 被拒绝：原因不能为空；修复：填写非空原因；零写"; return; }
        var res = _svc.AiActions.Reject(ActionIdBox.Text, ReasonBox.Text);
        if (res.Error is not null || AiActionsViewParser.Action(res) is not { } r) { ErrorText.Text = Err(res); return; }
        RenderAction(r);
        VerdictText.Text = "preview 已拒绝（不改 target，只追加 reject 事件）；status=" + r.Status + " · reason=" + r.RejectionReason;
    }

    private void OnSessionUndo(object sender, RoutedEventArgs e)
    {
        if (_svc.AiActions is null) { ErrorText.Text = "动作服务未就绪：" + (_svc.Error ?? "请稍后重试"); return; }
        ClearOutputs();
        if (ConfirmCheckBox.IsChecked != true) { ErrorText.Text = "[NF-ACT-030] session-undo 被拒绝：缺少显式确认（请勾选确认框）；零写"; return; }
        var toSeq = IntOrNull(ToSeqBox.Text) ?? 0;
        var res = _svc.AiActions.SessionUndo(SessionBox.Text, toSeq, true);
        if (res.Error is not null || AiActionsViewParser.SessionUndo(res) is not { } r) { ErrorText.Text = Err(res); VerdictText.Text = "session-undo 被拒绝（零写）"; return; }
        var lines = new List<string>
        {
            "session-undo: session=" + r.SessionId + " · to_seq=" + r.ToSeq + " · changed=" + r.Changed + " · already=" + r.Already + " · entries_appended=" + r.EntriesAppended + " · receipt_digest=" + r.ReceiptDigest,
            "  undone_action_ids=" + r.UndoneActionIdsRaw,
        };
        foreach (var so in r.RestoredStates)
            lines.Add("  restored " + so.Path + " digest=" + so.Digest);
        PreviewText.Text = string.Join("\n", lines);
        VerdictText.Text = "整会话已撤销到 seq=" + r.ToSeq + "：journal 保留全部旧事件（append-only），每个 target 恢复到该 seq 的状态 digest";
        ShellActivity.NotifyActionJournalChanged();
    }
}
