using System;
using System.Collections.Generic;
using System.Linq;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core.Domain.TaskCenter;
using NFStudio.CoreClient;
using Windows.System;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-58 统一任务中心 Studio 页（静态面）：经 TaskCenterService 调同一核心 op：
/// task-center-submit / run / cancel / retry / show / list / logs / verify。
/// 页面：提交（kind/title/input|content/pace/idempotency/confirm+reason）→ 统一列表（刷新/选中回填）→
/// 运行/恢复、取消、重试（retry_key）→ 步骤/进度/错误（code/message/fix）/产物（path+digest+bytes+label，可打开）→ 日志切片。
/// 只读 show/list/logs/verify 免 consent；写 op 经核心 fs_write+edit+consent+confirm+reason 校验。
/// 键盘 AccessKey/Tab/Enter/Escape + 读屏 AutomationProperties.Name/LiveSetting。
/// （WinUI 构建 / UI smoke / 屏幕读屏器未实机跑，方案 §10 如实登记。）
/// </summary>
public sealed partial class TaskCenterPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private readonly TaskCenterPageViewModel _vm = new();

    public TaskCenterPage()
    {
        InitializeComponent();
    }



    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        _svc = e.Parameter as ServiceGraph ?? _svc;
        base.OnNavigatedTo(e);
        RootText.Text = UxText.Format("UxCode_TaskCenter_RootTextFormat", _svc.TaskCenter?.Root ?? UxText.Get("UxCode_TaskCenter_NotReadyParen"));
    }


    private void OnPageKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Escape && Frame.CanGoBack) { Frame.GoBack(); e.Handled = true; }
    }

    private void OnHelp(object sender, RoutedEventArgs e)
    {
        HelpText.Visibility = HelpText.Visibility == Visibility.Visible ? Visibility.Collapsed : Visibility.Visible;
        AutomationProperties.SetName(HelpText, UxText.Get("UxCode_TaskCenter_HelpAutomationName"));
    }

    private void ShowError(CoreResponse r)
    {
        var msg = Err(r);
        ErrorText.Text = msg;
        AutomationProperties.SetName(ErrorText, UxText.Format("UxCode_TaskCenter_ErrorAutomationFormat", msg));
    }

    private void ClearErrors()
    {
        ErrorText.Text = "";
    }

    private string SelectedKind()
    {
        if (KindBox.SelectedItem is ComboBoxItem item) return (item.Content ?? "import").ToString() ?? "import";
        return "import";
    }

    private int PaceMs()
    {
        return int.TryParse((PaceBox.Text ?? "").Trim(), out var n) && n > 0 ? Math.Min(n, 60000) : 0;
    }

    private int LogLimit()
    {
        return int.TryParse((LimitBox.Text ?? "").Trim(), out var n) && n > 0 ? Math.Min(n, 1000) : 200;
    }

    private string TaskIdOrEmpty()
    {
        var id = (TaskIdBox.Text ?? "").Trim();
        if (id.Length == 0)
        {
            ErrorText.Text = UxText.Get("UxCode_TaskCenter_MissingTaskId");
        }
        return id;
    }

    // ---------------------------------------------------------------- render task

    private void RenderTask(TaskCenterTaskView? task, string prefix)
    {
        if (task is null)
        {
            StatusText.Text = prefix + UxText.Get("UxCode_TaskCenter_EmptyResultSuffix");
            return;
        }
        _vm.AcceptTask(task);
        var p = task.Progress;
        var status = UxText.Format("UxCode_TaskCenter_TaskStatusFormat", task.Id, task.Kind, task.SubmittedVia, task.Status,
            task.Attempt, task.RetryOfIsNull ? "-" : task.RetryOf, p?.Current ?? "", p?.Total ?? "", p?.Percent ?? "", p?.Message ?? "", task.TaskDigest);
        StatusText.Text = prefix + UxText.Get("UxCode_TaskCenter_StatusPrefixSeparator") + status;
        AutomationProperties.SetName(StatusText, UxText.Format("UxCode_TaskCenter_TaskStatusAutomationFormat", status));
        var lines = new List<string> { "title: " + task.Title, "created=" + task.CreatedAt + " · updated=" + task.UpdatedAt + " · cancel_requested=" + task.CancelRequested };
        foreach (var st in task.Steps)
        {
            lines.Add("step " + st.Index + " " + st.Name + " [" + st.Status + "]" +
                (st.Message.Length > 0 ? " · " + st.Message : "") +
                (st.StartedAt.Length > 0 ? " · started=" + st.StartedAt : "") +
                (st.FinishedAt.Length > 0 ? " · finished=" + st.FinishedAt : ""));
        }
        if (task.Error is { } err)
        {
            lines.Add("error.code=" + err.Code + " · message=" + err.Message + " · fix=" + err.Fix + " · step=" + err.Step);
        }
        StepsText.Text = string.Join("\n", lines);
        AutomationProperties.SetName(StepsText, UxText.Format("UxCode_TaskCenter_TaskStepsAutomationFormat", string.Join(" | ", lines.Take(2))));
        ArtifactsList.Items.Clear();
        foreach (var a in task.Artifacts)
        {
            ArtifactsList.Items.Add("[" + a.Kind + "] " + a.Path + " · sha256=" + a.Digest + " · bytes=" + a.Bytes + " · " + a.Label + " · step=" + a.Step);
        }
        ArtifactPathText.Text = "";
        if (task.Logs.Count > 0)
        {
            LogsList.Items.Clear();
            foreach (var l in task.Logs)
            {
                LogsList.Items.Add("#" + l.Seq + " " + l.At + " " + l.Level + " " + l.Message);
            }
            LogsSummaryText.Text = UxText.Format("UxCode_TaskCenter_EmbeddedLogsSummaryFormat", task.Logs.Count);
        }
    }

    // ---------------------------------------------------------------- actions

    private void OnSubmit(object sender, RoutedEventArgs e)
    {
        ClearErrors();
        var svc = _svc.TaskCenter;
        if (svc is null) { ErrorText.Text = UxText.Get("UxCode_TaskCenter_ServiceNotReady"); return; }
        var r = svc.Submit(SelectedKind(), TitleBox.Text ?? "", InputBox.Text ?? "", ContentBox.Text ?? "", PaceMs(), IdempotencyBox.Text ?? "", ConfirmCheck.IsChecked == true, ReasonBox.Text ?? "");
        if (!r.Ok) { ShowError(r); return; }
        var res = TaskCenterViewParser.Operation(r);
        if (res is not null && res.Task is { } task)
        {
            TaskIdBox.Text = task.Id;
            RenderTask(task, UxText.Format("UxCode_TaskCenter_SubmittedStatusFormat", res.Action, res.Already));
        }
        StatusText.Text += " · receipt=" + (res?.ReceiptDigest ?? "");
    }

    private void OnList(object sender, RoutedEventArgs e)
    {
        ClearErrors();
        var svc = _svc.TaskCenter;
        if (svc is null) { ErrorText.Text = UxText.Get("UxCode_TaskCenter_ServiceNotReady"); return; }
        var r = svc.List("", FilterStatusBox.Text ?? "", "");
        if (!r.Ok) { ShowError(r); return; }
        var res = TaskCenterViewParser.Listing(r) ?? new TaskCenterListView();
        TasksList.Items.Clear();
        _vm.AcceptList(res);
        foreach (var t in res.Tasks)
        {
            var p = t.Progress;
            TasksList.Items.Add(t.Id + " · " + t.Kind + " · via " + t.SubmittedVia + " · " + t.Status +
                " · " + (p?.Current ?? "") + "/" + (p?.Total ?? "") + " " + (p?.Percent ?? "") + "% · " + (p?.Message ?? "") +
                " · attempt=" + t.Attempt + " · retry_of=" + (t.RetryOfIsNull ? "-" : t.RetryOf) + " · " + t.Title);
        }
        var inv = res.InvalidCount;
        StatusText.Text = UxText.Format("UxCode_TaskCenter_ListStatusFormat", res.Total, res.Count, inv, res.ListDigest) +
            (inv > 0 ? UxText.Get("UxCode_TaskCenter_ListInvalidSuffix") : "");
        AutomationProperties.SetName(StatusText, UxText.Format("UxCode_TaskCenter_ListRefreshedAutomationFormat", StatusText.Text));
    }

    private void OnTaskSelected(object sender, SelectionChangedEventArgs e)
    {
        var i = TasksList.SelectedIndex;
        if (i >= 0 && i < _vm.TaskIds.Count)
        {
            TaskIdBox.Text = _vm.TaskIds[i];
            OnShow(sender, e);
        }
    }

    private async void OnRun(object sender, RoutedEventArgs e)
    {
        ClearErrors();
        var svc = _svc.TaskCenter;
        if (svc is null) { ErrorText.Text = UxText.Get("UxCode_TaskCenter_ServiceNotReady"); return; }
        var id = TaskIdOrEmpty(); if (id.Length == 0) return;
        if (!RunButton.IsEnabled) return;
        var resume = ResumeCheck.IsChecked == true;
        var confirm = ConfirmCheck.IsChecked == true;
        var reason = ReasonBox.Text ?? "";
        var lease = PageOps.Begin();
        RunButton.IsEnabled = false;
        StatusText.Text = UxText.Get("UxCode_Studio_TaskActive");
        try
        {
            await PageOps.RunAsync(lease,
                ct => NFStudio.App.Core.BackgroundWork.Run(() => svc.Run(id, resume, confirm, reason), ct),
                result => { if (TaskIdBox.Text.Trim() == id) RenderRun(result); });
        }
        catch (Exception ex) { if (PageOps.IsCurrent(lease)) ErrorText.Text = ex.Message; App.ReportUiException(ex, "OnRun"); }
        finally { RunButton.IsEnabled = true; }
    }

    private void RenderRun(CoreResponse r)
    {
        if (!r.Ok) { ShowError(r); RenderTask(TaskCenterViewParser.Operation(r)?.Task, UxText.Get("UxCode_TaskCenter_RunFailed")); return; }
        var res = TaskCenterViewParser.Operation(r);
        RenderTask(res?.Task, UxText.Format("UxCode_TaskCenter_RunFinishedStatusFormat", res?.Action ?? "", res?.Changed ?? "", res?.Cancelled ?? "", res?.Refused ?? ""));
        StatusText.Text += " · receipt=" + (res?.ReceiptDigest ?? "");
    }

    private void OnCancel(object sender, RoutedEventArgs e)
    {
        ClearErrors();
        var svc = _svc.TaskCenter;
        if (svc is null) { ErrorText.Text = UxText.Get("UxCode_TaskCenter_ServiceNotReady"); return; }
        var id = TaskIdOrEmpty(); if (id.Length == 0) return;
        var r = svc.Cancel(id, ConfirmCheck.IsChecked == true, ReasonBox.Text ?? "");
        if (!r.Ok) { ShowError(r); RenderTask(TaskCenterViewParser.Operation(r)?.Task, UxText.Get("UxCode_TaskCenter_CancelFailed")); return; }
        var res = TaskCenterViewParser.Operation(r);
        RenderTask(res?.Task, UxText.Format("UxCode_TaskCenter_CancelResultStatusFormat", res?.Cancelled ?? "", res?.Already ?? "", res?.Refused ?? ""));
    }

    private void OnRetry(object sender, RoutedEventArgs e)
    {
        ClearErrors();
        var svc = _svc.TaskCenter;
        if (svc is null) { ErrorText.Text = UxText.Get("UxCode_TaskCenter_ServiceNotReady"); return; }
        var id = TaskIdOrEmpty(); if (id.Length == 0) return;
        var r = svc.Retry(id, RetryKeyBox.Text ?? "", ConfirmCheck.IsChecked == true, ReasonBox.Text ?? "");
        if (!r.Ok) { ShowError(r); RenderTask(TaskCenterViewParser.Operation(r)?.Task, UxText.Get("UxCode_TaskCenter_RetryRejected")); return; }
        var res = TaskCenterViewParser.Operation(r);
        var task = res?.Task;
        if (task is not null) TaskIdBox.Text = task.Id;
        RenderTask(task, UxText.Format("UxCode_TaskCenter_RetryResultStatusFormat", task?.Attempt ?? "", task?.RetryOf ?? "", res?.Already ?? ""));
    }

    private void OnShow(object sender, RoutedEventArgs e)
    {
        ClearErrors();
        var svc = _svc.TaskCenter;
        if (svc is null) { ErrorText.Text = UxText.Get("UxCode_TaskCenter_ServiceNotReady"); return; }
        var id = TaskIdOrEmpty(); if (id.Length == 0) return;
        var r = svc.Show(id);
        if (!r.Ok) { ShowError(r); return; }
        RenderTask(TaskCenterViewParser.Task(r), UxText.Get("UxCode_TaskCenter_TaskDetailLoaded"));
    }

    private void OnLogs(object sender, RoutedEventArgs e)
    {
        ClearErrors();
        var svc = _svc.TaskCenter;
        if (svc is null) { ErrorText.Text = UxText.Get("UxCode_TaskCenter_ServiceNotReady"); return; }
        var id = TaskIdOrEmpty(); if (id.Length == 0) return;
        var r = svc.Logs(id, LogLimit(), LevelBox.Text ?? "");
        if (!r.Ok) { ShowError(r); return; }
        var res = TaskCenterViewParser.Logs(r) ?? new TaskCenterLogsView();
        _vm.AcceptLogs(res);
        LogsList.Items.Clear();
        foreach (var l in res.Logs)
        {
            LogsList.Items.Add("#" + l.Seq + " " + l.At + " " + l.Level + " " + l.Message + " · step=" + l.Step);
        }
        LogsSummaryText.Text = "task_id=" + res.TaskId + " · status=" + res.Status + " · level=" + (res.Level.Length == 0 ? "(all)" : res.Level) +
            " · total=" + res.Total + " · count=" + res.Count + " · truncated=" + res.Truncated + " · log_digest=" + res.LogDigest;
        AutomationProperties.SetName(LogsSummaryText, UxText.Format("UxCode_TaskCenter_LogsSliceAutomationFormat", LogsSummaryText.Text));
    }

    private void OnVerify(object sender, RoutedEventArgs e)
    {
        ClearErrors();
        var svc = _svc.TaskCenter;
        if (svc is null) { ErrorText.Text = UxText.Get("UxCode_TaskCenter_ServiceNotReady"); return; }
        var id = TaskIdOrEmpty(); if (id.Length == 0) return;
        var r = svc.Verify(id);
        if (!r.Ok) { ShowError(r); return; }
        var res = TaskCenterViewParser.Verify(r) ?? new TaskCenterVerifyView();
        _vm.AcceptVerify(res);
        var lines = new List<string>
        {
            "ok=" + res.Ok + " · task_digest=" + res.TaskDigest + " · recomputed=" + res.RecomputedTaskDigest +
            " · events_checked=" + res.EventsChecked + " · events_ok=" + res.EventsOk + " · verify_digest=" + res.VerifyDigest,
        };
        foreach (var a in res.Artifacts)
        {
            lines.Add("artifact " + a.Path + " · exists=" + a.Exists + " · ok=" + a.Ok + " · digest=" + a.Digest + " · actual=" + a.ActualDigest);
        }
        foreach (var issue in res.Issues)
        {
            lines.Add("ISSUE " + issue.Code + " @ " + issue.Path + UxText.Get("UxCode_TaskCenter_IssueColonSeparator") + issue.Message + UxText.Get("UxCode_TaskCenter_IssueFixLabel") + issue.Fix);
        }
        StepsText.Text = string.Join("\n", lines);
        StatusText.Text = UxText.Format("UxCode_TaskCenter_VerifyResultFormat", res.OkValue ? UxText.Get("UxCode_TaskCenter_VerifyPassed") : UxText.Get("UxCode_TaskCenter_VerifyFailed"));
        AutomationProperties.SetName(StatusText, UxText.Format("UxCode_TaskCenter_VerifyResultAutomationFormat", StatusText.Text));
    }

    private void OnArtifactSelected(object sender, SelectionChangedEventArgs e)
    {
        var i = ArtifactsList.SelectedIndex;
        var root = _svc.TaskCenter?.Root ?? "";
        var art = ArtifactsList.Items.Count > i && i >= 0 ? ArtifactsList.Items[i] as string ?? "" : "";
        // 显示完整路径最直观：从当前条目里取 root 相对 path 并拼接；打开由 OnOpenArtifact 完成。
        var pathStart = art.IndexOf("] ") + 2;
        var pathEnd = art.IndexOf(" · sha256=");
        var rel = pathStart >= 2 && pathEnd > pathStart ? art.Substring(pathStart, pathEnd - pathStart) : "";
        ArtifactPathText.Text = rel.Length > 0 ? System.IO.Path.Combine(root, rel.Replace('/', System.IO.Path.DirectorySeparatorChar)) + " · " + art : art;
        AutomationProperties.SetName(ArtifactPathText, UxText.Format("UxCode_TaskCenter_ArtifactPathAutomationFormat", ArtifactPathText.Text ?? ""));
    }

    private async void OnOpenArtifact(object sender, RoutedEventArgs e)
    {
        try
        {
            var i = ArtifactsList.SelectedIndex;
            if (i < 0)
            {
                ErrorText.Text = UxText.Get("UxCode_TaskCenter_NoArtifactSelected");
                return;
            }
            var root = _svc.TaskCenter?.Root ?? "";
            var path = ArtifactPathText.Text ?? "";
            var full = path.Split(" · ")[0];
            if (full.Length == 0 || !System.IO.File.Exists(full))
            {
                ErrorText.Text = UxText.Format("UxCode_TaskCenter_ArtifactMissingFormat", full);
                return;
            }
            try
            {
                var uri = new Uri("file:///" + full.Replace('\\', '/'));
                await Launcher.LaunchUriAsync(uri);
                StatusText.Text = UxText.Format("UxCode_TaskCenter_ArtifactOpenRequestedFormat", full, root);
            }
            catch (Exception ex)
            {
                ErrorText.Text = UxText.Format("UxCode_TaskCenter_ArtifactOpenFailedFormat", ex.Message, full);
            }
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnOpenArtifact"); }
    }
}
