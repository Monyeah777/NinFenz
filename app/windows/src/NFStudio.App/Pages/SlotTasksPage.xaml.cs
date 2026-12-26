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
        RootText.Text = UxText.Format("UxCode_SlotTasks_RootTextFormat",
            _svc.SlotTasks?.Root ?? UxText.Get("UxCode_SlotTasks_RootNotReady"));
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
            (isAcc ? UxText.Get("UxCode_SlotTasks_SubmissionAcceptedTag") : UxText.Get("UxCode_SlotTasks_SubmissionRejectedTag")) + " submission " + r.Id + " · submission_digest=" + r.SubmissionDigest +
                " · output_digest=" + r.OutputDigest + " · task_id=" + r.TaskId + " · task_digest=" + r.TaskDigest +
                " · model=" + r.ModelJson,
            isAcc ? UxText.Get("UxCode_SlotTasks_SubmissionAllPassed") : UxText.Get("UxCode_SlotTasks_SubmissionFailedCheck"),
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
        VerdictText.Text = UxText.Get("UxCode_SlotTasks_SlotsReadonlyVerdict");
        ShowIssues(null);
    }

    private void OnValidate(object sender, RoutedEventArgs e)
    {
        if (_svc.SlotTasks is null || _vm is null) { ShowSlotTasksServiceUnavailable(); return; }
        ClearOutputs();
        var call = _vm.Validate(TaskBox.Text);
        if (call.Value is not { } r) { ShowSlotTasksFailure(Err(call.Response)); return; }
        if (r.Task is { } task) ShowTask(task, r.Slot);
        else if (TaskBox.Text.Trim().Length > 0) TaskCardText.Text = UxText.Get("UxCode_SlotTasks_TaskCardNotGenerated");
        DigestText.Text = SlotTaskText.ValidateStatus(r);
        var n = ShowIssues(r.Issues);
        ErrorText.Text = n == 0 ? "" : Err(call.Response);
        VerdictText.Text = n == 0
            ? UxText.Get("UxCode_SlotTasks_ValidateValidVerdict")
            : UxText.Format("UxCode_SlotTasks_ValidateInvalidVerdictFormat", n);
    }

    private void OnCreate(object sender, RoutedEventArgs e)
    {
        if (_svc.SlotTasks is null || _vm is null) { ShowSlotTasksServiceUnavailable(); return; }
        ClearOutputs();
        if (ConfirmCheckBox.IsChecked != true)
        {
            ErrorText.Text = UxText.Get("UxCode_SlotTasks_CreateConfirmRequiredError");
            return;
        }
        if (string.IsNullOrWhiteSpace(ReasonBox.Text))
        {
            ErrorText.Text = UxText.Get("UxCode_SlotTasks_CreateReasonRequiredError");
            return;
        }
        var call = _vm.Create(TaskBox.Text, true, ReasonBox.Text);
        if (call.Value is { } r && r.Action == "create" && r.Ok)
        {
            ErrorText.Text = "";
            ShowTask(r.Task ?? new SlotTaskView(), r.Slot);
            DigestText.Text = SlotTaskText.CreateSavedDigest(r);
            if (string.IsNullOrWhiteSpace(TaskIdBox.Text)) TaskIdBox.Text = r.TaskId;
            VerdictText.Text = UxText.Get("UxCode_SlotTasks_CreateSavedVerdict");
            ShowIssues(null);
            return;
        }
        ErrorText.Text = Err(call.Response);
        if (call.Value is { } vr)
        {
            if (vr.Task is { } task) ShowTask(task, vr.Slot);
            var n = ShowIssues(vr.Issues);
            DigestText.Text = SlotTaskText.CreateRejectedDigest(vr);
            VerdictText.Text = UxText.Format("UxCode_SlotTasks_CreateRejectedVerdictFormat", n);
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
        VerdictText.Text = n == 0 ? UxText.Get("UxCode_SlotTasks_StoredVerifyPassedVerdict") : UxText.Format("UxCode_SlotTasks_StoredVerifyFailedVerdictFormat", n);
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
            if (call.Response.Error is null) { ShowIssues(r.Issues); VerdictText.Text += UxText.Get("UxCode_SlotTasks_SubmitReadonlySuffix"); }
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
            ErrorText.Text = UxText.Get("UxCode_SlotTasks_AcceptConfirmRequiredError");
            return;
        }
        if (string.IsNullOrWhiteSpace(ReasonBox.Text))
        {
            ErrorText.Text = UxText.Get("UxCode_SlotTasks_AcceptReasonRequiredError");
            return;
        }
        var call = _vm.Accept(TaskIdBox.Text, OutputBox.Text, true, ReasonBox.Text, ModelProviderBox.Text, ModelNameBox.Text, ModelIdBox.Text);
        if (call.Response.Error is null && call.Value is { } r && r.Action == "accept")
        {
            ErrorText.Text = "";
            if (r.Task is { } task) ShowTask(task, r.Slot);
            DigestText.Text = SlotTaskText.AcceptDigest(r);
            VerdictText.Text = UxText.Format("UxCode_SlotTasks_AcceptSucceededVerdictFormat",
                r.SubmissionPath, r.AcceptancePath, r.SlotDigest);
            ShowIssues(null);
            return;
        }
        ErrorText.Text = Err(call.Response);
        if (call.Value?.Submission is { } sub)
        {
            ShowSubmission(sub);
            VerdictText.Text = UxText.Format("UxCode_SlotTasks_AcceptRejectedVerdictFormat", VerdictText.Text);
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
        VerdictText.Text = n == 0 ? UxText.Get("UxCode_SlotTasks_VerifyPassedVerdict")
                                  : UxText.Format("UxCode_SlotTasks_VerifyFailedVerdictFormat", n);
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
        VerdictText.Text = n == 0 ? (r.AcceptedBool ? UxText.Get("UxCode_SlotTasks_ChainCompleteAccepted") : UxText.Get("UxCode_SlotTasks_ChainCompleteNotAccepted"))
                                  : UxText.Format("UxCode_SlotTasks_ChainHasIssuesFormat", n);
        ErrorText.Text = call.Response.Error is null ? "" : Err(call.Response);
    }
}
