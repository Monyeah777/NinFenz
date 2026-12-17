using System;
using System.Collections.Generic;
using System.IO;
using System.Text.Json.Nodes;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.CoreClient;
using Windows.System;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-39 重建验证 Studio 页（静态面）：经 RebuildService 调同一核心 op
/// rebuild-verify / rebuild-report-show / rebuild-report-verify / rebuild-report-list / rebuild-report-save。
/// entries 行 [EQUAL]/[DIFFERENT]/[MISSING]/[EXTRA] 文字标记；点选一行展开 first_diff offset/line/old/new；
/// blocked 显示 blockers 错误码 + path + fix（NF-RB-*）；报告保存仅显式勾选确认 + 非空原因（NF-RB-021/022）。
/// 键盘 AccessKey/Tab/Enter/Escape + 读屏 AutomationProperties.Name/LiveSetting
/// （本机 WinUI 构建 / UI smoke / 屏幕阅读器未跑，方案 §10 登记）。
/// </summary>
public sealed partial class RebuildPage : Page
{
    private JsonObject? _report;
    private readonly List<JsonObject> _entryRows = new();

    public RebuildPage()
    {
        InitializeComponent();
    }

    private static string S(JsonNode? n)
    {
        if (n is null) return "";
        try { return n.GetValue<string>() ?? ""; } catch { return n.ToJsonString(); }
    }

    private static string Pair(JsonNode? p)
    {
        if (p is not JsonObject o) return "∅";
        return S(o["digest"]) + " (" + S(o["bytes"]) + "B)";
    }

    private static string Err(CoreResponse r) =>
        "[" + (r.Error?.Code ?? "NF-E") + "] " + (r.Error?.Message ?? "核心调用失败") +
        " · 修复：" + (r.Error?.Fix ?? "检查输入与数据根") +
        (string.IsNullOrWhiteSpace(r.Error?.Path) ? "" : " · path=" + r.Error!.Path);

    private static void AddLines(ListView list, IEnumerable<string> lines)
    {
        list.Items.Clear();
        foreach (var line in lines) list.Items.Add(line);
    }

