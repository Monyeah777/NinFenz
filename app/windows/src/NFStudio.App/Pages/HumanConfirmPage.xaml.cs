using System;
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
/// V6-56 人工确认点（恒真）Studio 页（静态面）：经 HumanConfirmationService 调用同一 Rust 核心 op——
/// human-confirm / human-confirm-batch / human-gate / human-gate-apply / human-confirm-show / verify / list。
/// 页面显示：具名人类 principal（id/name/role）与 subject digest；批量逐项状态（已确认 confirmed / 待确认 missing / 阻断 blocked / 缺项）；
/// 无确认的 AI-origin 内容 decision=blocked，不能 export/deliver/mark-reviewed（accepted=true 不能绕过）；非 AI 显示 non_ai 给理由；
/// 已存确认可追到人（human id/name/role/at/reason/method/batch）；被改记录 tamper（invalid）不静默跳过。
/// 键盘 AccessKey/Tab/Enter/Escape + 读屏 AutomationProperties.Name/LiveSetting。
/// 本机 WinUI 构建 / UI smoke / 屏幕读屏器未跑（仅静态面，方案 §10 如实登记）。
/// </summary>
public sealed partial class HumanConfirmPage : Page
{
    public HumanConfirmPage()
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
        RootText.Text = "数据根：" + (AppServices.HumanConfirm?.Root ?? "(未就绪)") +
            " · show/list/verify/gate 只读零写；confirm/batch/gate-apply 是写 op（fs_write + capability edit + consent），还需 confirm=true + 非空 reason" +
            " · 具名人类 principal{id,kind:human,name,role?}；机器/模型身份、空 reason、无 digest 拒；批量必须逐项列全 subject digest（缺项整批拒绝）；确认只增不改不删";
    }

    private void OnBack(object sender, RoutedEventArgs e)
    {
        if (Frame.CanGoBack) Frame.GoBack();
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

    private JsonObject? SingleSubject()
    {
        var kind = SingleSubjectKindBox.Text.Trim();
        var id = SingleSubjectIdBox.Text.Trim();
        var digest = SingleDigestBox.Text.Trim();
        if (kind.Length == 0 || id.Length == 0) return null;
        return new JsonObject { ["kind"] = kind, ["id"] = id, ["digest"] = digest };
    }

    // ---------------------------------------------------------------- confirm

    private void OnConfirm(object sender, RoutedEventArgs e)
    {
        ClearErrors();
        var svc = AppServices.HumanConfirm;
        if (svc is null) { ErrorText.Text = "服务未就绪"; return; }
        var sub = SingleSubject();
        if (sub is null) { FailureReasonText.Text = "失败原因与修复：subject kind/id 必填；无 digest 拒 NF-HC-004"; return; }
        var r = svc.Confirm(SingleSubjectKindBox.Text, SingleSubjectIdBox.Text, SingleDigestBox.Text,
            PrincipalIdBox.Text, PrincipalNameBox.Text, PrincipalRoleBox.Text, ReasonBox.Text, ConfirmCheck.IsChecked == true);
        if (!r.Ok) { ShowError(r); return; }
        var c = r.StructuredContent;
        GateDecisionText.Text = "单条确认已写入：confirmation_id=" + S(c?["confirmation_ids"]?[0]) +
            " · already=" + S(c?["already"]) + " · changed=" + S(c?["changed"]) +
            " · principal=" + S(c?["principal"]?["name"]) + " <" + S(c?["principal"]?["id"]) + "> role=" + S(c?["principal"]?["role"]) +
            " · reason=" + S(c?["reason"]) + " · receipt_digest=" + S(c?["receipt_digest"]);
        AutomationProperties.SetName(GateDecisionText, "单条确认已写入：" + GateDecisionText.Text);
    }

    // ---------------------------------------------------------------- batch

    private void OnBatch(object sender, RoutedEventArgs e)
    {
        ClearErrors();
        BatchStatusList.Items.Clear();
        var svc = AppServices.HumanConfirm;
        if (svc is null) { ErrorText.Text = "服务未就绪"; return; }
        JsonArray? subjects = null;
        try { subjects = JsonNode.Parse(BatchSubjectsBox.Text) as JsonArray; } catch { subjects = null; }
        if (subjects is null || subjects.Count == 0)
        {
            FailureReasonText.Text = "失败原因与修复：批量必须显式给 subjects JSON 数组（每项 kind/id/digest）；不能只给数量或默认全选（NF-HC-020/021）";
            return;
        }
        var digests = new JsonArray();
        foreach (var line in (BatchDigestsBox.Text ?? "").Split(new[] { '\n', '\r', ',', ' ' }, StringSplitOptions.RemoveEmptyEntries))
        {
            var d = line.Trim();
            if (d.Length > 0) digests.Add(d);
        }
        var r = svc.Batch(subjects, digests, PrincipalIdBox.Text, PrincipalNameBox.Text, PrincipalRoleBox.Text,
            ReasonBox.Text, ConfirmCheck.IsChecked == true);
        if (!r.Ok)
        {
            ShowError(r);
            BatchStatusList.Items.Add("阻断 blocked：批量确认被拒绝（缺项 missing digest 或仅计数/一键全选），整批零写；请逐项列全每个 subject digest 后重试");
            AutomationProperties.SetName(BatchStatusList, "批量确认被拒绝：缺项 missing digest 整批零写，阻断 blocked");
            return;
        }
        var c = r.StructuredContent;
        BatchStatusList.Items.Add("批次 " + S(c?["batch_id"]) + " · count=" + S(c?["count"]) + " · already=" + S(c?["already"]) + " · method=" + S(c?["method"]));
        foreach (var s in (c?["subjects"]?.AsArray() ?? new JsonArray()))
        {
            var sub = s?["subject"] ?? s;
            BatchStatusList.Items.Add("[已确认 confirmed] " + S(sub?["kind"]) + ":" + S(sub?["id"]) + " digest=" + S(sub?["digest"]) +
                " · 确认人=" + S(c?["principal"]?["name"]) + " <" + S(c?["principal"]?["id"]) + ">");
        }
        GateDecisionText.Text = "批量确认完成：count=" + S(c?["count"]) + " · batch_id=" + S(c?["batch_id"]) + " · 缺项=无（全部逐项显式确认）";
        AutomationProperties.SetName(BatchStatusList, "批量确认状态：" + BatchStatusList.Items.Count + " 条，逐项已确认 confirmed");
    }

    // ---------------------------------------------------------------- gate

    private void OnGate(object sender, RoutedEventArgs e)
    {
        ClearErrors();
        var svc = AppServices.HumanConfirm;
        if (svc is null) { ErrorText.Text = "服务未就绪"; return; }
        var action = string.IsNullOrWhiteSpace(GateActionBox.Text) ? "export" : GateActionBox.Text.Trim();
        var sub = SingleSubject();
        if (sub is null) { FailureReasonText.Text = "失败原因与修复：gate 需要 subject kind/id/digest（无 digest 拒）"; return; }
        var r = svc.Gate(action, new JsonArray { sub });
        if (!r.Ok) { ShowError(r); return; }
        var c = r.StructuredContent;
        var decision = S(c?["decision"]);
        GateDecisionText.Text = "人工确认门（" + S(c?["action"]) + "）：decision=" + decision +
            " · allowed=" + S(c?["allowed"]) + " · blocked=" + S(c?["blocked"]) +
            " · 待确认 missing=" + S(c?["summary"]?["missing"]) + " · 已确认 confirmed=" + S(c?["summary"]?["confirmed"]) +
            " · 非AI non_ai=" + S(c?["summary"]?["non_ai"]) + " · reasons=" + S(c?["reasons"]) +
            " · gate_digest=" + S(c?["gate_digest"]);
        BatchStatusList.Items.Clear();
        foreach (var s in (c?["subjects"]?.AsArray() ?? new JsonArray()))
        {
            var state = S(s?["state"]);
            var label = state == "confirmed" ? "已确认 confirmed" : state == "non_ai" ? "非AI non_ai（免确认）"
                : state == "invalid_confirmation" ? "被改 tampered / 无效确认" : "待确认 missing";
            BatchStatusList.Items.Add("[" + label + "] " + S(s?["subject"]?["kind"]) + ":" + S(s?["subject"]?["id"]) +
                " digest=" + S(s?["subject"]?["digest"]) + " · ai_origin=" + S(s?["ai_origin"]) + " · " + S(s?["reason"]));
            foreach (var cf in (s?["confirmations"]?.AsArray() ?? new JsonArray()))
                BatchStatusList.Items.Add("     确认人 " + S(cf?["principal"]?["name"]) + " <" + S(cf?["principal"]?["id"]) + "> role=" +
                    S(cf?["principal"]?["role"]) + " at=" + S(cf?["at"]) + " reason=" + S(cf?["reason"]) + " method=" + S(cf?["method"]));
        }
        if (decision == "blocked")
            FailureReasonText.Text = "阻断 blocked：无匹配 subject digest 的具名人类确认，不可 export/deliver/mark-reviewed；accepted=true 不能绕过；请由具名人类执行 confirm 或 batch 逐项确认";
        AutomationProperties.SetName(GateDecisionText, "门判定：" + GateDecisionText.Text);
    }

    private void OnGateApply(object sender, RoutedEventArgs e)
    {
        ClearErrors();
        var svc = AppServices.HumanConfirm;
        if (svc is null) { ErrorText.Text = "服务未就绪"; return; }
        var action = string.IsNullOrWhiteSpace(GateActionBox.Text) ? "deliver" : GateActionBox.Text.Trim();
        var sub = SingleSubject();
        if (sub is null) { FailureReasonText.Text = "失败原因与修复：gate-apply 需要 subject kind/id/digest"; return; }
        var r = svc.GateApply(action, new JsonArray { sub }, ReasonBox.Text, ConfirmCheck.IsChecked == true, "studio");
        if (!r.Ok) { ShowError(r); return; }
        var c = r.StructuredContent;
        GateDecisionText.Text = "门放行 " + S(c?["action"]) + "：id=" + S(c?["id"]) + " · already=" + S(c?["already"]) +
            " · action_digest=" + S(c?["action_digest"]) + " · gate_digest=" + S(c?["gate_digest"]) +
            " · 写入 human-gate-actions 回执（仅 allow 放行；blocked 零写 NF-HC-030）";
        AutomationProperties.SetName(GateDecisionText, "门放行：" + GateDecisionText.Text);
    }

    // ---------------------------------------------------------------- show / verify / list

    private void OnShow(object sender, RoutedEventArgs e)
    {
        ClearErrors();
        var svc = AppServices.HumanConfirm;
        if (svc is null) { ErrorText.Text = "服务未就绪"; return; }
        var r = svc.Show(ConfirmationIdBox.Text);
        if (!r.Ok) { ShowError(r); return; }
        var c = r.StructuredContent;
        ConfirmationsList.Items.Clear();
        ConfirmationsList.Items.Add("[已确认 confirmed] " + S(c?["id"]) + " · 确认人=" + S(c?["principal"]?["name"]) +
            " <" + S(c?["principal"]?["id"]) + "> role=" + S(c?["principal"]?["role"]) + " · kind=" + S(c?["principal"]?["kind"]) +
            " · at=" + S(c?["at"]) + " · reason=" + S(c?["reason"]) + " · method=" + S(c?["method"]) +
            " · batch_id=" + S(c?["batch_id"]) + " · subject=" + S(c?["subject"]?["kind"]) + ":" + S(c?["subject"]?["id"]) +
            " digest=" + S(c?["subject"]?["digest"]) + " · confirmation_digest=" + S(c?["confirmation_digest"]));
        GateDecisionText.Text = "确认 " + S(c?["id"]) + " 复核通过（可追到人：" + S(c?["principal"]?["name"]) + " / " + S(c?["principal"]?["id"]) + "）";
    }

    private void OnVerify(object sender, RoutedEventArgs e)
    {
        ClearErrors();
        var svc = AppServices.HumanConfirm;
        if (svc is null) { ErrorText.Text = "服务未就绪"; return; }
        var r = svc.Verify(ConfirmationIdBox.Text);
        if (!r.Ok) { ShowError(r); return; }
        var c = r.StructuredContent;
        var ok = S(c?["ok"]);
        ConfirmationsList.Items.Clear();
        ConfirmationsList.Items.Add((ok == "true" ? "[已确认 confirmed]" : "[被改 tampered / 无效]") + " verify ok=" + ok +
            " · confirmation_id=" + S(c?["confirmation_id"]) + " · digest=" + S(c?["confirmation_digest"]) +
            " · recomputed=" + S(c?["recomputed_digest"]) + " · issues=" + (c?["issues"]?.AsArray().Count ?? 0));
        foreach (var i in (c?["issues"]?.AsArray() ?? new JsonArray()))
            ConfirmationsList.Items.Add("   [ISSUE] " + S(i?["code"]) + " " + S(i?["path"]) + " " + S(i?["message"]));
        GateDecisionText.Text = ok == "true" ? "复核通过：确认记录未被改" : "复核失败：tamper fail（被改记录不会被视为有效确认）";
    }

    private void OnList(object sender, RoutedEventArgs e)
    {
        ClearErrors();
        var svc = AppServices.HumanConfirm;
        if (svc is null) { ErrorText.Text = "服务未就绪"; return; }
        var r = svc.List();
        if (!r.Ok) { ShowError(r); return; }
        var c = r.StructuredContent;
        ConfirmationsList.Items.Clear();
        ConfirmationsList.Items.Add("确认 " + S(c?["count"]) + " 条 · 批次 " + (c?["batches"]?.AsArray().Count ?? 0) +
            " · invalid " + S(c?["invalid_count"]) + " · ok=" + S(c?["ok"]) + " · list_digest=" + S(c?["list_digest"]));
        foreach (var cf in (c?["confirmations"]?.AsArray() ?? new JsonArray()))
        {
            ConfirmationsList.Items.Add("[已确认 confirmed] " + S(cf?["id"]) + " · 确认人=" + S(cf?["principal"]?["name"]) +
                " <" + S(cf?["principal"]?["id"]) + "> role=" + S(cf?["principal"]?["role"]) + " · at=" + S(cf?["at"]) +
                " · reason=" + S(cf?["reason"]) + " · method=" + S(cf?["method"]) + " · subject=" +
                S(cf?["subject"]?["kind"]) + ":" + S(cf?["subject"]?["id"]) + " digest=" + S(cf?["subject"]?["digest"]));
        }
        foreach (var b in (c?["batches"]?.AsArray() ?? new JsonArray()))
            ConfirmationsList.Items.Add("[BATCH] " + S(b?["batch_id"]) + " · 确认人=" + S(b?["principal"]?["name"]) +
                " <" + S(b?["principal"]?["id"]) + "> · items=" + (b?["subject_digests"]?.AsArray().Count ?? 0) + " · at=" + S(b?["at"]));
        foreach (var i in (c?["invalid"]?.AsArray() ?? new JsonArray()))
            ConfirmationsList.Items.Add("[被改 tampered / INVALID] " + S(i?["path"]) + " " + S(i?["code"]) + ": " + S(i?["message"]));
        if (S(c?["ok"]) != "true")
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
