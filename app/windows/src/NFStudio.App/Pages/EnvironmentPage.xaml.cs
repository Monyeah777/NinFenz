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
/// V6-41 环境指纹 Studio 页（静态面）：经 EnvironmentService 调同一核心 op
/// environment-capture / environment-diff / environment-show / environment-list / environment-save / environment-rebuild。
/// 显示 OS/arch/core/locale/timezone/fonts[] 清单与 environment_digest；[DIFF]/[EQUAL] 字段级差异文字标记；
/// 显式覆盖 locale/timezone（或对齐基线）重跑并显示 classification（environment_difference vs content_difference）与原因；
/// 保存快照仅显式勾选确认 + 非空原因（NF-ENV-005/006）。键盘 AccessKey/Tab/Enter/Escape + 读屏 AutomationProperties.Name/LiveSetting。
/// （本机 WinUI 构建 / UI smoke / 屏幕阅读器未跑，方案 §10 登记）。
/// </summary>
public sealed partial class EnvironmentPage : Page
{
    private JsonObject? _current;   // 最近一次完整指纹（capture/show 产出，可保存）
    private JsonObject? _previous;  // 上一次采集（用于 diff）

    public EnvironmentPage()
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

    private static string TagDiff(string state) => state == "diff" ? "[DIFF]" : "[EQUAL]";

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        base.OnNavigatedTo(e);
        RootText.Text = "数据根：" + (AppServices.Environment?.Root ?? "(未就绪)") +
            " · capture/diff/show/list/rebuild 只读不写数据根（rebuild 只在系统临时目录隔离重建并清理）；只有保存快照才写 root/environment-snapshots/";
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
        if (e.Key == VirtualKey.Enter) { OnRebuild(sender, e); e.Handled = true; }
    }

    private void ClearDisplay()
    {
        _current = null;
        ErrorText.Text = "";
        EnvironmentText.Text = "";
        DigestText.Text = "";
        DiffText.Text = "";
        ClassificationText.Text = "";
        BaselineText.Text = "";
        FontsList.Items.Clear();
    }

    private void ShowFingerprint(JsonObject o)
    {
        _current = o;
        var osd = o["os"] as JsonObject;
        var rt = o["runtime"] as JsonObject;
        var fi = o["fonts_info"] as JsonObject;
        var ov = o["overrides"] as JsonObject;
        EnvironmentText.Text = "os=" + S(osd?["family"]) + " " + S(osd?["version"]) +
            " · arch=" + S(o["arch"]) + " · core=" + S(rt?["core"]) +
            " · locale=" + S(o["locale"]) + "（source=" + S(o["locale_source"]) + "）" +
            " · timezone=" + S(o["timezone"]) + "（source=" + S(o["timezone_source"]) + "）" +
            " · overrides: locale=" + S(ov?["locale"]) + " timezone=" + S(ov?["timezone"]) + " source=" + S(ov?["source"]) +
            " · fonts: available=" + S(fi?["available"]) + " returned=" + S(fi?["returned"]) + "/" + S(fi?["total"]) +
            " limit=" + S(fi?["limit"]) + " truncated=" + S(fi?["truncated"]) + " source=" + S(fi?["source"]) +
            (string.IsNullOrWhiteSpace(S(fi?["reason"])) ? "" : " · reason=" + S(fi?["reason"]));
        DigestText.Text = "环境指纹 " + S(o["id"]) + " · environment_digest=" + S(o["environment_digest"]) +
            " · captured_at=" + S(o["captured_at"]) + " · schema=" + S(o["schema"]);
        FontsList.Items.Clear();
        if (o["fonts"] is JsonArray fonts)
        {
            var i = 0;
            foreach (var node in fonts)
            {
                if (node is not JsonObject f) continue;
                if (i < 60) FontsList.Items.Add(S(f["name"]) + " · source=" + S(f["source"]));
                i++;
            }
            if (i > 60) FontsList.Items.Add("…（仅显示前 60 / 共 " + i + " 项；完整清单见 JSON）");
        }
        if (FontsList.Items.Count == 0) FontsList.Items.Add("（空：字体目录不可读或未发现字体；见 fonts_info.available/reason）");
    }

    private void OnCapture(object sender, RoutedEventArgs e)
    {
        if (AppServices.Environment is null) { ErrorText.Text = "环境指纹服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        var res = AppServices.Environment.Capture((LocaleBox.Text ?? "").Trim(), (TimezoneBox.Text ?? "").Trim());
        if (res.Result is not JsonObject o) { ErrorText.Text = Err(res); StatusText.Text = "采集失败（见错误码与修复）"; return; }
        if (_current is not null) _previous = _current;
        ErrorText.Text = "";
        ShowFingerprint(o);
        StatusText.Text = "已采集环境指纹：" + S(o["id"]) + "（若填了覆盖，已记入 overrides 并进 digest）";
    }

    private void OnDiff(object sender, RoutedEventArgs e)
    {
        if (AppServices.Environment is null || _current is null || _previous is null)
        { ErrorText.Text = "[NF-ENV-001] 需要先采集两次（可用不同 locale/timezone 覆盖）再对比"; StatusText.Text = "未对比：缺两次采集"; return; }
        var res = AppServices.Environment.Diff(_previous, _current);
        if (res.Result is not JsonObject d) { ErrorText.Text = Err(res); return; }
        var lines = new List<string>
        {
            "环境差异 " + S(d["id"]) + " · equal=" + S(d["equal"]) + " · diff_digest=" + S(d["diff_digest"]) +
                " · old=" + S(d["old_id"]) + " → new=" + S(d["new_id"]),
        };
        if (d["fields"] is JsonArray fields)
        {
            foreach (var node in fields)
            {
                if (node is not JsonObject f) continue;
                lines.Add(TagDiff(S(f["state"])) + " " + S(f["field"]) + ": " + S(f["old"]) + " → " + S(f["new"]));
            }
        }
        if (d["fonts"] is JsonObject fonts)
        {
            foreach (var pair in new[] { ("added", "[ADDED]"), ("removed", "[REMOVED]"), ("changed", "[CHANGED]") })
            {
                if (fonts[pair.Item1] is JsonArray arr && arr.Count > 0)
                {
                    var names = new List<string>();
                    foreach (var n in arr) names.Add(S(n));
                    lines.Add(pair.Item2 + " 字体（" + arr.Count + "）：" + string.Join(", ", names));
                }
            }
        }
        if (d["summary"] is JsonObject sm)
        {
            lines.Add("summary: total=" + S(sm["total"]) + " equal=" + S(sm["equal"]) + " diff=" + S(sm["diff"]) +
                " state=" + S(sm["state"]) + " changed_fields=" + S(sm["changed_fields"]) + " effective_changed_fields=" + S(sm["effective_changed_fields"]));
        }
        DiffText.Text = string.Join("\n", lines);
        ErrorText.Text = "";
        StatusText.Text = (S(d["equal"]) == "True" || S(d["equal"]) == "true") ? "已对比：环境相同（equal=true）" : "已对比：环境有差异（见 [DIFF] 与字体变更）";
    }

    private void OnList(object sender, RoutedEventArgs e)
    {
        if (AppServices.Environment is null) { ErrorText.Text = "环境指纹服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        var res = AppServices.Environment.List();
        if (res.Result is not JsonObject o) { ErrorText.Text = Err(res); return; }
        var lines = new List<string>
        {
            "环境指纹清单（root=" + S(o["root"]) + "）：快照 " + S(o["count"]) + " 份 · runs " + S(o["runs_count"]) + " 个",
        };
        if (o["snapshots"] is JsonArray snaps)
        {
            foreach (var node in snaps)
            {
                if (node is not JsonObject s) continue;
                lines.Add("[SNAPSHOT] " + S(s["id"]) + " · valid=" + S(s["valid"]) + " issues=" + S(s["issues_count"]) +
                    " · os=" + S(s["os"]) + " arch=" + S(s["arch"]) + " core=" + S(s["core"]) +
                    " · locale=" + S(s["locale"]) + " timezone=" + S(s["timezone"]) +
                    " · fonts=" + S(s["fonts_count"]) + " · digest=" + S(s["environment_digest"]) + " · " + S(s["path"]));
            }
        }
        if (o["runs"] is JsonArray runs)
        {
            foreach (var node in runs)
            {
                if (node is not JsonObject r) continue;
                lines.Add("[RUN] " + S(r["run_id"]) + " · " + S(r["run_dir"]) + " · has_environment=" + S(r["has_environment"]) +
                    " · valid=" + S(r["valid"]) + " · env=" + S(r["environment_id"]) + " · digest=" + S(r["environment_digest"]));
            }
        }
        if (o["invalid"] is JsonArray inv)
        {
            foreach (var node in inv)
            {
                if (node is not JsonObject x) continue;
                lines.Add("[INVALID] " + S(x["path"]) + " · " + S(x["code"]) + " · " + S(x["message"]));
            }
        }
        DiffText.Text = string.Join("\n", lines);
        ErrorText.Text = "";
        StatusText.Text = "已列出环境快照与运行环境";
    }

    private void OnRebuild(object sender, RoutedEventArgs e)
    {
        if (AppServices.Environment is null) { ErrorText.Text = "环境指纹服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        var oid = (OrderIdBox.Text ?? "").Trim();
        if (oid.Length == 0) { ErrorText.Text = "[NF-ENV-001] 需要生产单 id（po_...）；先在订单页建单并 release + run"; StatusText.Text = "未重跑：缺订单 id"; return; }
        var res = AppServices.Environment.Rebuild(oid, (LocaleBox.Text ?? "").Trim(), (TimezoneBox.Text ?? "").Trim(), AlignBaselineCheck.IsChecked == true);
        if (res.Result is not JsonObject rep) { ErrorText.Text = Err(res); StatusText.Text = "重跑失败（见错误码与修复）"; return; }
        var env = rep["environment"] as JsonObject;
        var cls = S(rep["classification"]);
        ClassificationText.Text = (cls == "environment_difference" ? "[ENVIRONMENT_DIFFERENCE] 环境差异（先按环境对齐重跑，不直接判内容坏）" :
            cls == "content_difference" ? "[CONTENT_DIFFERENCE] 内容差异（有效环境相同）" :
            cls == "environment_only" ? "[ENVIRONMENT_ONLY] 仅环境不同（内容逐项相等）" :
            cls == "identical" ? "[IDENTICAL] 内容逐项相等、环境相同" :
            cls == "unclassified" ? "[UNCLASSIFIED] 旧 run 未记录环境，不能归因" :
            cls == "blocked" ? "[BLOCKED] 阻断（见 blockers）" : cls) +
            " · verdict=" + S(rep["verdict"]) + " · comparison=" + S(env?["comparison"]) +
            " · effective_changed_fields=" + S(env?["effective_changed_fields"]) +
            "\n原因：" + S(env?["reason"]);
        var bl = new List<string>();
        foreach (var key in new[] { "baseline", "rebuild" })
        {
            if (env?[key] is JsonObject fp)
            {
                bl.Add(key + ": " + S(fp["id"]) + " · digest=" + S(fp["environment_digest"]) + " · locale=" + S(fp["locale"]) + " timezone=" + S(fp["timezone"]) +
                    " · os=" + S(fp["os"]?["family"]) + " " + S(fp["os"]?["version"]) + " arch=" + S(fp["arch"]) + " core=" + S(fp["runtime"]?["core"]) +
                    " · fonts=" + S(fp["fonts_info"]?["returned"]) + "/" + S(fp["fonts_info"]?["total"]) +
                    " · overrides(locale=" + S(fp["overrides"]?["locale"]) + ", timezone=" + S(fp["overrides"]?["timezone"]) + ", source=" + S(fp["overrides"]?["source"]) + ")");
            }
            else
            {
                bl.Add(key + ": （null：基线 run 未记录 environment）");
            }
        }
        BaselineText.Text = string.Join("\n", bl);
        var dl = new List<string>();
        if (env?["diff"] is JsonObject diff && diff["fields"] is JsonArray fields)
        {
            foreach (var node in fields)
            {
                if (node is not JsonObject f) continue;
                if (S(f["state"]) == "diff") dl.Add("[DIFF] " + S(f["field"]) + ": " + S(f["old"]) + " → " + S(f["new"]));
            }
            dl.Add("diff_digest=" + S(diff["diff_digest"]) + " · summary=" + S(diff["summary"]));
        }
        if (dl.Count == 0) dl.Add("（无环境差异字段 / 基线无环境可比较）");
        DiffText.Text = string.Join("\n", dl);
        var blockers = new List<string>();
        if (rep["blockers"] is JsonArray ba)
        {
            foreach (var node in ba)
            {
                if (node is not JsonObject b) continue;
                blockers.Add("[" + S(b["code"]) + "] path=" + S(b["path"]) + " · " + S(b["message"]) + " · fix: " + S(b["fix"]));
            }
        }
        ErrorText.Text = string.Join("\n", blockers);
        StatusText.Text = "已覆盖重跑：" + cls + " · report=" + S(rep["id"]) + " · report_digest=" + S(rep["report_digest"]);
    }

    private void OnShow(object sender, RoutedEventArgs e)
    {
        if (AppServices.Environment is null) { ErrorText.Text = "环境指纹服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        var id = (EnvIdBox.Text ?? "").Trim();
        if (id.Length == 0) { ErrorText.Text = "[NF-ENV-001] 需要 env_id（env_...）；修复：先 nf environment list 或 capture --save"; return; }
        var res = AppServices.Environment.Show(id);
        if (res.Result is not JsonObject o) { ErrorText.Text = Err(res); StatusText.Text = "显示失败：快照不存在/被改/不自洽"; return; }
        ClearDisplay();
        ShowFingerprint(o);
        ErrorText.Text = "";
        StatusText.Text = "已显示环境快照（摘要/id 复算自洽）";
    }

    private void OnSave(object sender, RoutedEventArgs e)
    {
        if (AppServices.Environment is null) { ErrorText.Text = "环境指纹服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        if (_current is null) { ErrorText.Text = "[NF-ENV-001] 没有可保存的环境指纹：先采集"; return; }
        var confirm = SaveConfirmCheck.IsChecked == true;
        var reason = (SaveReasonBox.Text ?? "").Trim();
        if (!confirm) { ErrorText.Text = "[NF-ENV-005] 保存环境指纹被拒绝：缺少显式确认（勾选确认框）；修复：看指纹后勾选确认并填原因再保存"; StatusText.Text = "未保存：缺确认"; return; }
        if (reason.Length == 0) { ErrorText.Text = "[NF-ENV-006] 保存环境指纹被拒绝：原因不能为空；修复：填写非空保存原因"; StatusText.Text = "未保存：空原因"; return; }
        var res = AppServices.Environment.Save(_current, confirm, reason);
        if (res.Result is not JsonObject o) { ErrorText.Text = Err(res); StatusText.Text = "保存失败：旧快照不覆盖 / 指纹被改 / 写盘失败"; return; }
        ErrorText.Text = "";
        StatusText.Text = "已保存：" + S(o["path"]) + "（already=" + S(o["already"]) + "，environment_digest=" + S(o["environment_digest"]) + "）";
    }
}
