using System;
using System.Linq;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core.Domain.HumanConfirm;
using NFStudio.CoreClient;
using Windows.System;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-56 人工确认点（恒真）Studio 页（静态面）：经 HumanConfirmationService 调用同一 Rust 核心 op——
/// human-confirm / human-confirm-batch / human-gate / human-gate-apply / human-confirm-show / verify / list。
/// 页面显示：具名人类 principal（id/name/role）与 subject digest；批量逐项状态（已确认 confirmed / 待确认 missing / 阻断 blocked / 缺项）；
/// 无确认的 AI-origin 内容 decision=blocked，不能 export/deliver/mark-reviewed（accepted=true 不能绕过）；非 AI 显示 non_ai 给理由；
/// 已存确认可追到人（human id/name/role/at/reason/method/batch）；被改记录 tamper（invalid）不静默跳过。
/// 键盘 AccessKey/Tab/Enter/Escape + 读屏 AutomationProperties.Name/LiveSetting。
/// 本机 WinUI 构建 / UI smoke / 屏幕读屏器未跑（仅静态面，方案 §10 如实登记）。
/// A-02：JSON 读取全部经 Domain/HumanConfirm 的 typed view / parser / payload / ViewModel。
/// </summary>
public sealed partial class HumanConfirmPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private readonly HumanConfirmPageViewModel _vm = new();
    public HumanConfirmPage()
    {
        InitializeComponent();
    }



    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        _svc = e.Parameter as ServiceGraph ?? _svc;
        base.OnNavigatedTo(e);
        RootText.Text = "数据根：" + (_svc.HumanConfirm?.Root ?? "(未就绪)") +
            " · show/list/verify/gate 只读零写；confirm/batch/gate-apply 是写 op（fs_write + capability edit + consent），还需 confirm=true + 非空 reason" +
            " · 具名人类 principal{id,kind:human,name,role?}；机器/模型身份、空 reason、无 digest 拒；批量必须逐项列全 subject digest（缺项整批拒绝）；确认只增不改不删";
    }


    private void OnPageKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Escape && Frame.CanGoBack) { Frame.GoBack(); e.Handled = true; }
        else if (e.Key == VirtualKey.Enter) { OnGate(sender, new RoutedEventArgs()); e.Handled = true; }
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

    private HumanConfirmSubjectDraft? SingleSubject()
    {
        return HumanConfirmPayloads.Subject(SingleSubjectKindBox.Text, SingleSubjectIdBox.Text, SingleDigestBox.Text);
    }

    // ---------------------------------------------------------------- confirm

    private void OnConfirm(object sender, RoutedEventArgs e)
    {
        ClearErrors();
        var svc = _svc.HumanConfirm;
        if (svc is null) { ErrorText.Text = "服务未就绪"; return; }
        var sub = SingleSubject();
        if (sub is null) { FailureReasonText.Text = "失败原因与修复：subject kind/id 必填；无 digest 拒 NF-HC-004"; return; }
        var r = svc.Confirm(SingleSubjectKindBox.Text, SingleSubjectIdBox.Text, SingleDigestBox.Text,
            PrincipalIdBox.Text, PrincipalNameBox.Text, PrincipalRoleBox.Text, ReasonBox.Text, ConfirmCheck.IsChecked == true);
        if (!r.Ok) { ShowError(r); return; }
        var c = HumanConfirmViewParser.Operation(r) ?? new HumanConfirmOperationView();
        _vm.AcceptOperation(c);
        GateDecisionText.Text = "单条确认已写入：confirmation_id=" + c.FirstConfirmationId +
            " · already=" + c.Already + " · changed=" + c.Changed +
            " · principal=" + c.Principal.Name + " <" + c.Principal.Id + "> role=" + c.Principal.Role +
            " · reason=" + c.Reason + " · receipt_digest=" + c.ReceiptDigest;
        AutomationProperties.SetName(GateDecisionText, "单条确认已写入：" + GateDecisionText.Text);
    }

    // ---------------------------------------------------------------- batch

    private void OnBatch(object sender, RoutedEventArgs e)
    {
        ClearErrors();
        BatchStatusList.Items.Clear();
        var svc = _svc.HumanConfirm;
        if (svc is null) { ErrorText.Text = "服务未就绪"; return; }
        var subjects = HumanConfirmPayloads.ParseSubjects(BatchSubjectsBox.Text);
        if (subjects is null || subjects.Count == 0)
        {
            FailureReasonText.Text = "失败原因与修复：批量必须显式给 subjects JSON 数组（每项 kind/id/digest）；不能只给数量或默认全选（NF-HC-020/021）";
            return;
        }
        var digests = HumanConfirmPayloads.Digests(BatchDigestsBox.Text);
        var r = svc.Batch(subjects, digests, PrincipalIdBox.Text, PrincipalNameBox.Text, PrincipalRoleBox.Text,
            ReasonBox.Text, ConfirmCheck.IsChecked == true);
        if (!r.Ok)
        {
            ShowError(r);
            BatchStatusList.Items.Add("阻断 blocked：批量确认被拒绝（缺项 missing digest 或仅计数/一键全选），整批零写；请逐项列全每个 subject digest 后重试");
            AutomationProperties.SetName(BatchStatusList, "批量确认被拒绝：缺项 missing digest 整批零写，阻断 blocked");
            return;
        }
        var c = HumanConfirmViewParser.Operation(r) ?? new HumanConfirmOperationView();
        _vm.AcceptOperation(c);
        BatchStatusList.Items.Add("批次 " + c.BatchId + " · count=" + c.Count + " · already=" + c.Already + " · method=" + c.Method);
        foreach (var s in c.Subjects)
        {
            BatchStatusList.Items.Add("[已确认 confirmed] " + s.Kind + ":" + s.Id + " digest=" + s.Digest +
                " · 确认人=" + c.Principal.Name + " <" + c.Principal.Id + ">");
        }
        GateDecisionText.Text = "批量确认完成：count=" + c.Count + " · batch_id=" + c.BatchId + " · 缺项=无（全部逐项显式确认）";
        AutomationProperties.SetName(BatchStatusList, "批量确认状态：" + BatchStatusList.Items.Count + " 条，逐项已确认 confirmed");
    }

    // ---------------------------------------------------------------- gate

    private void OnGate(object sender, RoutedEventArgs e)
    {
        ClearErrors();
        var svc = _svc.HumanConfirm;
        if (svc is null) { ErrorText.Text = "服务未就绪"; return; }
        var action = string.IsNullOrWhiteSpace(GateActionBox.Text) ? "export" : GateActionBox.Text.Trim();
        var sub = SingleSubject();
        if (sub is null) { FailureReasonText.Text = "失败原因与修复：gate 需要 subject kind/id/digest（无 digest 拒）"; return; }
        var r = svc.Gate(action, HumanConfirmPayloads.Subjects(sub));
        if (!r.Ok) { ShowError(r); return; }
        var c = HumanConfirmViewParser.Gate(r) ?? new HumanConfirmGateView();
        _vm.AcceptGate(c);
        var decision = c.Decision;
        GateDecisionText.Text = "人工确认门（" + c.Action + "）：decision=" + decision +
            " · allowed=" + c.Allowed + " · blocked=" + c.Blocked +
            " · 待确认 missing=" + (c.Summary?.Missing ?? "") + " · 已确认 confirmed=" + (c.Summary?.Confirmed ?? "") +
            " · 非AI non_ai=" + (c.Summary?.NonAi ?? "") + " · reasons=" + c.Reasons +
            " · gate_digest=" + c.GateDigest;
        BatchStatusList.Items.Clear();
        foreach (var s in c.Subjects)
        {
            var state = s.State;
            var label = state == "confirmed" ? "已确认 confirmed" : state == "non_ai" ? "非AI non_ai（免确认）"
                : state == "invalid_confirmation" ? "被改 tampered / 无效确认" : "待确认 missing";
            BatchStatusList.Items.Add("[" + label + "] " + s.Subject.Kind + ":" + s.Subject.Id +
                " digest=" + s.Subject.Digest + " · ai_origin=" + s.AiOrigin + " · " + s.Reason);
            foreach (var cf in s.Confirmations)
                BatchStatusList.Items.Add("     确认人 " + cf.Principal.Name + " <" + cf.Principal.Id + "> role=" +
                    cf.Principal.Role + " at=" + cf.At + " reason=" + cf.Reason + " method=" + cf.Method);
        }
        if (decision == "blocked")
            FailureReasonText.Text = "阻断 blocked：无匹配 subject digest 的具名人类确认，不可 export/deliver/mark-reviewed；accepted=true 不能绕过；请由具名人类执行 confirm 或 batch 逐项确认";
        AutomationProperties.SetName(GateDecisionText, "门判定：" + GateDecisionText.Text);
    }

    private void OnGateApply(object sender, RoutedEventArgs e)
    {
        ClearErrors();
        var svc = _svc.HumanConfirm;
        if (svc is null) { ErrorText.Text = "服务未就绪"; return; }
        var action = string.IsNullOrWhiteSpace(GateActionBox.Text) ? "deliver" : GateActionBox.Text.Trim();
        var sub = SingleSubject();
        if (sub is null) { FailureReasonText.Text = "失败原因与修复：gate-apply 需要 subject kind/id/digest"; return; }
        var r = svc.GateApply(action, HumanConfirmPayloads.Subjects(sub), ReasonBox.Text, ConfirmCheck.IsChecked == true, "studio");
        if (!r.Ok) { ShowError(r); return; }
        var c = HumanConfirmViewParser.GateApply(r) ?? new HumanConfirmGateApplyView();
        _vm.AcceptGateApply(c);
        GateDecisionText.Text = "门放行 " + c.Action + "：id=" + c.Id + " · already=" + c.Already +
            " · action_digest=" + c.ActionDigest + " · gate_digest=" + c.GateDigest +
            " · 写入 human-gate-actions 回执（仅 allow 放行；blocked 零写 NF-HC-030）";
        AutomationProperties.SetName(GateDecisionText, "门放行：" + GateDecisionText.Text);
    }

    // ---------------------------------------------------------------- show / verify / list

    private void OnShow(object sender, RoutedEventArgs e)
    {
        ClearErrors();
        var svc = _svc.HumanConfirm;
        if (svc is null) { ErrorText.Text = "服务未就绪"; return; }
        var r = svc.Show(ConfirmationIdBox.Text);
        if (!r.Ok) { ShowError(r); return; }
        var c = HumanConfirmViewParser.Confirmation(r) ?? new HumanConfirmConfirmationView();
        _vm.AcceptConfirmation(c);
        ConfirmationsList.Items.Clear();
        ConfirmationsList.Items.Add("[已确认 confirmed] " + c.Id + " · 确认人=" + c.Principal.Name +
            " <" + c.Principal.Id + "> role=" + c.Principal.Role + " · kind=" + c.Principal.Kind +
            " · at=" + c.At + " · reason=" + c.Reason + " · method=" + c.Method +
            " · batch_id=" + c.BatchId + " · subject=" + c.Subject.Kind + ":" + c.Subject.Id +
            " digest=" + c.Subject.Digest + " · confirmation_digest=" + c.ConfirmationDigest);
        GateDecisionText.Text = "确认 " + c.Id + " 复核通过（可追到人：" + c.Principal.Name + " / " + c.Principal.Id + "）";
    }

    private void OnVerify(object sender, RoutedEventArgs e)
    {
        ClearErrors();
        var svc = _svc.HumanConfirm;
        if (svc is null) { ErrorText.Text = "服务未就绪"; return; }
        var r = svc.Verify(ConfirmationIdBox.Text);
        if (!r.Ok) { ShowError(r); return; }
        var c = HumanConfirmViewParser.Verify(r) ?? new HumanConfirmVerifyView();
        _vm.AcceptVerify(c);
        var ok = c.Ok;
        ConfirmationsList.Items.Clear();
        ConfirmationsList.Items.Add((ok == "true" ? "[已确认 confirmed]" : "[被改 tampered / 无效]") + " verify ok=" + ok +
            " · confirmation_id=" + c.ConfirmationId + " · digest=" + c.ConfirmationDigest +
            " · recomputed=" + c.RecomputedDigest + " · issues=" + c.Issues.Count);
        foreach (var i in c.Issues)
            ConfirmationsList.Items.Add("   [ISSUE] " + i.Code + " " + i.Path + " " + i.Message);
        GateDecisionText.Text = ok == "true" ? "复核通过：确认记录未被改" : "复核失败：tamper fail（被改记录不会被视为有效确认）";
    }

    private void OnList(object sender, RoutedEventArgs e)
    {
        ClearErrors();
        var svc = _svc.HumanConfirm;
        if (svc is null) { ErrorText.Text = "服务未就绪"; return; }
        var r = svc.List();
        if (!r.Ok) { ShowError(r); return; }
        var c = HumanConfirmViewParser.Listing(r) ?? new HumanConfirmListView();
        _vm.AcceptList(c);
        ConfirmationsList.Items.Clear();
        ConfirmationsList.Items.Add("确认 " + c.Count + " 条 · 批次 " + c.Batches.Count +
            " · invalid " + c.InvalidCount + " · ok=" + c.Ok + " · list_digest=" + c.ListDigest);
        foreach (var cf in c.Confirmations)
        {
            ConfirmationsList.Items.Add("[已确认 confirmed] " + cf.Id + " · 确认人=" + cf.Principal.Name +
                " <" + cf.Principal.Id + "> role=" + cf.Principal.Role + " · at=" + cf.At +
                " · reason=" + cf.Reason + " · method=" + cf.Method + " · subject=" +
                cf.Subject.Kind + ":" + cf.Subject.Id + " digest=" + cf.Subject.Digest);
        }
        foreach (var b in c.Batches)
            ConfirmationsList.Items.Add("[BATCH] " + b.BatchId + " · 确认人=" + b.Principal.Name +
                " <" + b.Principal.Id + "> · items=" + b.SubjectDigests.Count + " · at=" + b.At);
        foreach (var i in c.Invalid)
            ConfirmationsList.Items.Add("[被改 tampered / INVALID] " + i.Path + " " + i.Code + ": " + i.Message);
        if (!c.OkValue)
            FailureReasonText.Text = "存在被改/损坏的确认记录（invalid）：tamper fail；请恢复原记录，不要手改 human-confirmations/";
        AutomationProperties.SetName(ConfirmationsList, "人工确认列表：" + ConfirmationsList.Items.Count + " 条（含已确认 confirmed / 批次 / tampered invalid）");
    }

    private void OnHelp(object sender, RoutedEventArgs e)
    {
        ErrorText.Text = "";
        FailureReasonText.Text = "帮助：Tab 移动焦点；AccessKey：C=confirm T=batch G=gate X=gate-apply S=show Y=verify L=list H=help B=返回；" +
            "Enter=执行 gate 检查；Escape=返回。读屏：所有控件带 AutomationProperties.Name，判定区 LiveSetting=Assertive。" +
            "无确认的 AI-origin 内容显示阻断 blocked（待确认 missing），不可导出/交付/标已审；accepted=true 不能绕过。" +
            "（WinUI 构建 / UI smoke / 屏幕读屏器未实机跑，仅静态面。）";
        AutomationProperties.SetName(FailureReasonText, "帮助与无障碍说明：" + FailureReasonText.Text);
    }
}
