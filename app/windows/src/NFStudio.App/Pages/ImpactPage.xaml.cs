using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.Json.Nodes;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.CoreClient;
using Windows.System;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-40 输入→产物影响面 Studio 页（静态面）：经 ImpactService 调同一核心 op
/// impact-analyze / impact-report-show / impact-report-verify / impact-report-list / impact-report-save / impact-apply。
/// 先看后改：analyze 只读预演，按 form/kind 分组列 affected（[SLOT]/[SEGMENT]/[CARD]/[QA]/[PREVIEW]/[CONSISTENCY]/[OUTPUT]/[SOURCE] 文字标记）；
/// 点一行看 form/path/source/old→new digest/reason/rebuild_op，按 artifact.path 定位来源；
/// apply/save 需显式勾选确认 + 非空原因（缺一拒绝，NF-CI-015/016/019/020）；
/// 键盘 AccessKey/Tab/Enter/Escape + 读屏 AutomationProperties.Name/LiveSetting（本机 WinUI 构建 / UI smoke / 屏幕阅读器未跑，方案 §10 登记）。
/// </summary>
public sealed partial class ImpactPage : Page
{
    private JsonObject? _report;
    private JsonObject? _selected;
    private readonly List<JsonObject> _rows = new();

    public ImpactPage()
    {
        InitializeComponent();
    }

    private static string S(JsonNode? n)
    {
        if (n is null) return "";
        try { return n.GetValue<string>() ?? ""; } catch { return n.ToJsonString(); }
    }

    private static string Short(JsonNode? n)
    {
        var s = S(n);
        return s.Length > 12 ? s.Substring(0, 12) + "…" : (s.Length == 0 ? "unknown" : s);
    }

    private static string Err(CoreResponse r) =>
        "[" + (r.Error?.Code ?? "NF-E") + "] " + (r.Error?.Message ?? "核心调用失败") +
        " · 修复：" + (r.Error?.Fix ?? "检查输入与数据根") +
        (string.IsNullOrWhiteSpace(r.Error?.Path) ? "" : " · path=" + r.Error!.Path);