    private static string Tag(string state) => state switch
    {
        "equal" => "[EQUAL]",
        "different" => "[DIFFERENT]",
        "missing" => "[MISSING]",
        "extra" => "[EXTRA]",
        _ => "[" + state.ToUpperInvariant() + "]",
    };

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        base.OnNavigatedTo(e);
        RootText.Text = "数据根：" + (AppServices.Rebuild?.Root ?? "(未就绪)") +
            " · rebuild-verify 只在系统临时目录隔离重建并清理；不写原交付；只有保存报告才写 root/rebuild-reports/";
    }

    private void OnBack(object sender, RoutedEventArgs e)
    {
        if (Frame.CanGoBack) Frame.GoBack();
    }

    private void OnPageKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Escape && Frame.CanGoBack) { Frame.GoBack(); e.Handled = true; }
    }

    private void OnOrderIdKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Enter) { OnVerify(sender, e); e.Handled = true; }
    }

    private void ClearDisplay()
    {
        _report = null;
        _entryRows.Clear();
        ErrorText.Text = "";
        VerdictText.Text = "";
        DigestText.Text = "";
        DiffText.Text = "";
        BlockersText.Text = "";
        ReportVerifyText.Text = "";
        EntriesList.Items.Clear();
    }

    private void ShowReport(JsonObject o)
    {
        _report = o;
        _entryRows.Clear();
        var sm = o["summary"] as JsonObject;
        var iso = o["isolation"] as JsonObject;
        var rr = o["run_ref"] as JsonObject;
        var verdict = S(o["verdict"]);
        VerdictText.Text = "verdict=" + verdict + "（" + (verdict == "identical" ? "通过：同输入同字节，全部条目相等" : verdict == "different" ? "不同：按条目 path / first_diff 定位" : "阻断：见 blockers，错误码与 fix，不假通过") + "）" +
            " · summary: total=" + S(sm?["total"]) + " equal=" + S(sm?["equal"]) + " different=" + S(sm?["different"]) +
            " missing=" + S(sm?["missing"]) + " extra=" + S(sm?["extra"]) +
            " · by_kind: slot=" + S(sm?["by_kind"]?["slot"]) + " file=" + S(sm?["by_kind"]?["file"]) + " output=" + S(sm?["by_kind"]?["output"]);
        DigestText.Text = "报告 " + S(o["id"]) + " · report_digest=" + S(o["report_digest"]) +
            " · order=" + S(o["order_id"]) + " run=" + S(rr?["run_id"]) + "@r" + S(rr?["revision"]) + " run_dir=" + S(rr?["run_dir"]) +
            " · baseline_manifest_digest=" + S(o["baseline_manifest_digest"]) + " rebuild_manifest_digest=" + S(o["rebuild_manifest_digest"]) +
            " · isolation: temp=" + S(iso?["temp"]) + " temp_root_cleaned=" + S(iso?["temp_root_cleaned"]) + " original_unchanged=" + S(iso?["original_unchanged"]);
        var lines = new List<string>();
        if (o["entries"] is JsonArray arr)
        {
            foreach (var node in arr)
            {
                if (node is not JsonObject e) continue;
                _entryRows.Add(e);
                lines.Add(Tag(S(e["state"])) + " kind=" + S(e["kind"]) + " key=" + S(e["key"]) +
                    " slot=" + S(e["slot"]) + " path=" + S(e["path"]) +
                    " old=" + Pair(e["old"]) + " → new=" + Pair(e["new"]));
            }
        }
        AddLines(EntriesList, lines);
        if (lines.Count == 0) EntriesList.Items.Add("（无可比条目：重建前已阻断，见下方 blockers）");
        var bl = new List<string>();
        if (o["blockers"] is JsonArray ba)
        {
            foreach (var node in ba)
            {
                if (node is not JsonObject b) continue;
                bl.Add("[" + S(b["code"]) + "] path=" + S(b["path"]) + " slot=" + S(b["slot"]) +
                    " · " + S(b["message"]) + " · fix: " + S(b["fix"]));
            }
        }
        BlockersText.Text = bl.Count == 0 ? "" : string.Join("\n", bl);
    }

    private void OnVerify(object sender, RoutedEventArgs e)
    {
        if (AppServices.Rebuild is null) { ErrorText.Text = "重建验证服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        ClearDisplay();
        var oid = (OrderIdBox.Text ?? "").Trim();
        if (oid.Length == 0) { ErrorText.Text = "[NF-RB-001] 需要生产单 id（po_...）；修复：先在订单页建单并 release + run"; StatusText.Text = "未重建：缺订单 id"; return; }
        var res = AppServices.Rebuild.Verify(oid);
        if (res.Result is not JsonObject o)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = "重建验证调用失败（见错误码与修复）";
            return;
        }
        ShowReport(o);
        var verdict = S(o["verdict"]);
        StatusText.Text = verdict == "identical" ? "已重建：通过 identical（同输入同字节）" : verdict == "different" ? "已重建：不同 different（见 entries 与 first_diff）" : "已重建：阻断 blocked（见 blockers）";
    }

    private void OnEntryClick(object sender, ItemClickEventArgs e)
    {
        if (_report is null) return;
        var idx = EntriesList.Items.IndexOf(e.ClickedItem);
        if (idx < 0 || idx >= _entryRows.Count)
        {
            DiffText.Text = "（该行不是可比条目；可能为空表提示）";
            return;
        }
        var en = _entryRows[idx];
        var line = Tag(S(en["state"])) + " kind=" + S(en["kind"]) + " key=" + S(en["key"]) + " slot=" + S(en["slot"]) + " path=" + S(en["path"]) +
            " relative_path=" + S(en["relative_path"]) + "\nold=" + Pair(en["old"]) + " → new=" + Pair(en["new"]);
        if (en["first_diff"] is JsonObject fd)
        {
            line += "\nfirst_diff: offset=" + S(fd["offset"]) + " line=" + S(fd["line"]) + " encoding=" + S(fd["encoding"]) + " truncated=" + S(fd["truncated"]) +
                "\n  old: " + S(fd["old"]) + "\n  new: " + S(fd["new"]);
        }
        else if (S(en["state"]) == "equal")
        {
            line += "\n（state=equal：old/new digest+bytes 相同，无差异）";
        }
        DiffText.Text = line;
    }

    private void OnList(object sender, RoutedEventArgs e)
    {
        if (AppServices.Rebuild is null) { ErrorText.Text = "重建验证服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        ClearDisplay();
        var res = AppServices.Rebuild.List();
        if (res.Result is not JsonObject o) { ErrorText.Text = Err(res); return; }
        var lines = new List<string>();
        lines.Add("已保存重建报告 " + S(o["count"]) + " 份（root=" + S(o["root"]) + "；旧报告不覆盖）");
        if (o["reports"] is JsonArray arr)
        {
            foreach (var node in arr)
            {
                if (node is not JsonObject r) continue;
                lines.Add(S(r["id"]) + " · verdict=" + S(r["verdict"]) + " · valid=" + S(r["valid"]) + " issues=" + S(r["issues_count"]) +
                    " · order=" + S(r["order_id"]) + " run=" + S(r["run_id"]) + " · report_digest=" + S(r["report_digest"]) + " · " + S(r["path"]));
            }
        }
        if (o["invalid"] is JsonArray inv)
        {
            foreach (var node in inv)
            {
                if (node is not JsonObject r) continue;
                lines.Add("[INVALID] id=" + S(r["id"]) + " code=" + S(r["code"]) + " message=" + S(r["message"]));
            }
        }
        ReportVerifyText.Text = string.Join("\n", lines);
        StatusText.Text = "已列出已保存重建报告";
    }

    private void OnShow(object sender, RoutedEventArgs e)
    {
        if (AppServices.Rebuild is null) { ErrorText.Text = "重建验证服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        var rid = (ReportIdBox.Text ?? "").Trim();
        if (rid.Length == 0) { ErrorText.Text = "[NF-RB-001] 需要报告 id（rb_...）；修复：先重建验证并保存，或从列表选择"; return; }
        var res = AppServices.Rebuild.Show(rid);
        if (res.Result is not JsonObject o) { ErrorText.Text = Err(res); StatusText.Text = "显示失败：报告被改/不自洽/不存在"; return; }
        ClearDisplay();
        ShowReport(o);
        StatusText.Text = "已显示报告（复算摘要/自洽通过）";
    }

    private void OnVerifyReport(object sender, RoutedEventArgs e)
    {
        if (AppServices.Rebuild is null) { ErrorText.Text = "重建验证服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        var rid = (ReportIdBox.Text ?? "").Trim();
        if (rid.Length == 0) { ErrorText.Text = "[NF-RB-001] 需要报告 id（rb_...）"; return; }
        var res = AppServices.Rebuild.VerifyReport(rid);
        if (res.Result is not JsonObject v) { ErrorText.Text = Err(res); return; }
        var lines = new List<string>
        {
            "ok=" + S(v["ok"]) + " valid=" + S(v["valid"]) + " report_id=" + S(v["report_id"]) + " report_verdict=" + S(v["report_verdict"]),
            "digest_match=" + S(v["digest_match"]) + " id_match=" + S(v["id_match"]) + " schema_ok=" + S(v["schema_ok"]) +
                " summary_ok=" + S(v["summary_ok"]) + " verdict_ok=" + S(v["verdict_ok"]) + " entries_checked=" + S(v["entries_checked"]) +
                " evidence_checked=" + S(v["evidence_checked"]),
            "report_digest=" + S(v["report_digest"]) + " computed_digest=" + S(v["computed_digest"]) + " verify_digest=" + S(v["verify_digest"]),
        };
        if (v["issues"] is JsonArray arr)
        {
            foreach (var node in arr)
            {
                if (node is not JsonObject i) continue;
                lines.Add("问题 [" + S(i["code"]) + "] " + S(i["path"]) + " · " + S(i["message"]) + " · fix: " + S(i["fix"]));
            }
        }
        ReportVerifyText.Text = string.Join("\n", lines);
        if (S(v["ok"]) == "True") { ErrorText.Text = ""; StatusText.Text = "已复核：报告自洽且基线证据未变"; }
        else { ErrorText.Text = "[NF-RB-025] 报告被改/不自洽或基线证据已变（stale）；修复：重新 rebuild verify 生成新报告"; StatusText.Text = "复核失败：ok=false"; }
    }

    private void OnSave(object sender, RoutedEventArgs e)
    {
        if (AppServices.Rebuild is null) { ErrorText.Text = "重建验证服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        if (_report is null) { ErrorText.Text = "[NF-RB-001] 没有可保存的报告：先一键重建验证"; return; }
        var confirm = SaveConfirmCheck.IsChecked == true;
        var reason = (SaveReasonBox.Text ?? "").Trim();
        if (!confirm) { ErrorText.Text = "[NF-RB-021] 保存重建报告被拒绝：缺少显式确认（勾选确认框）；修复：看报告后勾选确认并填原因再保存"; StatusText.Text = "未保存：缺确认"; return; }
        if (reason.Length == 0) { ErrorText.Text = "[NF-RB-022] 保存重建报告被拒绝：原因不能为空；修复：填写非空保存原因"; StatusText.Text = "未保存：空原因"; return; }
        var res = AppServices.Rebuild.Save(_report, confirm, reason);
        if (res.Result is not JsonObject o) { ErrorText.Text = Err(res); StatusText.Text = "保存失败：旧报告不覆盖 / 报告不自洽 / 写盘失败"; return; }
        ErrorText.Text = "";
        StatusText.Text = "已保存：" + S(o["path"]) + "（already=" + S(o["already"]) + "，report_digest=" + S(o["report_digest"]) + "）";
    }
}
