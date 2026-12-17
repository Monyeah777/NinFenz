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
/// V6-44 可变项声明（确定性开关）Studio 页（静态面）：经 VariablesService 调同一核心 op
/// var-resolve / var-show / var-list / var-usage / var-audit / var-freeze / var-refresh。
/// 显示变量清单（name/value/kind/timezone/frozen/source/seed/draw）与 used_by 使用位置（哪里用了「今天」）；
/// usage 给 [RESOLVED]/[UNRESOLVED]/[UNVERIFIED] 文字标记；audit 给 NF-VAR-020/021/022；
/// freeze/refresh 仅显式勾选确认 + 非空原因（NF-VAR-005/006）；键盘 AccessKey/Tab/Enter/Escape + 读屏 AutomationProperties.Name/LiveSetting。
/// （本机 WinUI 构建 / UI smoke / 屏幕阅读器未跑，方案 §10 登记）。
/// </summary>
public sealed partial class VariablesPage : Page
{
    private JsonObject? _current;   // 最近一次显示的 nf-runtime-variables/1 清单

    public VariablesPage()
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

    private static string UsedByText(JsonNode? node)
    {
        if (node is not JsonObject e) return "";
        var parts = new List<string>();
        foreach (var k in new[] { "slot", "path", "artifact", "anchor" })
        {
            var v = S(e[k]);
            if (v.Length > 0) parts.Add(k + "=" + v);
        }
        return parts.Count == 0 ? "（无定位符）" : string.Join(" · ", parts);
    }

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        base.OnNavigatedTo(e);
        RootText.Text = "数据根：" + (AppServices.Variables?.Root ?? "(未就绪)") +
            " · resolve/show/list/usage/audit/diff 只读不写数据根；只有 freeze/refresh 写 root/runtime-variables/{active,declaration,<rv_id>}.json";
    }

    private void OnBack(object sender, RoutedEventArgs e)
    {
        if (Frame.CanGoBack) Frame.GoBack();
    }

    private void OnPageKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Escape && Frame.CanGoBack) { Frame.GoBack(); e.Handled = true; }
    }

    private void OnAtKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Enter) { OnResolve(sender, e); e.Handled = true; }
    }

    private void OnReasonKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Enter) { OnFreeze(sender, e); e.Handled = true; }
    }

    private void ClearDisplay()
    {
        _current = null;
        ErrorText.Text = "";
        ManifestText.Text = "";
        DigestText.Text = "";
        UsageText.Text = "";
        AuditText.Text = "";
        VariablesList.Items.Clear();
    }

    private void ShowManifest(JsonObject m)
    {
        _current = m;
        var vars = m["variables"] as JsonArray;
        var lines = new List<string>
        {
            "运行时变量清单 " + S(m["id"]) + " · schema=" + S(m["schema"]) + " · 变量 " + (vars?.Count ?? 0) + " 个"
        };
        VariablesList.Items.Clear();
        if (vars is not null)
        {
            foreach (var node in vars)
            {
                if (node is not JsonObject v) continue;
                var extra = "";
                if (S(v["timezone"]).Length > 0) extra += " · timezone=" + S(v["timezone"]);
                if (v["seed"] is not null) extra += " · seed=" + S(v["seed"]);
                if (v["draw"] is not null) extra += " · draw=" + S(v["draw"]);
                if (S(v["env"]).Length > 0) extra += " · env=" + S(v["env"]);
                var one = S(v["name"]) + " = " + S(v["value"]) + " [" + S(v["kind"]) + " · frozen=" + S(v["frozen"]) +
                    " · source=" + S(v["source"]) + extra + "]";
                lines.Add(one);
                VariablesList.Items.Add(one);
                if (v["used_by"] is JsonArray ub)
                {
                    if (ub.Count == 0)
                    {
                        lines.Add("    （未声明 used_by：若产物中实际出现该值，审计会报 NF-VAR-020 未记录用法）");
                    }
                    foreach (var e in ub)
                    {
                        var u = "    ↳ 用于 " + UsedByText(e);
                        lines.Add(u);
                        VariablesList.Items.Add(u);
                    }
                }
            }
        }
        ManifestText.Text = string.Join("\n", lines);
        DigestText.Text = "变量摘要 variables_digest=" + S(m["variables_digest"]) + " · id=" + S(m["id"]) +
            " · captured_at=" + S(m["captured_at"]) + " · revision=" + S(m["revision"]) +
            " · schema=" + S(m["schema"]) + "（captured_at/revision 不进摘要；与 CLI/MCP 同摘要）";
    }

    private void OnResolve(object sender, RoutedEventArgs e)
    {
        if (AppServices.Variables is null) { ErrorText.Text = "运行时变量服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        var res = AppServices.Variables.Resolve(VarsBox.Text ?? "", (AtBox.Text ?? "").Trim());
        if (res.Result is not JsonObject m) { ErrorText.Text = Err(res); StatusText.Text = "解析失败（见错误码与修复）"; return; }
        ClearDisplay();
        ShowManifest(m);
        ErrorText.Text = "";
        StatusText.Text = "已解析变量清单：" + S(m["id"]) + "（未冻结：frozen=false；要挂 run 需先冻结 freeze）";
    }

    private void OnShow(object sender, RoutedEventArgs e)
    {
        if (AppServices.Variables is null) { ErrorText.Text = "运行时变量服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        var id = (IdBox.Text ?? "").Trim();
        if (id.Length == 0) id = "active";
        var res = AppServices.Variables.Show(id);
        if (res.Result is not JsonObject m) { ErrorText.Text = Err(res); StatusText.Text = "显示失败：清单不存在/被改/不自洽"; return; }
        ClearDisplay();
        ShowManifest(m);
        ErrorText.Text = "";
        StatusText.Text = "已显示运行时变量清单（variables_digest/id 复算自洽）";
    }

    private void OnList(object sender, RoutedEventArgs e)
    {
        if (AppServices.Variables is null) { ErrorText.Text = "运行时变量服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        var res = AppServices.Variables.List();
        if (res.Result is not JsonObject o) { ErrorText.Text = Err(res); return; }
        var lines = new List<string>
        {
            "运行时变量清单库（root=" + S(o["root"]) + "）：快照 " + S(o["count"]) + " 份 · active=" + S(o["active_id"]) +
                "（valid=" + S(o["active_valid"]) + "） · runs " + S(o["runs_count"]) + " 个"
        };
        if (o["snapshots"] is JsonArray snaps)
        {
            foreach (var node in snaps)
            {
                if (node is not JsonObject s) continue;
                lines.Add("[SNAPSHOT] " + S(s["id"]) + " · valid=" + S(s["valid"]) + " issues=" + S(s["issues_count"]) +
                    " · rev=" + S(s["revision"]) + " · frozen_all=" + S(s["frozen_all"]) +
                    " · digest=" + S(s["variables_digest"]) + " · " + S(s["path"]));
            }
        }
        if (o["runs"] is JsonArray runs)
        {
            foreach (var node in runs)
            {
                if (node is not JsonObject r) continue;
                lines.Add("[RUN] " + S(r["run_id"]) + " · " + S(r["run_dir"]) + " · has_runtime_variables=" + S(r["has_runtime_variables"]) +
                    " · valid=" + S(r["valid"]) + " · rv=" + S(r["variables_id"]) + " · digest=" + S(r["variables_digest"]));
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
        ManifestText.Text = string.Join("\n", lines);
        ErrorText.Text = "";
        StatusText.Text = "已列出运行时变量快照与运行清单";
    }

    private void OnUsage(object sender, RoutedEventArgs e)
    {
        if (AppServices.Variables is null) { ErrorText.Text = "运行时变量服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        var id = (IdBox.Text ?? "").Trim();
        if (id.Length == 0) id = "active";
        var res = AppServices.Variables.Usage(id, (RunDirBox.Text ?? "").Trim());
        if (res.Result is not JsonObject u) { ErrorText.Text = Err(res); StatusText.Text = "usage 失败（见错误码与修复）"; return; }
        var lines = new List<string>
        {
            "变量使用位置（" + S(u["id"]) + " · artifact_checked=" + S(u["artifact_checked"]) + "）· " + S(u["summary"])
        };
        if (u["locations"] is JsonArray locs)
        {
            foreach (var node in locs)
            {
                if (node is not JsonObject l) continue;
                var state = l["resolved"] is null ? "[UNVERIFIED] 未核验" : (S(l["resolved"]) == "true" ? "[RESOLVED] 已定位" : "[UNRESOLVED] 未找到");
                var where = "";
                foreach (var k in new[] { "slot", "path", "artifact", "anchor" })
                    if (S(l[k]).Length > 0) where += (where.Length > 0 ? " · " : "") + k + "=" + S(l[k]);
                var tail = "";
                if (S(l["reason"]).Length > 0) tail += " · reason=" + S(l["reason"]);
                if (S(l["artifact_path"]).Length > 0) tail += " · " + S(l["artifact_path"]);
                lines.Add(S(l["variable"]) + " = " + S(l["value"]) + " → " + where + "  " + state + tail);
            }
        }
        if (lines.Count == 1) lines.Add("（没有任何 used_by 位置；可读性缺口，不伪造位置）");
        UsageText.Text = string.Join("\n", lines);
        ErrorText.Text = "";
        StatusText.Text = "已查看变量使用位置（哪里用了「今天」/ 哪个槽位 / 产物）";
    }

    private void OnAudit(object sender, RoutedEventArgs e)
    {
        if (AppServices.Variables is null) { ErrorText.Text = "运行时变量服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        var id = (IdBox.Text ?? "").Trim();
        if (id.Length == 0) id = "active";
        var res = AppServices.Variables.Audit(id, (RunDirBox.Text ?? "").Trim());
        if (res.Result is not JsonObject a) { ErrorText.Text = Err(res); StatusText.Text = "审计失败（见错误码与修复）"; return; }
        var lines = new List<string>
        {
            "变量使用审计：" + S(a["id"]) + " · verdict=" + S(a["verdict"]) + " · run_dir=" + S(a["run_dir"]) +
                " · 扫描产物 " + S(a["summary"]?["artifacts"]) + " 个 · 值出现 " + S(a["summary"]?["occurrences"]) +
                " 次 · 已声明 " + S(a["summary"]?["reported"]) + " · 未声明 " + S(a["summary"]?["unreported"]) +
                " · artifact 缺失 " + S(a["summary"]?["unresolved"]) + " · 声明未出现 " + S(a["summary"]?["declared_missing"])
        };
        if (a["matches"] is JsonArray ms)
        {
            foreach (var node in ms)
            {
                if (node is not JsonObject m) continue;
                lines.Add((S(m["declared"]) == "true" ? "[已声明] " : "[未声明] ") + S(m["variable"]) + " 在 " + S(m["artifact"]) + " 出现 " + S(m["occurrences"]) + " 次");
            }
        }
        if (a["issues"] is JsonArray issues)
        {
            foreach (var node in issues)
            {
                if (node is not JsonObject i) continue;
                lines.Add("[" + S(i["code"]) + "] " + S(i["message"]) + " · 修复：" + S(i["fix"]));
            }
        }
        if (S(a["verdict"]) == "not_checked")
            lines.Add("未检查：没有给 run 目录（用 运行目录 输入框）→ 无法扫描产物；不是通过");
        AuditText.Text = string.Join("\n", lines);
        ErrorText.Text = "";
        StatusText.Text = "已审计变量实际用法：verdict=" + S(a["verdict"]);
    }

    private bool CheckWriteGate()
    {
        if (WriteConfirmCheck.IsChecked != true)
        {
            ErrorText.Text = "[NF-VAR-005] 冻结/刷新运行时变量被拒绝：缺少显式确认（勾选确认框）；修复：看清单后勾选确认并填原因再试";
            StatusText.Text = "未写入：缺确认";
            return false;
        }
        if ((ReasonBox.Text ?? "").Trim().Length == 0)
        {
            ErrorText.Text = "[NF-VAR-006] 冻结/刷新运行时变量被拒绝：原因不能为空；修复：填写非空原因";
            StatusText.Text = "未写入：空原因";
            return false;
        }
        return true;
    }

    private void ShowReceipt(JsonObject r)
    {
        var manifest = r["manifest"] as JsonObject;
        if (manifest is not null) ShowManifest(manifest);
        StatusText.Text = "已完成 " + S(r["action"]) + "：" + S(r["id"]) + " · changed=" + S(r["changed"]) + " · already=" + S(r["already"]) +
            " · revision=" + S(r["revision"]) + " · digest=" + S(r["variables_digest"]) +
            (S(r["changed"]) == "false" ? "（值未变化：不伪造新值/新摘要；refresh 可用新 at 或 random draw+1）" : "");
    }

    private void OnFreeze(object sender, RoutedEventArgs e)
    {
        if (AppServices.Variables is null) { ErrorText.Text = "运行时变量服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        if (!CheckWriteGate()) return;
        var res = AppServices.Variables.Freeze(VarsBox.Text ?? "", (AtBox.Text ?? "").Trim(), true, (ReasonBox.Text ?? "").Trim());
        if (res.Result is not JsonObject r) { ErrorText.Text = Err(res); StatusText.Text = "冻结失败：见错误码与修复（旧快照不覆盖/被改拒绝）"; return; }
        ErrorText.Text = "";
        ShowReceipt(r);
    }

    private void OnRefresh(object sender, RoutedEventArgs e)
    {
        if (AppServices.Variables is null) { ErrorText.Text = "运行时变量服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        if (!CheckWriteGate()) return;
        var res = AppServices.Variables.Refresh(VarsBox.Text ?? "", (AtBox.Text ?? "").Trim(), true, (ReasonBox.Text ?? "").Trim());
        if (res.Result is not JsonObject r) { ErrorText.Text = Err(res); StatusText.Text = "刷新失败：见错误码与修复"; return; }
        ErrorText.Text = "";
        ShowReceipt(r);
    }
}