    private static string Tag(string kind) => kind switch
    {
        "slot" => "[SLOT]",
        "segment" => "[SEGMENT]",
        "card" => "[CARD]",
        "qa" => "[QA]",
        "preview" => "[PREVIEW]",
        "consistency" => "[CONSISTENCY]",
        "output" => "[OUTPUT]",
        "source" => "[SOURCE]",
        "point" => "[POINT]",
        "computed" => "[COMPUTED]",
        "dataset" => "[DATASET]",
        "order" => "[ORDER]",
        _ => "[" + kind.ToUpperInvariant() + "]",
    };

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        base.OnNavigatedTo(e);
        RootText.Text = "数据根：" + (AppServices.Impact?.Root ?? "(未就绪)") +
            " · impact analyze 只读扫描 input-lock/dataset/computed/point/projection graph/card deck/qa set/consistency/preview/run output 的真实引用；" +
            "apply 只执行 rebuild_plan 的 auto 项（projection-reproject→card-reproject→qa-reproject）；save 写 root/impact-reports/";
    }

    private void OnBack(object sender, RoutedEventArgs e)
    {
        if (Frame.CanGoBack) Frame.GoBack();
    }

    private void OnPageKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Escape && Frame.CanGoBack) { Frame.GoBack(); e.Handled = true; }
    }

    private void OnTargetKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Enter) { OnAnalyze(sender, e); e.Handled = true; }
    }

    private void ClearDisplay()
    {
        _report = null;
        _selected = null;
        _rows.Clear();
        AffectedList.Items.Clear();
        SummaryText.Text = "";
        DetailText.Text = "";
        PlanText.Text = "";
        WarningsText.Text = "";
        ApplyText.Text = "";
        ReportVerifyText.Text = "";
        ErrorText.Text = "";
    }

    private void Render(JsonObject o)
    {
        _report = o;
        _selected = null;
        _rows.Clear();
        AffectedList.Items.Clear();
        var sm = o["summary"] as JsonObject;
        var changes = o["changes"] as JsonArray;
        var change = o["change"] as JsonObject;
        SummaryText.Text = "影响面报告 " + S(o["id"]) + " · mode=" + S(o["mode"]) + " · report_digest=" + S(o["report_digest"]) +
            " · complete=" + S(o["complete"]) + " · affected=" + S(sm?["affected"]) + " evaluated=" + S(sm?["evaluated"]) +
            " leaf_affected=" + S(sm?["evaluated_leaf_affected"]) + " unaffected=" + S(o["unaffected"]?["count"]) +
            " · by_kind=" + (sm?["by_kind"]?.ToJsonString() ?? "{}") + " · by_form=" + (sm?["by_form"]?.ToJsonString() ?? "{}");
        var rows = new List<(string Form, string Kind, string Path, string Line, JsonObject Obj)>();
        if (o["affected"] is JsonArray arr)
        {
            foreach (var node in arr)
            {
                if (node is not JsonObject a) continue;
                var kind = S(a["kind"]);
                var form = S(a["form"]);
                if (form.Length == 0) form = "none";
                var line = Tag(kind) + " form=" + form + " kind=" + kind + " path=" + S(a["path"]) +
                    " id=" + S(a["id"]) + " source=" + S(a["source_id"]) +
                    " old=" + Short(a["old_digest"]) + " → new=" + Short(a["new_digest"]) + " (" + S(a["new_digest_state"]) + ")" +
                    " reason=" + S(a["reason"]) + " op=" + S(a["rebuild_op"]) + " artifact=" + S(a["artifact"]?["kind"]) + ":" + S(a["artifact"]?["id"]);
                rows.Add((form, kind, S(a["path"]), line, a));
            }
        }
        foreach (var r in rows.OrderBy(x => x.Form).ThenBy(x => x.Kind).ThenBy(x => x.Path))
        {
            _rows.Add(r.Obj);
            AffectedList.Items.Add("[" + r.Form + "] " + r.Line);
        }
        if (rows.Count == 0) AffectedList.Items.Add("（affected 为空：explicit none——只代表已扫描并对上的引用为空，不代表未来新增引用也安全；见 warnings）");
        var plan = new List<string>();
        if (o["rebuild_plan"] is JsonArray pa)
        {
            foreach (var node in pa)
            {
                if (node is not JsonObject p) continue;
                var art = p["artifact"] as JsonObject;
                plan.Add("#" + S(p["order"]) + " " + S(p["rebuild_op"]) + " " + S(art?["kind"]) + ":" + S(art?["id"]) +
                    " auto=" + S(p["auto"]) + " affected_ids=" + (p["affected_ids"]?.ToJsonString() ?? "[]") + " expected=" + Short(p["expected_digest"]));
            }
        }
        PlanText.Text = plan.Count == 0 ? "rebuild_plan：（空：无受影响可重建项）" : "rebuild_plan（只受影响项）：\n" + string.Join("\n", plan);
        var warn = new List<string>();
        foreach (var src in new[] { ("warnings", o["warnings"]), ("blockers", o["blockers"]) })
        {
            if (src.Item2 is JsonArray wa)
            {
                foreach (var node in wa)
                {
                    if (node is not JsonObject w) continue;
                    warn.Add("! [" + src.Item1 + "] " + S(w["code"]) + " path=" + S(w["path"]) + " · " + S(w["message"]) + " · fix: " + S(w["fix"]));
                }
            }
        }
        WarningsText.Text = string.Join("\n", warn);
        StatusText.Text = "已预演：" + rows.Count + " 条 affected（只读未写任何字节）；确认后再 apply";
    }

    private void OnAffectedClick(object sender, ItemClickEventArgs e)
    {
        if (e.ClickedItem is not string line) return;
        var idx = AffectedList.Items.IndexOf(line);
        if (idx < 0 || idx >= _rows.Count) return;
        ShowDetail(_rows[idx]);
    }

    private void ShowDetail(JsonObject a)
    {
        _selected = a;
        var art = a["artifact"] as JsonObject;
        DetailText.Text = "选中项：form=" + S(a["form"]) + " kind=" + S(a["kind"]) + " unit_id=" + S(a["unit_id"]) + " path=" + S(a["path"]) +
            " id=" + S(a["id"]) + " source_id=" + S(a["source_id"]) +
            " old_digest=" + S(a["old_digest"]) + " → new_digest=" + S(a["new_digest"]) + " (" + S(a["new_digest_state"]) + ")" +
            " reason=" + S(a["reason"]) + " rebuild_op=" + S(a["rebuild_op"]) +
            " artifact=" + S(art?["kind"]) + ":" + S(art?["id"]) + " digest=" + S(art?["digest"]) + " path=" + S(art?["path"]) +
            " locator=" + S(a["locator"]);
    }

    private void OnSourceClick(object sender, RoutedEventArgs e)
    {
        if (_selected is null) { ErrorText.Text = "[NF-CI-001] 先点击一条 affected 清单项，再查看来源位置"; StatusText.Text = "未定位来源：未选清单项"; return; }
        var art = _selected["artifact"] as JsonObject;
        var path = S(art?["path"]);
        var loc = S(_selected["locator"]);
        DetailText.Text = "来源位置（source 跳转）：" + path + (loc.Length > 0 ? " · " + loc : "") +
            " · artifact=" + S(art?["kind"]) + ":" + S(art?["id"]) + " · digest=" + S(art?["digest"]) +
            " · 对应 projection/card/qa 页面可按该 id 打开来源制品；本页只读展示真实路径，不伪造来源";
        StatusText.Text = "已定位来源：" + path + (loc.Length > 0 ? " · " + loc : "");
    }

    private void OnAnalyze(object sender, RoutedEventArgs e)
    {
        if (AppServices.Impact is null) { ErrorText.Text = "影响面服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        ClearDisplay();
        var kind = (KindBox.Text ?? "").Trim();
        var target = (TargetBox.Text ?? "").Trim();
        var oldDigest = (OldDigestBox.Text ?? "").Trim();
        var newDigest = (NewDigestBox.Text ?? "").Trim();
        if (kind.Length == 0 || target.Length == 0 || oldDigest.Length == 0 || newDigest.Length == 0)
        {
            ErrorText.Text = "[NF-CI-001] 预演需要 kind + target + old_digest + new_digest（64hex）；修复：先填齐，unknown target / 坏摘要由 core 报 NF-CI-003/005";
            StatusText.Text = "未预演：输入不完整";
            return;
        }
        var res = AppServices.Impact.Analyze(kind, target, oldDigest, newDigest);
        if (res.Result is JsonObject o && S(o["schema"]) == "nf-change-impact/1") Render(o);
        else { ErrorText.Text = Err(res); StatusText.Text = "未预演：核心返回错误"; }
    }

    private void OnApply(object sender, RoutedEventArgs e)
    {
        if (AppServices.Impact is null) { ErrorText.Text = "影响面服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        if (_report is null) { ErrorText.Text = "[NF-CI-001] 先 analyze/show 得到影响面报告，再 apply"; StatusText.Text = "未重建：缺报告"; return; }
        if (ApplyConfirmCheck.IsChecked != true) { ErrorText.Text = "[NF-CI-019] impact apply 被拒绝：缺显式确认；修复：勾选“确认只重建受影响项”并填写原因"; StatusText.Text = "未重建：未确认"; return; }
        var reason = (ApplyReasonBox.Text ?? "").Trim();
        if (reason.Length == 0) { ErrorText.Text = "[NF-CI-020] impact apply 被拒绝：原因为空；修复：填写重建原因"; StatusText.Text = "未重建：缺原因"; return; }
        ApplyText.Text = "";
        var res = AppServices.Impact.Apply(_report, true, reason);
        if (res.Result is not JsonObject r) { ErrorText.Text = Err(res); StatusText.Text = "未重建：apply 被拒（报告过期/非法/回滚信息见错误）"; return; }
        var lines = new List<string>
        {
            "apply 结果 " + S(r["id"]) + " · applied=" + S(r["applied"]) + " · report=" + S(r["report_id"]) + " · result_digest=" + S(r["result_digest"]),
            "changed_artifacts: " + (r["changed_artifacts"]?.ToJsonString() ?? "[]") + " · untouched_count=" + S(r["untouched_count"]),
        };
        if (r["ops"] is JsonArray ops)
        {
            foreach (var node in ops)
            {
                if (node is not JsonObject op) continue;
                var art = op["artifact"] as JsonObject;
                lines.Add("op " + S(op["rebuild_op"]) + " " + S(art?["kind"]) + ":" + S(art?["id"]) + " already=" + S(op["already"]) +
                    " changed=" + S(op["changed_count"]) + " ids=" + (op["changed_ids"]?.ToJsonString() ?? "[]") + " untouched=" + S(op["untouched"]) +
                    " before=" + Short(art?["digest_before"]) + " after=" + Short(art?["digest_after"]));
            }
        }
        if (r["not_executed"] is JsonArray nj) lines.Add("not_executed（手工/不落盘项，apply 不自动执行）：" + nj.ToJsonString());
        var ra = r["reanalysis"] as JsonObject;
        lines.Add("reanalysis（同 changes 重析）：affected=" + S(ra?["affected"]) + " complete=" + S(ra?["complete"]) + " by_kind=" + (ra?["by_kind"]?.ToJsonString() ?? "{}") + " report_digest=" + S(ra?["report_digest"]));
        ApplyText.Text = string.Join("\n", lines);
        StatusText.Text = "已重建：applied=" + S(r["applied"]) + " · 重析 affected=" + S(ra?["affected"]) + "（手工项未自动执行，见 not_executed）";
    }

    private void OnShow(object sender, RoutedEventArgs e)
    {
        if (AppServices.Impact is null) { ErrorText.Text = "影响面服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        ClearDisplay();
        var id = (ReportIdBox.Text ?? "").Trim();
        if (id.Length == 0) { ErrorText.Text = "[NF-CI-001] 报告 id 为空；修复：先 analyze 得到 imp_... 并 save，或从 list 取 id"; StatusText.Text = "未显示：缺报告 id"; return; }
        var res = AppServices.Impact.Show(id);
        if (res.Result is JsonObject o && S(o["schema"]) == "nf-change-impact/1") { Render(o); StatusText.Text = "已显示报告 " + S(o["id"]) + "（只读）"; }
        else { ErrorText.Text = Err(res); StatusText.Text = "未显示：报告缺失/被改/不自洽"; }
    }

    private void OnVerify(object sender, RoutedEventArgs e)
    {
        if (AppServices.Impact is null) { ErrorText.Text = "影响面服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        ReportVerifyText.Text = "";
        var id = (ReportIdBox.Text ?? "").Trim();
        if (id.Length == 0) { ErrorText.Text = "[NF-CI-001] 报告 id 为空；修复：从 list 取 imp_... 再 verify"; StatusText.Text = "未复核：缺报告 id"; return; }
        var res = AppServices.Impact.Verify(id);
        if (res.Result is not JsonObject v) { ErrorText.Text = Err(res); StatusText.Text = "未复核：核心返回错误"; return; }
        ReportVerifyText.Text = "报告复核 " + S(v["report_id"]) + " · ok=" + S(v["ok"]) + " valid=" + S(v["valid"]) + " stale=" + S(v["stale"]) +
            " · digest_match=" + S(v["digest_match"]) + " id_match=" + S(v["id_match"]) + " schema_ok=" + S(v["schema_ok"]) +
            " · snapshot_checked=" + S(v["snapshot_checked"]) + " snapshot_matches=" + S(v["snapshot_matches"]) +
            " · current_snapshot_digest=" + S(v["current_snapshot_digest"]) + " · verify_digest=" + S(v["verify_digest"]) +
            " · issues=" + (v["issues"]?.ToJsonString() ?? "[]") + (S(v["stale"]) == "True" || S(v["stale"]) == "true" ? " · 证据快照已变 stale：报告是当时证据，不是当前状态 → 重新 analyze" : "");
        StatusText.Text = "已复核：valid=" + S(v["valid"]) + " stale=" + S(v["stale"]);
    }

    private void OnList(object sender, RoutedEventArgs e)
    {
        if (AppServices.Impact is null) { ErrorText.Text = "影响面服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        ReportVerifyText.Text = "";
        var res = AppServices.Impact.List();
        if (res.Result is not JsonObject l) { ErrorText.Text = Err(res); StatusText.Text = "未列出：核心返回错误"; return; }
        var lines = new List<string> { "影响报告列表 count=" + S(l["count"]) + " invalid=" + (l["invalid"]?.ToJsonString() ?? "[]") };
        if (l["reports"] is JsonArray arr)
        {
            foreach (var node in arr)
            {
                if (node is not JsonObject r) continue;
                lines.Add(S(r["id"]) + " mode=" + S(r["mode"]) + " valid=" + S(r["valid"]) + " affected=" + S(r["affected"]) + " complete=" + S(r["complete"]) + " digest=" + Short(r["report_digest"]) + " path=" + S(r["path"]));
            }
        }
        ReportVerifyText.Text = string.Join("\n", lines);
        StatusText.Text = "已列出：" + S(l["count"]) + " 份已保存报告（invalid=" + (l["invalid"] is JsonArray ia ? ia.Count.ToString() : "0") + "）";
    }

    private void OnSave(object sender, RoutedEventArgs e)
    {
        if (AppServices.Impact is null) { ErrorText.Text = "影响面服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        if (_report is null) { ErrorText.Text = "[NF-CI-001] 先 analyze/show 得到报告，再保存"; StatusText.Text = "未保存：缺报告"; return; }
        if (SaveConfirmCheck.IsChecked != true) { ErrorText.Text = "[NF-CI-015] 保存影响报告被拒绝：缺显式确认；修复：勾选确认并填写原因"; StatusText.Text = "未保存：未确认"; return; }
        var reason = (SaveReasonBox.Text ?? "").Trim();
        if (reason.Length == 0) { ErrorText.Text = "[NF-CI-016] 保存影响报告被拒绝：原因为空；修复：填写保存原因"; StatusText.Text = "未保存：缺原因"; return; }
        var res = AppServices.Impact.Save(_report, true, reason);
        if (res.Result is not JsonObject s) { ErrorText.Text = Err(res); StatusText.Text = "未保存：核心拒绝（报告被改/同 id 异内容等，旧报告不覆盖）"; return; }
        ReportVerifyText.Text = "保存回执 " + S(s["report_id"]) + " · saved=" + S(s["saved"]) + " already=" + S(s["already"]) + " path=" + S(s["path"]) + " · report_digest=" + S(s["report_digest"]);
        StatusText.Text = "已保存：" + S(s["path"]) + " already=" + S(s["already"]);
    }
}
