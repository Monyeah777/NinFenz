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
/// V6-58 统一任务中心 Studio 页（静态面）：经 TaskCenterService 调同一核心 op：
/// task-center-submit / run / cancel / retry / show / list / logs / verify。
/// 页面：提交（kind/title/input|content/pace/idempotency/confirm+reason）→ 统一列表（刷新/选中回填）→
/// 运行/恢复、取消、重试（retry_key）→ 步骤/进度/错误（code/message/fix）/产物（path+digest+bytes+label，可打开）→ 日志切片。
/// 只读 show/list/logs/verify 免 consent；写 op 经核心 fs_write+edit+consent+confirm+reason 校验。
/// 键盘 AccessKey/Tab/Enter/Escape + 读屏 AutomationProperties.Name/LiveSetting。
/// （WinUI 构建 / UI smoke / 屏幕读屏器未实机跑，方案 §10 如实登记。）
/// </summary>
public sealed partial class TaskCenterPage : Page
{
    private readonly List<string> _taskIds = new();

    public TaskCenterPage()
    {
        InitializeComponent();
    }

    private static string S(JsonNode? n)
    {
        if (n is null) return "";
        try { return n.GetValue<string>() ?? ""; }
        catch { return n.ToJsonString(); }
    }

    private static string Err(CoreResponse r) =>
        "[" + (r.Error?.Code ?? "NF-E") + "] " + (r.Error?.Message ?? "核心调用失败") +
        " · 修复：" + (r.Error?.Fix ?? "检查输入与数据根") +
        (string.IsNullOrWhiteSpace(r.Error?.Path) ? "" : " · path=" + r.Error!.Path);

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        base.OnNavigatedTo(e);
        RootText.Text = "数据根：" + (AppServices.TaskCenter?.Root ?? "(未就绪)") +
            " · show/list/logs/verify 只读零写；submit/run/cancel/retry 写 op（fs_write + capability edit + consent；还需 confirm=true + 非空 reason）" +
            " · 所有面同一 <root>/task-center/ 存储，同一 id/task_digest；进度每步落盘；取消立即生效；失败给 error+fix；retry 新 attempt 保留旧记录；产物 root 相对 path+sha256";
    }

    private void OnBack(object sender, RoutedEventArgs e)
    {
        if (Frame.CanGoBack) Frame.GoBack();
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

    private void RenderTask(JsonNode? node, string prefix)
    {
        if (node is null)
        {
            StatusText.Text = prefix + "：结果为空";
            return;
        }
        var p = node["progress"] as JsonObject;
        var err = node["error"] as JsonObject;
        var steps = node["steps"] as JsonArray;
        var artifacts = node["artifacts"] as JsonArray;
        var status = "任务 " + S(node["id"]) + " · " + S(node["kind"]) + " · via " + S(node["submitted_via"]) + " · status=" + S(node["status"]) +
            " · attempt=" + S(node["attempt"]) + " · retry_of=" + (node["retry_of"] is null ? "-" : S(node["retry_of"])) +
            " · progress=" + S(p?["current"]) + "/" + S(p?["total"]) + " (" + S(p?["percent"]) + "%) " + S(p?["message"]) +
            " · digest=" + S(node["task_digest"]);
        StatusText.Text = prefix + "：" + status;
        AutomationProperties.SetName(StatusText, "任务状态：" + status);
        var lines = new List<string> { "title: " + S(node["title"]), "created=" + S(node["created_at"]) + " · updated=" + S(node["updated_at"]) + " · cancel_requested=" + S(node["cancel_requested"]) };
        if (steps is not null)
        {
            foreach (var st in steps)
            {
                lines.Add("step " + S(st?["index"]) + " " + S(st?["name"]) + " [" + S(st?["status"]) + "]" +
                    (S(st?["message"]).Length > 0 ? " · " + S(st!["message"]) : "") +
                    (S(st?["started_at"]).Length > 0 ? " · started=" + S(st!["started_at"]) : "") +
                    (S(st?["finished_at"]).Length > 0 ? " · finished=" + S(st!["finished_at"]) : ""));
            }
        }
        if (err is not null)
        {
            lines.Add("error.code=" + S(err["code"]) + " · message=" + S(err["message"]) + " · fix=" + S(err["fix"]) + " · step=" + S(err["step"]));
        }
        StepsText.Text = string.Join("\n", lines);
        AutomationProperties.SetName(StepsText, "任务步骤与错误：" + string.Join(" | ", lines.Take(2)));
        ArtifactsList.Items.Clear();
        if (artifacts is not null)
        {
            foreach (var a in artifacts)
            {
                ArtifactsList.Items.Add("[" + S(a?["kind"]) + "] " + S(a?["path"]) + " · sha256=" + S(a?["digest"]) + " · bytes=" + S(a?["bytes"]) + " · " + S(a?["label"]) + " · step=" + S(a?["step"]));
            }
        }
        ArtifactPathText.Text = "";
        if (node["logs"] is JsonArray logs && logs.Count > 0)
        {
            LogsList.Items.Clear();
            foreach (var l in logs)
            {
                LogsList.Items.Add("#" + S(l?["seq"]) + " " + S(l?["at"]) + " " + S(l?["level"]) + " " + S(l?["message"]));
            }
            LogsSummaryText.Text = "内嵌日志条数=" + logs.Count + "（更多用 logs 切片读取）";
        }
    }

    // ---------------------------------------------------------------- actions

    private void OnSubmit(object sender, RoutedEventArgs e)
    {
        ClearErrors();
        var svc = AppServices.TaskCenter;
        if (svc is null) { ErrorText.Text = "TaskCenterService 未就绪"; return; }
        var r = svc.Submit(SelectedKind(), TitleBox.Text ?? "", InputBox.Text ?? "", ContentBox.Text ?? "", PaceMs(), IdempotencyBox.Text ?? "", ConfirmCheck.IsChecked == true, ReasonBox.Text ?? "");
        if (!r.Ok) { ShowError(r); return; }
        var res = r.Result as JsonObject;
        var task = res?["task"] as JsonObject;
        if (task is not null)
        {
            TaskIdBox.Text = S(task["id"]);
            RenderTask(task, "已提交（" + S(res?["action"]) + "，already=" + S(res?["already"]) + "）");
        }
        StatusText.Text += " · receipt=" + S(res?["receipt_digest"]);
    }

    private void OnList(object sender, RoutedEventArgs e)
    {
        ClearErrors();
        var svc = AppServices.TaskCenter;
        if (svc is null) { ErrorText.Text = "TaskCenterService 未就绪"; return; }
        var r = svc.List("", FilterStatusBox.Text ?? "", "");
        if (!r.Ok) { ShowError(r); return; }
        var res = r.Result as JsonObject;
        var tasks = res?["tasks"] as JsonArray;
        TasksList.Items.Clear();
        _taskIds.Clear();
        if (tasks is not null)
        {
            foreach (var t in tasks)
            {
                var p = t?["progress"] as JsonObject;
                _taskIds.Add(S(t?["id"]));
                TasksList.Items.Add(S(t?["id"]) + " · " + S(t?["kind"]) + " · via " + S(t?["submitted_via"]) + " · " + S(t?["status"]) +
                    " · " + S(p?["current"]) + "/" + S(p?["total"]) + " " + S(p?["percent"]) + "% · " + S(p?["message"]) +
                    " · attempt=" + S(t?["attempt"]) + " · retry_of=" + (t?["retry_of"] is null ? "-" : S(t?["retry_of"])) + " · " + S(t?["title"]));
            }
        }
        var invalid = res?["invalid"] as JsonArray;
        var inv = invalid is null ? 0 : invalid.Count;
        StatusText.Text = "统一任务列表：legal_total=" + S(res?["total"]) + " · count=" + S(res?["count"]) + " · invalid=" + inv +
            " · list_digest=" + S(res?["list_digest"]) + (inv > 0 ? " · 坏/被改任务列 invalid 不静默跳过（tamper fail-closed）" : "");
        AutomationProperties.SetName(StatusText, "统一任务列表刷新：" + StatusText.Text);
    }

    private void OnTaskSelected(object sender, SelectionChangedEventArgs e)
    {
        var i = TasksList.SelectedIndex;
        if (i >= 0 && i < _taskIds.Count)
        {
            TaskIdBox.Text = _taskIds[i];
            OnShow(sender, e);
        }
    }

    private void OnRun(object sender, RoutedEventArgs e)
    {
        ClearErrors();
        var svc = AppServices.TaskCenter;
        if (svc is null) { ErrorText.Text = "TaskCenterService 未就绪"; return; }
        var id = TaskIdOrEmpty(); if (id.Length == 0) return;
        var r = svc.Run(id, ResumeCheck.IsChecked == true, ConfirmCheck.IsChecked == true, ReasonBox.Text ?? "");
        if (!r.Ok) { ShowError(r); RenderTask(r.Result?["task"], "运行失败"); return; }
        var res = r.Result as JsonObject;
        RenderTask(res?["task"], "运行结束（" + S(res?["action"]) + "，changed=" + S(res?["changed"]) + "，cancelled=" + S(res?["cancelled"]) + "，refused=" + S(res?["refused"]) + "）");
        StatusText.Text += " · receipt=" + S(res?["receipt_digest"]);
    }

    private void OnCancel(object sender, RoutedEventArgs e)
    {
        ClearErrors();
        var svc = AppServices.TaskCenter;
        if (svc is null) { ErrorText.Text = "TaskCenterService 未就绪"; return; }
        var id = TaskIdOrEmpty(); if (id.Length == 0) return;
        var r = svc.Cancel(id, ConfirmCheck.IsChecked == true, ReasonBox.Text ?? "");
        if (!r.Ok) { ShowError(r); RenderTask(r.Result?["task"], "取消失败"); return; }
        var res = r.Result as JsonObject;
        RenderTask(res?["task"], "取消结果（cancelled=" + S(res?["cancelled"]) + "，already=" + S(res?["already"]) + "，refused=" + S(res?["refused"]) + "）");
    }

    private void OnRetry(object sender, RoutedEventArgs e)
    {
        ClearErrors();
        var svc = AppServices.TaskCenter;
        if (svc is null) { ErrorText.Text = "TaskCenterService 未就绪"; return; }
        var id = TaskIdOrEmpty(); if (id.Length == 0) return;
        var r = svc.Retry(id, RetryKeyBox.Text ?? "", ConfirmCheck.IsChecked == true, ReasonBox.Text ?? "");
        if (!r.Ok) { ShowError(r); RenderTask(r.Result?["task"], "重试被拒绝"); return; }
        var res = r.Result as JsonObject;
        var task = res?["task"] as JsonObject;
        if (task is not null) TaskIdBox.Text = S(task["id"]);
        RenderTask(task, "重试结果（attempt=" + S(task?["attempt"]) + "，retry_of=" + S(task?["retry_of"]) + "，already=" + S(res?["already"]) + "；父失败记录保留）");
    }

    private void OnShow(object sender, RoutedEventArgs e)
    {
        ClearErrors();
        var svc = AppServices.TaskCenter;
        if (svc is null) { ErrorText.Text = "TaskCenterService 未就绪"; return; }
        var id = TaskIdOrEmpty(); if (id.Length == 0) return;
        var r = svc.Show(id);
        if (!r.Ok) { ShowError(r); return; }
        RenderTask(r.Result, "任务详情（已复核 task_digest）");
    }

    private void OnLogs(object sender, RoutedEventArgs e)
    {
        ClearErrors();
        var svc = AppServices.TaskCenter;
        if (svc is null) { ErrorText.Text = "TaskCenterService 未就绪"; return; }
        var id = TaskIdOrEmpty(); if (id.Length == 0) return;
        var r = svc.Logs(id, LogLimit(), LevelBox.Text ?? "");
        if (!r.Ok) { ShowError(r); return; }
        var res = r.Result as JsonObject;
        LogsList.Items.Clear();
        var logs = res?["logs"] as JsonArray;
        if (logs is not null)
        {
            foreach (var l in logs)
            {
                LogsList.Items.Add("#" + S(l?["seq"]) + " " + S(l?["at"]) + " " + S(l?["level"]) + " " + S(l?["message"]) + " · step=" + S(l?["step"]));
            }
        }
        LogsSummaryText.Text = "task_id=" + S(res?["task_id"]) + " · status=" + S(res?["status"]) + " · level=" + (S(res?["level"]).Length == 0 ? "(all)" : S(res?["level"])) +
            " · total=" + S(res?["total"]) + " · count=" + S(res?["count"]) + " · truncated=" + S(res?["truncated"]) + " · log_digest=" + S(res?["log_digest"]);
        AutomationProperties.SetName(LogsSummaryText, "日志切片：" + LogsSummaryText.Text);
    }

    private void OnVerify(object sender, RoutedEventArgs e)
    {
        ClearErrors();
        var svc = AppServices.TaskCenter;
        if (svc is null) { ErrorText.Text = "TaskCenterService 未就绪"; return; }
        var id = TaskIdOrEmpty(); if (id.Length == 0) return;
        var r = svc.Verify(id);
        if (!r.Ok) { ShowError(r); return; }
        var res = r.Result as JsonObject;
        var issues = res?["issues"] as JsonArray;
        var lines = new List<string>
        {
            "ok=" + S(res?["ok"]) + " · task_digest=" + S(res?["task_digest"]) + " · recomputed=" + S(res?["recomputed_task_digest"]) +
            " · events_checked=" + S(res?["events_checked"]) + " · events_ok=" + S(res?["events_ok"]) + " · verify_digest=" + S(res?["verify_digest"]),
        };
        if (res?["artifacts"] is JsonArray arts)
        {
            foreach (var a in arts)
            {
                lines.Add("artifact " + S(a?["path"]) + " · exists=" + S(a?["exists"]) + " · ok=" + S(a?["ok"]) + " · digest=" + S(a?["digest"]) + " · actual=" + S(a?["actual_digest"]));
            }
        }
        if (issues is not null)
        {
            foreach (var i in issues)
            {
                lines.Add("ISSUE " + S(i?["code"]) + " @ " + S(i?["path"]) + "：" + S(i?["message"]) + " · fix：" + S(i?["fix"]));
            }
        }
        StepsText.Text = string.Join("\n", lines);
        StatusText.Text = "复核结果：" + (S(res?["ok"]) == "true" || S(res?["ok"]) == "True" ? "通过（摘要/产物/事件链一致）" : "未通过（失败/被改，看下方 issues）");
        AutomationProperties.SetName(StatusText, "复核结果：" + StatusText.Text);
    }

    private void OnArtifactSelected(object sender, SelectionChangedEventArgs e)
    {
        var i = ArtifactsList.SelectedIndex;
        var root = AppServices.TaskCenter?.Root ?? "";
        var art = ArtifactsList.Items.Count > i && i >= 0 ? ArtifactsList.Items[i] as string ?? "" : "";
        // 显示完整路径最直观：从当前条目里取 root 相对 path 并拼接；打开由 OnOpenArtifact 完成。
        var marker = "[";
        var pathStart = art.IndexOf("] ") + 2;
        var pathEnd = art.IndexOf(" · sha256=");
        var rel = pathStart >= 2 && pathEnd > pathStart ? art.Substring(pathStart, pathEnd - pathStart) : "";
        ArtifactPathText.Text = rel.Length > 0 ? System.IO.Path.Combine(root, rel.Replace('/', System.IO.Path.DirectorySeparatorChar)) + " · " + art : art;
        AutomationProperties.SetName(ArtifactPathText, "选中产物完整路径：" + (ArtifactPathText.Text ?? ""));
    }

    private async void OnOpenArtifact(object sender, RoutedEventArgs e)
    {
        var i = ArtifactsList.SelectedIndex;
        if (i < 0)
        {
            ErrorText.Text = "[NF-TC-001] 未选中产物 · 修复：先运行或在 show 详情后从产物列表选中一项";
            return;
        }
        var root = AppServices.TaskCenter?.Root ?? "";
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
}
