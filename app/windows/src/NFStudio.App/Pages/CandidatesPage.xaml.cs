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
/// V6-46 候选区与真源隔离 Studio 页（静态面）：经 CandidatesService 调同一核心 op
/// candidate-list / show / diff / verify / submit / accept / reject / revise / discard。
/// 候选卡显示 candidate_id/batch_id/status/revision/target/baseline_digest/output_digest/applied_digest/validation/history/acceptance + origin(actor/model/provider/context_digest/input_refs)；
/// diff 显示 before/after 全文 + 行级 Myers hunks + baseline/after/current 摘要 + stale；
/// accept 需勾选确认+非空原因（NF-CAND-030/031），baseline 仍匹配（否则 NF-CAND-020 stale 零写）且输出有效才应用；无效→rejected 不改 target；
/// discard 整批丢弃 pending/needs_revision 且 accepted 保留；键盘 AccessKey/Tab/Enter/Escape + 读屏 AutomationProperties.Name/LiveSetting。
/// （本机 WinUI 构建 / UI smoke / 屏幕读屏器未跑，方案 §10 如实登记）。
/// </summary>
public sealed partial class CandidatesPage : Page
{
    public CandidatesPage()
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
        RootText.Text = "数据根：" + (AppServices.Candidates?.Root ?? "(未就绪)") +
            " · list/show/diff/verify 只读不写；submit 只写 candidates/batches（target 原字节不变）；accept 写 candidates/acceptances 并把 output.text 应用到 target；reject/revise/discard 只改候选区";
    }

    private void OnBack(object sender, RoutedEventArgs e)
    {
        if (Frame.CanGoBack) Frame.GoBack();
    }

    private void OnPageKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Escape && Frame.CanGoBack) { Frame.GoBack(); e.Handled = true; }
    }

    private void OnCandidateIdKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Enter) { OnShow(sender, e); e.Handled = true; }
    }

    private void OnReasonKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key != VirtualKey.Enter) return;
        var id = (CandidateIdBox.Text ?? "").Trim();
        if (id.StartsWith("cb_")) OnDiscard(sender, e);
        else if (ConfirmCheckBox.IsChecked == true) OnAccept(sender, e);
        else OnReject(sender, e);
        e.Handled = true;
    }

    private void ClearOutputs()
    {
        ErrorText.Text = "";
        VerdictText.Text = "";
        DigestText.Text = "";
        ListText.Text = "";
        CandidateCardText.Text = "";
        ProvenanceText.Text = "";
        DiffText.Text = "";
        HistoryText.Text = "";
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
                var rule = string.IsNullOrEmpty(S(i["rule_id"])) ? "" : " · rule=" + S(i["rule_id"]);
                IssuesList.Items.Add("[" + S(i["severity"]) + "] " + S(i["code"]) + " @ " + S(i["path"]) + rule + " — " + S(i["message"]) + " · fix: " + S(i["fix"]));
            }
        }
        if (n == 0) IssuesList.Items.Add("（无 issue）");
        return n;
    }

    private void ShowItem(JsonObject it)
    {
        var lines = new List<string>
        {
            "候选卡 " + S(it["candidate_id"]) + " · batch=" + S(it["batch_id"]) + " · label=" + S(it["label"]) + " · status=" + S(it["status"]) + " · revision=" + S(it["revision"]),
            "  target 基线=" + S(it["output_digest"]) + " · after_digest=" + S(it["after_digest"]) + " · applied_digest=" + S(it["applied_digest"]) + " · item_digest=" + S(it["item_digest"]),
            "  acceptance_id=" + S(it["acceptance_id"]) + " · acceptance_digest=" + S(it["acceptance_digest"]) + " · accepted_at=" + S(it["accepted_at"]) + " · accepted_by=" + S(it["accepted_by"]),
        };
        if (it["validation"] is JsonObject val)
        {
            lines.Add("  校验: valid=" + S(val["valid"]) + " · task_checked=" + S(val["task_checked"]) + " · task_id=" + S(val["task_id"]) + " · task_digest=" + S(val["task_digest"]) +
                      " · issues=" + (val["issues"] is JsonArray ia ? ia.Count : 0) + " · checks=" + (val["checks"] is JsonArray ca ? ca.Count : 0));
            if (val["issues"] is JsonArray vis)
                foreach (var x in vis) if (x is JsonObject xo) lines.Add("    issue " + S(xo["code"]) + " @ " + S(xo["path"]) + " — " + S(xo["message"]));
        }
        if (it["decision"] is JsonObject dec)
            lines.Add("  最近决定: " + S(dec["action"]) + " · by=" + S(dec["by"]) + " · at=" + S(dec["at"]) + " · reason=" + S(dec["reason"]));
        CandidateCardText.Text = string.Join("\n", lines);
    }

    private void ShowProvenance(JsonObject batch)
    {
        var t = batch["target"] as JsonObject;
        var o = batch["origin"] as JsonObject;
        var m = o?["model"] as JsonObject;
        var lines = new List<string>
        {
            "target=" + S(t?["path"]) + " · baseline_digest=" + S(t?["baseline_digest"]) + " · baseline_bytes=" + S(t?["baseline_bytes"]) + " · 快照候选区保存",
            "origin: actor=" + S(o?["actor"]) + " · provider=" + S(o?["provider"]) + " · model=" + (m?.ToJsonString() ?? "null") +
                " · context_digest=" + S(o?["context_digest"]) + " · session=" + S(o?["session"]) + " · input_refs=" + (o?["input_refs"]?.ToJsonString() ?? "[]"),
        };
        ProvenanceText.Text = string.Join("\n", lines);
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

    private void OnSubmit(object sender, RoutedEventArgs e)
    {
        if (AppServices.Candidates is null) { ErrorText.Text = "候选区服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        ClearOutputs();
        var res = AppServices.Candidates.Submit(TargetBox.Text, OutputsBox.Text, ActorBox.Text, ModelProviderBox.Text, ModelNameBox.Text, ContextDigestBox.Text, TaskIdBox.Text);
        if (res.Error is not null || res.Result is not JsonObject r) { ErrorText.Text = Err(res); return; }
        var items = (r["batch"] as JsonObject)?["items"] as JsonArray;
        ErrorText.Text = "";
        DigestText.Text = "submit: batch_id=" + S(r["batch_id"]) + " · batch_digest=" + S(r["batch_digest"]) + " · candidate_ids=" + (r["candidate_ids"]?.ToJsonString() ?? "[]") + " · already=" + S(r["already"]) + " · changed=" + S(r["changed"]) + " · receipt_digest=" + S(r["receipt_digest"]);
        if (r["batch"] is JsonObject batch)
        {
            ShowProvenance(batch);
            if (batch["items"] is JsonArray its)
            {
                var lines = new List<string>();
                foreach (var it in its) if (it is JsonObject io)
                {
                    lines.Add("  " + S(io["candidate_id"]) + " [" + S(io["label"]) + "] status=" + S(io["status"]) + " rev=" + S(io["revision"]) + " valid=" + S((io["validation"] as JsonObject)?["valid"]) + " output_digest=" + S(io["output_digest"]));
                    if (io["diff"] is JsonObject df) lines.Add(RenderDiff(df));
                }
                CandidateCardText.Text = string.Join("\n", lines);
            }
            if (its is not null && its.Count > 0 && its[0] is JsonObject first) { if (CandidateIdBox.Text.Trim().Length == 0) CandidateIdBox.Text = S(first["candidate_id"]); }
            VerdictText.Text = "候选已写入候选区（只写 candidates/batches/" + S(r["batch_id"]) + ".json）：target 原字节未改动；未经过接受进不了正文";
        }
        ShowIssues(null);
    }

    private void OnList(object sender, RoutedEventArgs e)
    {
        if (AppServices.Candidates is null) { ErrorText.Text = "候选区服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        ClearOutputs();
        var res = AppServices.Candidates.List();
        if (res.Result is not JsonObject r) { ErrorText.Text = Err(res); return; }
        var lines = new List<string> { "候选 " + S(r["count"]) + " 个 · list_digest=" + S(r["list_digest"]) + " · root=" + S(r["root"]) };
        if (r["candidates"] is JsonArray ca) foreach (var c in ca) if (c is JsonObject co)
            lines.Add("  " + S(co["candidate_id"]) + " [" + S(co["status"]) + "] rev=" + S(co["revision"]) + " batch=" + S(co["batch_id"]) + " target=" + S(co["target_path"]) + " model=" + S(co["provider"]) + "/" + S(co["model_name"]) + " label=" + S(co["label"]));
        if (r["invalid"] is JsonArray ia) foreach (var i in ia) if (i is JsonObject io) lines.Add("  [INVALID] " + S(io["path"]) + " " + S(io["code"]) + ": " + S(io["message"]));
        ListText.Text = string.Join("\n", lines);
        VerdictText.Text = "候选清单（只读）：坏/被改/文件名非法的批次进 INVALID，不静默跳过";
    }

    private void OnShow(object sender, RoutedEventArgs e)
    {
        if (AppServices.Candidates is null) { ErrorText.Text = "候选区服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        ClearOutputs();
        var res = AppServices.Candidates.Show(CandidateIdBox.Text);
        if (res.Result is not JsonObject r) { ErrorText.Text = Err(res); return; }
        ErrorText.Text = res.Error is null ? "" : Err(res);
        if (S(r["kind"]) == "candidate")
        {
            if (r["candidate"] is JsonObject it) ShowItem(it);
            if (r["target"] is JsonObject t) { ProvenanceText.Text = "target=" + S(t["path"]) + " · baseline_digest=" + S(t["baseline_digest"]) + " · current_target_digest=" + S(r["current_target_digest"]); }
            if (r["diff"] is JsonObject df) DiffText.Text = RenderDiff(df);
            var hl = new List<string>();
            if (r["history"] is JsonArray ha) foreach (var h in ha) if (h is JsonObject ho) hl.Add("  #" + S(ho["revision"]) + " status=" + S(ho["status"]) + " output_digest=" + S(ho["output_digest"]) + " archived_at=" + S(ho["archived_at"]) + " by=" + S(ho["archived_by"]) + " reason=" + S(ho["reason"]));
            HistoryText.Text = "历史 revision " + hl.Count + " 个（再改保留旧版本）\n" + string.Join("\n", hl);
            if (r["acceptance"] is JsonObject ac) DigestText.Text = "acceptance_id=" + S(ac["acceptance_id"]) + " · acceptance_digest=" + S(ac["acceptance_digest"]) + " · acceptance_valid=" + S(r["acceptance_valid"]) + " · applied_digest=" + S(ac["applied_digest"]);
            else DigestText.Text = "show: valid=" + S(r["valid"]) + " · batch_digest=" + S(r["batch_digest"]) + " · show_digest=" + S(r["show_digest"]) + " · 尚未接受（无接受记录）";
            VerdictText.Text = S(r["valid"]) == "true" ? "候选视图复核通过" : "候选视图复核不过：见 issues";
            ShowIssues(r["issues"]);
        }
        else
        {
            if (r["batch"] is JsonObject batch)
            {
                ShowProvenance(batch);
                var lines = new List<string> { "批次 " + S(r["batch_id"]) + " · status=" + S(batch["status"]) + " · batch_digest=" + S(batch["batch_digest"]) };
                if (batch["items"] is JsonArray its) foreach (var it in its) if (it is JsonObject io) lines.Add("  " + S(io["candidate_id"]) + " [" + S(io["status"]) + "] rev=" + S(io["revision"]) + " output_digest=" + S(io["output_digest"]));
                CandidateCardText.Text = string.Join("\n", lines);
            }
            DigestText.Text = "show: valid=" + S(r["valid"]) + " · batch_digest=" + S(r["batch_digest"]) + " · show_digest=" + S(r["show_digest"]);
            VerdictText.Text = "批次视图（只读）";
            ShowIssues(r["issues"]);
        }
    }

    private void OnDiff(object sender, RoutedEventArgs e)
    {
        if (AppServices.Candidates is null) { ErrorText.Text = "候选区服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        ClearOutputs();
        var res = AppServices.Candidates.Diff(CandidateIdBox.Text);
        if (res.Result is not JsonObject r) { ErrorText.Text = Err(res); return; }
        ErrorText.Text = "";
        var lines = new List<string>
        {
            "候选 " + S(r["candidate_id"]) + " 对目标 " + S(r["target_path"]) + " 的对照：status=" + S(r["status"]) + " · revision=" + S(r["revision"]) + " · changed=" + S(r["changed"]) + " · stale=" + S(r["stale"]),
            "  baseline_digest=" + S(r["baseline_digest"]) + " · after_digest=" + S(r["after_digest"]) + " · current_target_digest=" + S(r["current_target_digest"]),
            "  --- before（target baseline 快照）",
            S(r["before"]),
            "  --- after（候选 output.text）",
            r["after"] is null ? "(无有效 text)" : S(r["after"]),
        };
        if (r["diff"] is JsonObject df) lines.Add(RenderDiff(df));
        DiffText.Text = string.Join("\n", lines);
        DigestText.Text = "diff_digest=" + S(r["diff_digest"]);
        VerdictText.Text = S(r["stale"]) == "true" ? "候选已过期（target 已变，不再等于 baseline）：accept 会被 NF-CAND-020 拒绝；请在新 baseline 上重新提交" : "候选与当前 target 的基線一致：可对照后显式接受/拒绝/再改/整批丢弃";
    }

    private void OnVerify(object sender, RoutedEventArgs e)
    {
        if (AppServices.Candidates is null) { ErrorText.Text = "候选区服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        ClearOutputs();
        var res = AppServices.Candidates.Verify(CandidateIdBox.Text);
        if (res.Result is not JsonObject r) { ErrorText.Text = Err(res); return; }
        ErrorText.Text = res.Error is null ? "" : Err(res);
        var lines = new List<string> { "核验 ok=" + S(r["ok"]) + " · checked=" + S(r["checked"]) + " · verify_digest=" + S(r["verify_digest"]) };
        if (r["batches"] is JsonArray ba) foreach (var b in ba) if (b is JsonObject bo)
        {
            lines.Add("  batch " + S(bo["batch_id"]) + " valid=" + S(bo["valid"]) + " digest_match=" + S(bo["batch_digest_match"]) + " (" + S(bo["path"]) + ")");
            if (bo["items"] is JsonArray ia) foreach (var it in ia) if (it is JsonObject io)
                lines.Add("    " + S(io["candidate_id"]) + " [" + S(io["status"]) + "] valid=" + S(io["valid"]) + " item_digest_match=" + S(io["item_digest_match"]) + " target==baseline:" + S(io["target_matches_baseline"]) + " target==applied:" + S(io["target_matches_applied"]) + " acceptance_ok=" + S(io["acceptance_ok"]));
        }
        ListText.Text = string.Join("\n", lines);
        var n = ShowIssues(r["issues"]);
        VerdictText.Text = n == 0 ? "核验通过：批次/候选摘要、接受记录绑定、diff 重算一致" : "核验不过：" + n + " 条 issue（被改/损坏/接受记录不符 → 不可信）";
    }

    private void OnAccept(object sender, RoutedEventArgs e)
    {
        if (AppServices.Candidates is null) { ErrorText.Text = "候选区服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        ClearOutputs();
        if (ConfirmCheckBox.IsChecked != true) { ErrorText.Text = "[NF-CAND-030] 接受被拒绝：缺少显式确认（请勾选确认框）；修复：先对照 diff，再勾选确认并填非空原因；零写"; return; }
        if (string.IsNullOrWhiteSpace(ReasonBox.Text)) { ErrorText.Text = "[NF-CAND-031] 接受被拒绝：原因不能为空；修复：填写非空原因后再接受；零写"; return; }
        var res = AppServices.Candidates.Accept(CandidateIdBox.Text, true, ReasonBox.Text);
        if (res.Result is not JsonObject r) { ErrorText.Text = Err(res); return; }
        ShowIssues(r["issues"]);
        if (res.Error is null && S(r["ok"]) == "true")
        {
            ErrorText.Text = "";
            if (r["candidate"] is JsonObject it) ShowItem(it);
            DigestText.Text = "accept: acceptance_id=" + S(r["acceptance_id"]) + " · acceptance_digest=" + S(r["acceptance_digest"]) + " · acceptance_path=" + S(r["acceptance_path"]) + " · applied_digest=" + S(r["applied_digest"]) + " · already=" + S(r["already"]) + " · changed=" + S(r["changed"]) + " · receipt_digest=" + S(r["receipt_digest"]);
            if (r["diff"] is JsonObject df) DiffText.Text = RenderDiff(df);
            VerdictText.Text = "[ACCEPTED 已接受] 候选 " + S(r["candidate_id"]) + " 已写接受记录并把 output.text 应用到目标 " + S((r["target"] as JsonObject)?["path"]) + "；同候选重放幂等 already=true";
        }
        else
        {
            ErrorText.Text = Err(res);
            if (r["candidate"] is JsonObject it) ShowItem(it);
            DigestText.Text = "accept rejected: status=" + S(r["status"]) + " · applied=" + S(r["applied"]) + " · batch_digest=" + S(r["batch_digest"]) + " · receipt_digest=" + S(r["receipt_digest"]);
            VerdictText.Text = "[REJECTED 已拒绝] 候选输出校验未通过：标 rejected、不能入稿、target 未改动（零写目标）";
        }
    }

    private void OnReject(object sender, RoutedEventArgs e)
    {
        if (AppServices.Candidates is null) { ErrorText.Text = "候选区服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        ClearOutputs();
        if (string.IsNullOrWhiteSpace(ReasonBox.Text)) { ErrorText.Text = "[NF-CAND-031] 拒绝被拒绝：原因不能为空；零写"; return; }
        var res = AppServices.Candidates.Reject(CandidateIdBox.Text, ReasonBox.Text);
        if (res.Error is not null || res.Result is not JsonObject r) { ErrorText.Text = Err(res); return; }
        if (r["candidate"] is JsonObject it) ShowItem(it);
        DigestText.Text = "reject: candidate_id=" + S(r["candidate_id"]) + " · status=" + S(r["status"]) + " · already=" + S(r["already"]) + " · changed=" + S(r["changed"]) + " · receipt_digest=" + S(r["receipt_digest"]);
        VerdictText.Text = "[REJECTED 已拒绝] 候选被拒绝：不进源、不改 target；已 rejected 重放幂等 already=true";
        ShowIssues(null);
    }

    private void OnRevise(object sender, RoutedEventArgs e)
    {
        if (AppServices.Candidates is null) { ErrorText.Text = "候选区服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        ClearOutputs();
        if (string.IsNullOrWhiteSpace(ReasonBox.Text)) { ErrorText.Text = "[NF-CAND-031] 再改被拒绝：原因不能为空；零写"; return; }
        var res = AppServices.Candidates.Revise(CandidateIdBox.Text, string.IsNullOrWhiteSpace(ReviseOutputBox.Text) ? null : ReviseOutputBox.Text, ReasonBox.Text);
        if (res.Error is not null || res.Result is not JsonObject r) { ErrorText.Text = Err(res); return; }
        if (r["candidate"] is JsonObject it) ShowItem(it);
        var hist = (r["candidate"] as JsonObject)?["history"] as JsonArray;
        var hl = new List<string>();
        if (hist is not null) foreach (var h in hist) if (h is JsonObject ho) hl.Add("  #" + S(ho["revision"]) + " status=" + S(ho["status"]) + " output_digest=" + S(ho["output_digest"]));
        HistoryText.Text = "历史 revision " + (hist?.Count ?? 0) + " 个（再改保留旧版本）\n" + string.Join("\n", hl);
        if (r["diff"] is JsonObject df) DiffText.Text = RenderDiff(df);
        DigestText.Text = "revise: candidate_id=" + S(r["candidate_id"]) + " · status=" + S(r["status"]) + " · revision=" + S(r["revision"]) + " · history_count=" + S(r["history_count"]) + " · already=" + S(r["already"]) + " · changed=" + S(r["changed"]) + " · receipt_digest=" + S(r["receipt_digest"]);
        VerdictText.Text = S(r["status"]) == "needs_revision" ? "已标记 needs_revision：须再给新输出 revise 回 pending 后才能接受" : "已再改：旧版本归档 history，revision+1，status=pending（可重新对照/接受；target 仍未改动）";
        ShowIssues(null);
    }

    private void OnDiscard(object sender, RoutedEventArgs e)
    {
        if (AppServices.Candidates is null) { ErrorText.Text = "候选区服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        ClearOutputs();
        if (string.IsNullOrWhiteSpace(ReasonBox.Text)) { ErrorText.Text = "[NF-CAND-031] 整批丢弃被拒绝：原因不能为空；零写"; return; }
        var res = AppServices.Candidates.Discard(CandidateIdBox.Text, ReasonBox.Text);
        if (res.Error is not null || res.Result is not JsonObject r) { ErrorText.Text = Err(res); return; }
        DigestText.Text = "discard: batch_id=" + S(r["batch_id"]) + " · discarded=" + (r["discarded_ids"]?.ToJsonString() ?? "[]") + " · kept=" + (r["kept_ids"]?.ToJsonString() ?? "[]") + " · accepted_kept=" + (r["accepted_ids"]?.ToJsonString() ?? "[]") + " · already=" + S(r["already"]) + " · changed=" + S(r["changed"]) + " · batch_digest=" + S(r["batch_digest"]);
        VerdictText.Text = "整批丢弃完成：一次把该批所有 pending/needs_revision 置 discarded；accepted 保留；rejected 保留；target 未被改写";
        ShowIssues(null);
    }
}
