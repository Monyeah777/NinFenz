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
/// V6-45 槽位任务合同 Studio 页（静态面）：经 SlotTasksService 调同一核心 op
/// slot-task-slots / validate / create / show / list / submit / accept / verify / chain。
/// 任务卡显示 task_id/task_digest/slot(form/unit/path/template)/解析 mode+slot_digest/input/context refs/output_schema/constraints/acceptance；
/// 候选输出 submit 只读判定 [ACCEPTED]/[REJECTED]+checks；accept 写门只有全过才入稿，拒绝给 issues code/path/fix；
/// create/accept 需勾选确认 + 非空原因（NF-STASK-030/031/032/033，零写）；键盘 AccessKey/Tab/Enter/Escape + AccessKey + 读屏 AutomationProperties.Name/LiveSetting。
/// （本机 WinUI 构建 / UI smoke / 屏幕读屏器未跑，方案 §10 如实登记）。
/// </summary>
public sealed partial class SlotTasksPage : Page
{
    public SlotTasksPage()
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
        RootText.Text = "数据根：" + (AppServices.SlotTasks?.Root ?? "(未就绪)") +
            " · slots/validate/show/list/submit/verify/chain 只读不写数据根；只有 create 写 slot-tasks/<id>.json，accept 写 slot-task-submissions/ + slot-task-acceptances/（无效零写）";
    }

    private void OnBack(object sender, RoutedEventArgs e)
    {
        if (Frame.CanGoBack) Frame.GoBack();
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

    private void ShowTask(JsonObject task, JsonObject? slot)
    {
        var lines = new List<string>
        {
            "任务卡 " + S(task["id"]) + " · task_digest=" + S(task["task_digest"]) + " · title=" + S(task["title"]),
        };
        if (task["slot"] is JsonObject sl)
            lines.Add("  slot: form=" + S(sl["form_id"]) + " · unit=" + S(sl["unit_id"]) + " · path=" + S(sl["path"]) + " · template=" + S(sl["template_id"]));
        if (slot is not null)
            lines.Add("  解析: mode=" + S(slot["mode"]) + " · graph=" + S(slot["graph_id"]) + " · placement=" + S(slot["placement_id"]) +
                      " · template_digest=" + S(slot["template_digest"]) + " · form_digest=" + S(slot["form_digest"]) +
                      " · slot_digest=" + S(slot["slot_digest"]) + " · prompt=" + S(slot["unit_prompt"]));
        var ins = task["input_refs"] as JsonArray;
        var ctx = task["context_refs"] as JsonArray;
        lines.Add("  input_refs=" + (ins?.Count ?? 0) + " · context_refs=" + (ctx?.Count ?? 0));
        if (ins is not null) foreach (var r in ins) if (r is JsonObject ro) lines.Add("    in:  " + S(ro["kind"]) + ":" + S(ro["id"]) + " digest=" + S(ro["digest"]));
        if (ctx is not null) foreach (var r in ctx) if (r is JsonObject ro) lines.Add("    ctx: " + S(ro["kind"]) + ":" + S(ro["id"]) + " digest=" + S(ro["digest"]));
        if (task["output_schema"] is JsonObject os)
        {
            lines.Add("  output_schema（closed 子集）: type=" + S(os["type"]) + " · additionalProperties=" + S(os["additionalProperties"]) +
                      " · required=" + (os["required"]?.ToJsonString() ?? "[]"));
            if (os["properties"] is JsonObject po)
                foreach (var kv in po) lines.Add("    prop " + kv.Key + ": " + (kv.Value?.ToJsonString() ?? ""));
        }
        if (task["constraints"] is JsonArray cons)
            foreach (var c in cons) if (c is JsonObject co)
                lines.Add("  constraint " + S(co["kind"]) + " path=" + S(co["path"]) + " value=" + S(co["value"]) + " terms=" + (co["terms"]?.ToJsonString() ?? "") + " refs=" + (co["refs"]?.ToJsonString() ?? ""));
        if (task["acceptance"] is JsonArray acc)
            foreach (var a in acc) if (a is JsonObject ao)
                lines.Add("  acceptance " + S(ao["id"]) + " · kind=" + S(ao["kind"]) + " · path=" + S(ao["path"]) + " fields=" + (ao["fields"]?.ToJsonString() ?? "") + " text=" + S(ao["text"]));
        TaskCardText.Text = string.Join("\n", lines);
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
                var rule = string.IsNullOrEmpty(S(i["rule_id"])) ? "" : " · rule=" + S(i["rule_id"]);
                IssuesList.Items.Add("[" + S(i["severity"]) + "] " + S(i["code"]) + " @ " + S(i["path"]) + rule + " — " + S(i["message"]) + " · fix: " + S(i["fix"]));
            }
        }
        if (n == 0) IssuesList.Items.Add("（无 issue）");
        return n;
    }

    private void ShowSubmission(JsonObject r)
    {
        var isAcc = S(r["status"]) == "accepted";
        var detail = new List<string>
        {
            (isAcc ? "[ACCEPTED 已接受]" : "[REJECTED 已拒绝]") + " submission " + S(r["id"]) + " · submission_digest=" + S(r["submission_digest"]) +
                " · output_digest=" + S(r["output_digest"]) + " · task_id=" + S(r["task_id"]) + " · task_digest=" + S(r["task_digest"]) +
                " · model=" + (r["model"]?.ToJsonString() ?? "null"),
            isAcc ? "全部 schema+constraints+acceptance 检查通过；只有 slot-task accept 写门（确认+原因）才能入稿" : "不合 schema/constraints/acceptance：不能 accepted、不能入稿（按 issues 的 path/fix 修输出）",
        };
        if (r["checks"] is JsonArray ca)
            foreach (var c in ca) if (c is JsonObject co)
                detail.Add("  check " + S(co["id"]) + " [" + S(co["kind"]) + "] " + S(co["verdict"]) + " @ " + S(co["path"]) + " — " + S(co["message"]));
        var n = ShowIssues(r["issues"]);
        VerdictText.Text = string.Join("\n", detail) + " · issues=" + n;
    }

    private void ClearOutputs()
    {
        ErrorText.Text = "";
        VerdictText.Text = "";
        DigestText.Text = "";
        ListText.Text = "";
        IssuesList.Items.Clear();
    }

    private void OnSlots(object sender, RoutedEventArgs e)
    {
        if (AppServices.SlotTasks is null) { ErrorText.Text = "槽位任务服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        var res = AppServices.SlotTasks.Slots();
        if (res.Result is not JsonObject r) { ErrorText.Text = Err(res); return; }
        ErrorText.Text = "";
        var lines = new List<string>
        {
            "可声明槽位 " + S(r["count"]) + " 个 · slots_digest=" + S(r["slots_digest"]) + " · root=" + S(r["root"]),
        };
        if (r["slots"] is JsonArray sa)
            foreach (var s in sa) if (s is JsonObject so)
                lines.Add("  [" + S(so["mode"]) + "] " + S(so["form_id"]) + "/" + S(so["unit_id"]) + " path=" + S(so["path"]) +
                          " template=" + S(so["template_id"]) + " slot_digest=" + S(so["slot_digest"]));
        if (r["graphs"] is JsonArray ga)
            foreach (var g in ga) if (g is JsonObject go)
                lines.Add("  projection graph " + S(go["id"]) + " valid=" + S(go["valid"]) + " placements=" + S(go["placements"]) +
                          (string.IsNullOrEmpty(S(go["error"])) ? "" : " · " + S(go["error"])));
        ListText.Text = string.Join("\n", lines);
        VerdictText.Text = "槽位清单（只读）：模板单元槽 path=units.<unit_id>；placement 槽必须逐字匹配真实 projection graph 的 (form, unit_id, path)";
        ShowIssues(null);
    }

    private void OnValidate(object sender, RoutedEventArgs e)
    {
        if (AppServices.SlotTasks is null) { ErrorText.Text = "槽位任务服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        ClearOutputs();
        var res = AppServices.SlotTasks.Validate(TaskBox.Text);
        if (res.Result is not JsonObject r) { ErrorText.Text = Err(res); return; }
        if (r["task"] is JsonObject task) ShowTask(task, r["slot"] as JsonObject);
        else if (TaskBox.Text.Trim().Length > 0) TaskCardText.Text = "任务卡：未生成（草稿校验不过：无槽位 / 字段非法 / output_schema 非封闭子集等）";
        DigestText.Text = "validate: valid=" + S(r["valid"]) + " · task_id=" + S(r["task_id"]) + " · task_digest=" + S(r["task_digest"]) +
                          " · validate_digest=" + S(r["validate_digest"]);
        var n = ShowIssues(r["issues"]);
        ErrorText.Text = n == 0 ? "" : Err(res);
        VerdictText.Text = n == 0
            ? "任务合同有效：槽位真实可解析、refs digest 相符、output_schema 在封闭子集内、constraints/acceptance 定义合法、task_digest 可复算"
            : "任务合同无效：共 " + n + " 条 issue（见清单；修好后再校验/保存）";
    }

    private void OnCreate(object sender, RoutedEventArgs e)
    {
        if (AppServices.SlotTasks is null) { ErrorText.Text = "槽位任务服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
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
        var res = AppServices.SlotTasks.Create(TaskBox.Text, true, ReasonBox.Text);
        if (res.Result is JsonObject r && S(r["action"]) == "create" && S(r["ok"]) == "true")
        {
            ErrorText.Text = "";
            var task = r["task"] as JsonObject ?? new JsonObject();
            ShowTask(task, r["slot"] as JsonObject);
            DigestText.Text = "已保存任务：task_id=" + S(r["task_id"]) + " · task_digest=" + S(r["task_digest"]) + " · path=" + S(r["task_path"]) +
                              " · already=" + S(r["already"]) + " · changed=" + S(r["changed"]);
            if (string.IsNullOrWhiteSpace(TaskIdBox.Text)) TaskIdBox.Text = S(r["task_id"]);
            VerdictText.Text = "任务已保存（同合同重复保存幂等 already=true；任务不可变：任何合同内容改动都是新摘要新任务）";
            ShowIssues(null);
            return;
        }
        ErrorText.Text = Err(res);
        if (res.Result is JsonObject vr)
        {
            if (vr["task"] is JsonObject task) ShowTask(task, vr["slot"] as JsonObject);
            var n = ShowIssues(vr["issues"]);
            DigestText.Text = "validate: valid=" + S(vr["valid"]) + " · task_id=" + S(vr["task_id"]) + " · task_digest=" + S(vr["task_digest"]);
            VerdictText.Text = "任务保存被拒绝（零写）：任务合同不合法，共 " + n + " 条 issue";
        }
    }

    private void OnShow(object sender, RoutedEventArgs e)
    {
        if (AppServices.SlotTasks is null) { ErrorText.Text = "槽位任务服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        ClearOutputs();
        var res = AppServices.SlotTasks.Show(TaskIdBox.Text);
        if (res.Result is not JsonObject r) { ErrorText.Text = Err(res); return; }
        if (r["task"] is JsonObject task) ShowTask(task, r["slot"] as JsonObject);
        var n = ShowIssues(r["issues"]);
        DigestText.Text = "stored: valid=" + S(r["valid"]) + " · task_id=" + S(r["task_id"]) + " · task_digest=" + S(r["task_digest"]) +
                          " · path=" + S(r["path"]) + " · validate_digest=" + S(r["validate_digest"]);
        VerdictText.Text = n == 0 ? "已存任务复核通过（source=stored）：id/task_digest 可复算、槽位仍可解析、refs 未陈旧" : "已存任务复核不过：" + n + " 条 issue";
    }

    private void OnList(object sender, RoutedEventArgs e)
    {
        if (AppServices.SlotTasks is null) { ErrorText.Text = "槽位任务服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        ClearOutputs();
        var res = AppServices.SlotTasks.List();
        if (res.Result is not JsonObject r) { ErrorText.Text = Err(res); return; }
        var lines = new List<string> { "槽位任务清单 " + S(r["count"]) + " 个 · list_digest=" + S(r["list_digest"]) + " · root=" + S(r["root"]) };
        if (r["tasks"] is JsonArray ta)
            foreach (var t in ta) if (t is JsonObject to)
                lines.Add("  " + S(to["id"]) + " [" + (S(to["accepted"]) == "true" ? "ACCEPTED 已入稿" : "NOT ACCEPTED 未入稿") + "] path=" + S(to["path"]) +
                          " submissions=" + S(to["submissions_count"]) + " acceptance=" + S(to["acceptance_id"]) + " title=" + S(to["title"]));
        if (r["invalid"] is JsonArray ia)
            foreach (var i in ia) if (i is JsonObject io)
                lines.Add("  [INVALID] " + S(io["path"]) + " " + S(io["code"]) + ": " + S(io["message"]));
        ListText.Text = string.Join("\n", lines);
    }

    private void OnSubmit(object sender, RoutedEventArgs e)
    {
        if (AppServices.SlotTasks is null) { ErrorText.Text = "槽位任务服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        ClearOutputs();
        var res = AppServices.SlotTasks.Submit(TaskIdBox.Text, OutputBox.Text, ModelProviderBox.Text, ModelNameBox.Text, ModelIdBox.Text);
        if (res.Result is JsonObject r && r["status"] is not null)
        {
            ShowSubmission(r);
            ErrorText.Text = res.Error is null ? "" : Err(res);
            if (res.Error is null) { ShowIssues(r["issues"]); VerdictText.Text += " · 只读，不写 root"; }
        }
        else
        {
            ErrorText.Text = Err(res);
        }
    }

    private void OnAccept(object sender, RoutedEventArgs e)
    {
        if (AppServices.SlotTasks is null) { ErrorText.Text = "槽位任务服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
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
        var res = AppServices.SlotTasks.Accept(TaskIdBox.Text, OutputBox.Text, true, ReasonBox.Text, ModelProviderBox.Text, ModelNameBox.Text, ModelIdBox.Text);
        if (res.Error is null && res.Result is JsonObject r && S(r["action"]) == "accept")
        {
            ErrorText.Text = "";
            if (r["task"] is JsonObject task) ShowTask(task, r["slot"] as JsonObject);
            DigestText.Text = "入稿成功：acceptance_id=" + S(r["acceptance_id"]) + " · acceptance_digest=" + S(r["acceptance_digest"]) +
                              " · submission_id=" + S(r["submission_id"]) + " · submission_digest=" + S(r["submission_digest"]) +
                              " · task_id=" + S(r["task_id"]) + " · task_digest=" + S(r["task_digest"]) +
                              " · already=" + S(r["already"]) + " · changed=" + S(r["changed"]);
            VerdictText.Text = "[ACCEPTED 已入稿] 任务 → 槽位 → 提交 → 入稿记录 可追；submission_path=" + S(r["submission_path"]) +
                               " · acceptance_path=" + S(r["acceptance_path"]) + " · slot_digest=" + S((r["slot"] as JsonObject)?["slot_digest"]) +
                               " · 同 task+output+model 重放幂等 already=true";
            ShowIssues(null);
            return;
        }
        ErrorText.Text = Err(res);
        if (res.Result is JsonObject sub && sub["status"] is not null)
        {
            ShowSubmission(sub);
            VerdictText.Text = "入稿被拒绝（零写，不能入稿）：
" + VerdictText.Text;
        }
    }

    private void OnVerify(object sender, RoutedEventArgs e)
    {
        if (AppServices.SlotTasks is null) { ErrorText.Text = "槽位任务服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        ClearOutputs();
        var res = AppServices.SlotTasks.Verify(TaskIdBox.Text);
        if (res.Result is not JsonObject r) { ErrorText.Text = Err(res); return; }
        var n = ShowIssues(r["issues"]);
        DigestText.Text = "verify: kind=" + S(r["kind"]) + " · ok=" + S(r["ok"]) + " · verdict=" + S(r["verdict"]) + " · digest=" + S(r["digest"]) +
                          " · declared=" + S(r["declared_digest"]) + " · digest_match=" + S(r["digest_match"]) + " · schema_ok=" + S(r["schema_ok"]) +
                          " · slot_resolves=" + S(r["slot_resolves"]) + " · stale=" + S(r["stale"]) + " · checked=" + S(r["checked"]) + " · verify_digest=" + S(r["verify_digest"]);
        VerdictText.Text = n == 0 ? "复核通过：task/submission/acceptance schema 与 id/digest 复算一致、重算 status 一致、入稿链有效"
                                  : "复核不过：" + n + " 条 issue（被改/伪造摘要/链断/槽位失效/refs 陈旧 → 不能信任）";
        ErrorText.Text = res.Error is null ? "" : Err(res);
    }

    private void OnChain(object sender, RoutedEventArgs e)
    {
        if (AppServices.SlotTasks is null) { ErrorText.Text = "槽位任务服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        ClearOutputs();
        var res = AppServices.SlotTasks.Chain(TaskIdBox.Text);
        if (res.Result is not JsonObject r) { ErrorText.Text = Err(res); return; }
        var lines = new List<string>
        {
            "追溯链 task→slot→submission→acceptance: accepted=" + S(r["accepted"]) + " · task_id=" + S(r["task_id"]) + " · task_digest=" + S(r["task_digest"]) + " · chain_digest=" + S(r["chain_digest"]),
        };
        if (r["slot"] is JsonObject sl)
            lines.Add("  slot: mode=" + S(sl["mode"]) + " · " + S(sl["form_id"]) + "/" + S(sl["unit_id"]) + " path=" + S(sl["path"]) +
                      " template=" + S(sl["template_id"]) + " · slot_digest=" + S(sl["slot_digest"]));
        if (r["submissions"] is JsonArray sa)
            foreach (var s in sa) if (s is JsonObject so)
                lines.Add("  submission " + S(so["id"]) + " status=" + S(so["status"]) + " valid=" + S(so["valid"]) + " output_digest=" + S(so["output_digest"]) +
                          " model=" + (so["model"]?.ToJsonString() ?? "null") + " submitted_at=" + S(so["submitted_at"]) + " (" + S(so["path"]) + ")");
        if (r["acceptance"] is JsonObject ao)
            lines.Add("  acceptance " + S(ao["id"]) + " · acceptance_digest=" + S(ao["acceptance_digest"]) + " · submission=" + S(ao["submission_id"]) +
                      " · by=" + S(ao["by"]) + " · accepted_at=" + S(ao["accepted_at"]));
        else
            lines.Add("  acceptance: (无 —— 尚未 accepted/入稿)");
        var n = ShowIssues(r["issues"]);
        ListText.Text = string.Join("\n", lines);
        VerdictText.Text = n == 0 ? (S(r["accepted"]) == "true" ? "链完整：已被接受并入稿（重算 digest/status/验收通过）" : "链完整：尚无有效入稿记录（未 accepted）")
                                  : "链有问题：" + n + " 条 issue（坏/被改/链断记录不静默跳过）";
        ErrorText.Text = res.Error is null ? "" : Err(res);
    }
}
