using System;
using System.Collections.Generic;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core.Domain.SlotTasks;
using NFStudio.CoreClient;
using Windows.System;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-45 槽位任务合同 Studio 页（静态面）：经 SlotTasksService 调同一核心 op
/// slot-task-slots / validate / create / show / list / submit / accept / verify / chain。
/// 任务卡显示 task_id/task_digest/slot(form/unit/path/template)/解析 mode+slot_digest/input/context refs/output_schema/constraints/acceptance；
/// 候选输出 submit 只读判定 [ACCEPTED]/[REJECTED]+checks；accept 写门只有全过才入稿，拒绝给 issues code/path/fix；
/// create/accept 需勾选确认 + 非空原因（NF-STASK-030/031/032/033，零写）；键盘 AccessKey/Tab/Enter/Escape + AccessKey + 读屏 AutomationProperties.Name/LiveSetting。
/// A-02：读/展示路径全部经 Domain/SlotTasks 的 typed view/parser/VM；页面不碰 JSON 节点。
/// （本机 WinUI 构建 / UI smoke / 屏幕读屏器未跑，方案 §10 如实登记）。
/// </summary>
public sealed partial class SlotTasksPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private SlotTasksPageViewModel? _vm;

    public SlotTasksPage()
    {
        InitializeComponent();
    }



    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        _svc = e.Parameter as ServiceGraph ?? _svc;
        _vm = _svc.SlotTasks is null ? null : new SlotTasksPageViewModel(_svc.SlotTasks);
        base.OnNavigatedTo(e);
        RootText.Text = "数据根：" + (_svc.SlotTasks?.Root ?? "(未就绪)") +
            " · slots/validate/show/list/submit/verify/chain 只读不写数据根；只有 create 写 slot-tasks/<id>.json，accept 写 slot-task-submissions/ + slot-task-acceptances/（无效零写）";
    }


    private void OnPageKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Escape && Frame.CanGoBack) { Frame.GoBack(); e.Handled = true; }
    }

    private void OnTaskIdKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Enter) { OnShow(sender, e); e.Handled = true; }
    }

    private void OnReasonKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Enter)
        {
            if (!string.IsNullOrWhiteSpace(TaskIdBox.Text)) OnAccept(sender, e); else OnCreate(sender, e);
            e.Handled = true;
        }
    }

    private void OnModelNameKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Enter) { OnSubmit(sender, e); e.Handled = true; }
    }

    private void ShowTask(SlotTaskView task, SlotResolutionView? slot)
    {
        TaskCardText.Text = SlotTaskText.TaskCard(task, slot);
    }

    private int ShowIssues(IReadOnlyList<SlotTaskIssueView>? issues)
    {
        IssuesList.Items.Clear();
        HideNoIssues();
        var n = 0;
        if (issues is not null)
        {
            foreach (var i in issues)
            {
                n++;
                IssuesList.Items.Add(SlotTaskText.IssueLine(i));
            }
        }
        if (n == 0) ShowNoIssues();
        return n;
    }

    private void ShowSubmission(SlotSubmissionView r)
    {
        var isAcc = r.Status == "accepted";
        var detail = new List<string>
        {
            (isAcc ? "[ACCEPTED 已接受]" : "[REJECTED 已拒绝]") + " submission " + r.Id + " · submission_digest=" + r.SubmissionDigest +
                " · output_digest=" + r.OutputDigest + " · task_id=" + r.TaskId + " · task_digest=" + r.TaskDigest +
                " · model=" + r.ModelJson,
            isAcc ? "全部 schema+constraints+acceptance 检查通过；只有 slot-task accept 写门（确认+原因）才能入稿" : "不合 schema/constraints/acceptance：不能 accepted、不能入稿（按 issues 的 path/fix 修输出）",
        };
        foreach (var c in r.Checks)
            detail.Add("  check " + c.Id + " [" + c.Kind + "] " + c.Verdict + " @ " + c.Path + " — " + c.Message);
        var n = ShowIssues(r.Issues);
        VerdictText.Text = string.Join("\n", detail) + " · issues=" + n;
    }

    private void ClearOutputs()
    {
        ErrorText.Text = "";
        VerdictText.Text = "";
        DigestText.Text = "";
        ListText.Text = "";
        IssuesList.Items.Clear();
        ResetStateViews();
    }

    private void OnSlots(object sender, RoutedEventArgs e)
    {
        if (_svc.SlotTasks is null || _vm is null) { ShowSlotTasksServiceUnavailable(); return; }
        var call = _vm.Slots();
        if (call.Value is not { } r) { ShowSlotTasksFailure(Err(call.Response)); return; }
        ErrorText.Text = "";
        ErrorState.Hide();
        ListText.Text = SlotTaskText.SlotsList(r);
        VerdictText.Text = "槽位清单（只读）：模板单元槽 path=units.<unit_id>；placement 槽必须逐字匹配真实 projection graph 的 (form, unit_id, path)";
        ShowIssues(null);
    }

    private void OnValidate(object sender, RoutedEventArgs e)
    {
        if (_svc.SlotTasks is null || _vm is null) { ShowSlotTasksServiceUnavailable(); return; }
        ClearOutputs();
        var call = _vm.Validate(TaskBox.Text);
        if (call.Value is not { } r) { ShowSlotTasksFailure(Err(call.Response)); return; }
        if (r.Task is { } task) ShowTask(task, r.Slot);
        else if (TaskBox.Text.Trim().Length > 0) TaskCardText.Text = "任务卡：未生成（草稿校验不过：无槽位 / 字段非法 / output_schema 非封闭子集等）";
        DigestText.Text = SlotTaskText.ValidateStatus(r);
        var n = ShowIssues(r.Issues);
        ErrorText.Text = n == 0 ? "" : Err(call.Response);
        VerdictText.Text = n == 0
            ? "任务合同有效：槽位真实可解析、refs digest 相符、output_schema 在封闭子集内、constraints/acceptance 定义合法、task_digest 可复算"
            : "任务合同无效：共 " + n + " 条 issue（见清单；修好后再校验/保存）";
    }

    private void OnCreate(object sender, RoutedEventArgs e)
    {
        if (_svc.SlotTasks is null || _vm is null) { ShowSlotTasksServiceUnavailable(); return; }
        ClearOutputs();
        if (ConfirmCheckBox.IsChecked != true)
        {
            ErrorText.Text = "[NF-STASK-030] 保存任务被拒绝：缺少显式确认（请勾选确认框）；修复：先校验任务合同，勾选确认并填非空原因后再保存；零写";
            return;
        }
        if (string.IsNullOrWhiteSpace(ReasonBox.Text))
        {
            ErrorText.Text = "[NF-STASK-031] 保存任务被拒绝：原因不能为空；修复：填写非空原因后再保存；零写";
            return;
        }
        var call = _vm.Create(TaskBox.Text, true, ReasonBox.Text);
        if (call.Value is { } r && r.Action == "create" && r.Ok)
        {
            ErrorText.Text = "";
            ShowTask(r.Task ?? new SlotTaskView(), r.Slot);
            DigestText.Text = SlotTaskText.CreateSavedDigest(r);
            if (string.IsNullOrWhiteSpace(TaskIdBox.Text)) TaskIdBox.Text = r.TaskId;
            VerdictText.Text = "任务已保存（同合同重复保存幂等 already=true；任务不可变：任何合同内容改动都是新摘要新任务）";
            ShowIssues(null);
            return;
        }
        ErrorText.Text = Err(call.Response);
        if (call.Value is { } vr)
        {
            if (vr.Task is { } task) ShowTask(task, vr.Slot);
            var n = ShowIssues(vr.Issues);
            DigestText.Text = SlotTaskText.CreateRejectedDigest(vr);
            VerdictText.Text = "任务保存被拒绝（零写）：任务合同不合法，共 " + n + " 条 issue";
        }
    }

    private void OnShow(object sender, RoutedEventArgs e)
    {
        if (_svc.SlotTasks is null || _vm is null) { ShowSlotTasksServiceUnavailable(); return; }
        ClearOutputs();
        var call = _vm.Show(TaskIdBox.Text);
        if (call.Value is not { } r) { ShowSlotTasksFailure(Err(call.Response)); return; }
        if (r.Task is { } task) ShowTask(task, r.Slot);
        var n = ShowIssues(r.Issues);
        DigestText.Text = SlotTaskText.StoredStatus(r);
        VerdictText.Text = n == 0 ? "已存任务复核通过（source=stored）：id/task_digest 可复算、槽位仍可解析、refs 未陈旧" : "已存任务复核不过：" + n + " 条 issue";
    }

    private void OnList(object sender, RoutedEventArgs e)
    {
        if (_svc.SlotTasks is null || _vm is null) { ShowSlotTasksServiceUnavailable(); return; }
        ClearOutputs();
        var call = _vm.List();
        if (call.Value is not { } r) { ShowSlotTasksFailure(Err(call.Response)); return; }
        ListText.Text = SlotTaskText.TaskList(r);
    }

    private void OnSubmit(object sender, RoutedEventArgs e)
    {
        if (_svc.SlotTasks is null || _vm is null) { ShowSlotTasksServiceUnavailable(); return; }
        ClearOutputs();
        var call = _vm.Submit(TaskIdBox.Text, OutputBox.Text, ModelProviderBox.Text, ModelNameBox.Text, ModelIdBox.Text);
        if (call.Value is { } r)
        {
            ShowSubmission(r);
            ErrorText.Text = call.Response.Error is null ? "" : Err(call.Response);
            if (call.Response.Error is null) { ShowIssues(r.Issues); VerdictText.Text += " · 只读，不写 root"; }
        }
        else
        {
            ShowSlotTasksFailure(Err(call.Response));
        }
    }

    private void OnAccept(object sender, RoutedEventArgs e)
    {
        if (_svc.SlotTasks is null || _vm is null) { ShowSlotTasksServiceUnavailable(); return; }
        ClearOutputs();
        if (ConfirmCheckBox.IsChecked != true)
        {
            ErrorText.Text = "[NF-STASK-032] 入稿被拒绝：缺少显式确认（请勾选确认框）；修复：先看候选判定，勾选确认并填非空原因后再入稿；零写";
            return;
        }
        if (string.IsNullOrWhiteSpace(ReasonBox.Text))
        {
            ErrorText.Text = "[NF-STASK-033] 入稿被拒绝：原因不能为空；修复：填写非空原因后再入稿；零写";
            return;
        }
        var call = _vm.Accept(TaskIdBox.Text, OutputBox.Text, true, ReasonBox.Text, ModelProviderBox.Text, ModelNameBox.Text, ModelIdBox.Text);
        if (call.Response.Error is null && call.Value is { } r && r.Action == "accept")
        {
            ErrorText.Text = "";
            if (r.Task is { } task) ShowTask(task, r.Slot);
            DigestText.Text = SlotTaskText.AcceptDigest(r);
            VerdictText.Text = "[ACCEPTED 已入稿] 任务 → 槽位 → 提交 → 入稿记录 可追；submission_path=" + r.SubmissionPath +
                               " · acceptance_path=" + r.AcceptancePath + " · slot_digest=" + r.SlotDigest +
                               " · 同 task+output+model 重放幂等 already=true";
            ShowIssues(null);
            return;
        }
        ErrorText.Text = Err(call.Response);
        if (call.Value?.Submission is { } sub)
        {
            ShowSubmission(sub);
            VerdictText.Text = "入稿被拒绝（零写，不能入稿）：\n" + VerdictText.Text;
        }
    }

    private void OnVerify(object sender, RoutedEventArgs e)
    {
        if (_svc.SlotTasks is null || _vm is null) { ShowSlotTasksServiceUnavailable(); return; }
        ClearOutputs();
        var call = _vm.Verify(TaskIdBox.Text);
        if (call.Value is not { } r) { ShowSlotTasksFailure(Err(call.Response)); return; }
        var n = ShowIssues(r.Issues);
        DigestText.Text = SlotTaskText.VerifyDigest(r);
        VerdictText.Text = n == 0 ? "复核通过：task/submission/acceptance schema 与 id/digest 复算一致、重算 status 一致、入稿链有效"
                                  : "复核不过：" + n + " 条 issue（被改/伪造摘要/链断/槽位失效/refs 陈旧 → 不能信任）";
        ErrorText.Text = call.Response.Error is null ? "" : Err(call.Response);
    }

    private void OnChain(object sender, RoutedEventArgs e)
    {
        if (_svc.SlotTasks is null || _vm is null) { ShowSlotTasksServiceUnavailable(); return; }
        ClearOutputs();
        var call = _vm.Chain(TaskIdBox.Text);
        if (call.Value is not { } r) { ShowSlotTasksFailure(Err(call.Response)); return; }
        ListText.Text = SlotTaskText.ChainList(r);
        var n = ShowIssues(r.Issues);
        VerdictText.Text = n == 0 ? (r.AcceptedBool ? "链完整：已被接受并入稿（重算 digest/status/验收通过）" : "链完整：尚无有效入稿记录（未 accepted）")
                                  : "链有问题：" + n + " 条 issue（坏/被改/链断记录不静默跳过）";
        ErrorText.Text = call.Response.Error is null ? "" : Err(call.Response);
    }
}
