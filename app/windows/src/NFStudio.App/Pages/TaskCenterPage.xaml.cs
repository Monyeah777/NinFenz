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
        RootText.Text = "数据根：" + (_svc.TaskCenter?.Root ?? "(未就绪)") +
            " · show/list/logs/verify 只读零写；submit/run/cancel/retry 写 op（fs_write + capability edit + consent；还需 confirm=true + 非空 reason）" +
            " · 所有面同一 <root>/task-center/ 存储，同一 id/task_digest；进度每步落盘；取消立即生效；失败给 error+fix；retry 新 attempt 保留旧记录；产物 root 相对 path+sha256";
    }


    private void OnPageKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Escape && Frame.CanGoBack) { Frame.GoBack(); e.Handled = true; }
    }

    private void OnHelp(object sender, RoutedEventArgs e)
    {
        HelpText.Visibility = HelpText.Visibility == Visibility.Visible ? Visibility.Collapsed : Visibility.Visible;
        AutomationProperties.SetName(HelpText, "帮助已切换；只读无需确认；写操作需 confirm 与 reason；取消立即生效且已完成拒绝；失败可重试保留历史；产物可跳转；WinUI 构建/UI smoke/读屏器未跑");
    }

    private void ShowError(CoreResponse r)
    {
        var msg = Err(r);
        ErrorText.Text = msg;
        AutomationProperties.SetName(ErrorText, "错误与修复提示：" + msg);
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
            ErrorText.Text = "[NF-TC-001] 缺少任务 id · 修复：先“刷新统一列表”并选中一个任务，或提交后自动回填 tc_<16hex>";
        }
        return id;
    }

    // ---------------------------------------------------------------- render task

    private void RenderTask(TaskCenterTaskView? task, string prefix)
    {
        if (task is null)
        {
            StatusText.Text = prefix + "：结果为空";
            return;
        }
        _vm.AcceptTask(task);
        var p = task.Progress;
        var status = "任务 " + task.Id + " · " + task.Kind + " · via " + task.SubmittedVia + " · status=" + task.Status +
            " · attempt=" + task.Attempt + " · retry_of=" + (task.RetryOfIsNull ? "-" : task.RetryOf) +
            " · progress=" + (p?.Current ?? "") + "/" + (p?.Total ?? "") + " (" + (p?.Percent ?? "") + "%) " + (p?.Message ?? "") +
            " · digest=" + task.TaskDigest;
        StatusText.Text = prefix + "：" + status;
        AutomationProperties.SetName(StatusText, "任务状态：" + status);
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
        AutomationProperties.SetName(StepsText, "任务步骤与错误：" + string.Join(" | ", lines.Take(2)));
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
            LogsSummaryText.Text = "内嵌日志条数=" + task.Logs.Count + "（更多用 logs 切片读取）";
        }
    }

    // ---------------------------------------------------------------- actions

    private void OnSubmit(object sender, RoutedEventArgs e)
    {
        ClearErrors();
        var svc = _svc.TaskCenter;
        if (svc is null) { ErrorText.Text = "TaskCenterService 未就绪"; return; }
        var r = svc.Submit(SelectedKind(), TitleBox.Text ?? "", InputBox.Text ?? "", ContentBox.Text ?? "", PaceMs(), IdempotencyBox.Text ?? "", ConfirmCheck.IsChecked == true, ReasonBox.Text ?? "");
        if (!r.Ok) { ShowError(r); return; }
        var res = TaskCenterViewParser.Operation(r);
        if (res is not null && res.Task is { } task)
        {
            TaskIdBox.Text = task.Id;
            RenderTask(task, "已提交（" + res.Action + "，already=" + res.Already + "）");
        }
        StatusText.Text += " · receipt=" + (res?.ReceiptDigest ?? "");
    }

    private void OnList(object sender, RoutedEventArgs e)
    {
        ClearErrors();
        var svc = _svc.TaskCenter;
        if (svc is null) { ErrorText.Text = "TaskCenterService 未就绪"; return; }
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
        StatusText.Text = "统一任务列表：legal_total=" + res.Total + " · count=" + res.Count + " · invalid=" + inv +
            " · list_digest=" + res.ListDigest + (inv > 0 ? " · 坏/被改任务列 invalid 不静默跳过（tamper fail-closed）" : "");
        AutomationProperties.SetName(StatusText, "统一任务列表刷新：" + StatusText.Text);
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

    private void OnRun(object sender, RoutedEventArgs e)
    {
        ClearErrors();
        var svc = _svc.TaskCenter;
        if (svc is null) { ErrorText.Text = "TaskCenterService 未就绪"; return; }
        var id = TaskIdOrEmpty(); if (id.Length == 0) return;
        var r = svc.Run(id, ResumeCheck.IsChecked == true, ConfirmCheck.IsChecked == true, ReasonBox.Text ?? "");
        if (!r.Ok) { ShowError(r); RenderTask(TaskCenterViewParser.Operation(r)?.Task, "运行失败"); return; }
        var res = TaskCenterViewParser.Operation(r);
        RenderTask(res?.Task, "运行结束（" + (res?.Action ?? "") + "，changed=" + (res?.Changed ?? "") + "，cancelled=" + (res?.Cancelled ?? "") + "，refused=" + (res?.Refused ?? "") + "）");
        StatusText.Text += " · receipt=" + (res?.ReceiptDigest ?? "");
    }

    private void OnCancel(object sender, RoutedEventArgs e)
    {
        ClearErrors();
        var svc = _svc.TaskCenter;
        if (svc is null) { ErrorText.Text = "TaskCenterService 未就绪"; return; }
        var id = TaskIdOrEmpty(); if (id.Length == 0) return;
        var r = svc.Cancel(id, ConfirmCheck.IsChecked == true, ReasonBox.Text ?? "");
        if (!r.Ok) { ShowError(r); RenderTask(TaskCenterViewParser.Operation(r)?.Task, "取消失败"); return; }
        var res = TaskCenterViewParser.Operation(r);
        RenderTask(res?.Task, "取消结果（cancelled=" + (res?.Cancelled ?? "") + "，already=" + (res?.Already ?? "") + "，refused=" + (res?.Refused ?? "") + "）");
    }

    private void OnRetry(object sender, RoutedEventArgs e)
    {
        ClearErrors();
        var svc = _svc.TaskCenter;
        if (svc is null) { ErrorText.Text = "TaskCenterService 未就绪"; return; }
        var id = TaskIdOrEmpty(); if (id.Length == 0) return;
        var r = svc.Retry(id, RetryKeyBox.Text ?? "", ConfirmCheck.IsChecked == true, ReasonBox.Text ?? "");
        if (!r.Ok) { ShowError(r); RenderTask(TaskCenterViewParser.Operation(r)?.Task, "重试被拒绝"); return; }
        var res = TaskCenterViewParser.Operation(r);
        var task = res?.Task;
        if (task is not null) TaskIdBox.Text = task.Id;
        RenderTask(task, "重试结果（attempt=" + (task?.Attempt ?? "") + "，retry_of=" + (task?.RetryOf ?? "") + "，already=" + (res?.Already ?? "") + "；父失败记录保留）");
    }

    private void OnShow(object sender, RoutedEventArgs e)
    {
        ClearErrors();
        var svc = _svc.TaskCenter;
        if (svc is null) { ErrorText.Text = "TaskCenterService 未就绪"; return; }
        var id = TaskIdOrEmpty(); if (id.Length == 0) return;
        var r = svc.Show(id);
        if (!r.Ok) { ShowError(r); return; }
        RenderTask(TaskCenterViewParser.Task(r), "任务详情（已复核 task_digest）");
    }

    private void OnLogs(object sender, RoutedEventArgs e)
    {
        ClearErrors();
        var svc = _svc.TaskCenter;
        if (svc is null) { ErrorText.Text = "TaskCenterService 未就绪"; return; }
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
        AutomationProperties.SetName(LogsSummaryText, "日志切片：" + LogsSummaryText.Text);
    }

    private void OnVerify(object sender, RoutedEventArgs e)
    {
        ClearErrors();
        var svc = _svc.TaskCenter;
        if (svc is null) { ErrorText.Text = "TaskCenterService 未就绪"; return; }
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
            lines.Add("ISSUE " + issue.Code + " @ " + issue.Path + "：" + issue.Message + " · fix：" + issue.Fix);
        }
        StepsText.Text = string.Join("\n", lines);
        StatusText.Text = "复核结果：" + (res.OkValue ? "通过（摘要/产物/事件链一致）" : "未通过（失败/被改，看下方 issues）");
        AutomationProperties.SetName(StatusText, "复核结果：" + StatusText.Text);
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
        AutomationProperties.SetName(ArtifactPathText, "选中产物完整路径：" + (ArtifactPathText.Text ?? ""));
    }

    private async void OnOpenArtifact(object sender, RoutedEventArgs e)
    {
        try
        {
            var i = ArtifactsList.SelectedIndex;
            if (i < 0)
            {
                ErrorText.Text = "[NF-TC-001] 未选中产物 · 修复：先运行或在 show 详情后从产物列表选中一项";
                return;
            }
            var root = _svc.TaskCenter?.Root ?? "";
            var path = ArtifactPathText.Text ?? "";
            var full = path.Split(" · ")[0];
            if (full.Length == 0 || !System.IO.File.Exists(full))
            {
                ErrorText.Text = "[NF-TC-032] 产物文件不存在（" + full + "）· 修复：不要移动/删除 task-center/artifacts/**；用 verify 复核，必要时 retry 生成新 attempt";
                return;
            }
            try
            {
                var uri = new Uri("file:///" + full.Replace('\\', '/'));
                await Launcher.LaunchUriAsync(uri);
                StatusText.Text = "已请求打开产物：" + full + "（root=" + root + "）";
            }
            catch (Exception ex)
            {
                ErrorText.Text = "打开产物失败：" + ex.Message + " · 路径=" + full;
            }
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnOpenArtifact"); }
    }
}
