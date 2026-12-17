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
/// V6-49 约束包 Studio 页（静态面）：经 ConstraintService 调同一核心 op
/// constraint-pack-list / constraint-pack-show / constraint-eval / constraint-attach（validate 亦在 service）。
/// 页面展示：包列表、规则清单（id/kind/level/enabled/params/message/fix）、检测结果与违规定位
/// （rule_id/path/offset/line/column/match/context/expected/found/fix）、启用/禁用开关（disabled_rules → 新 task 版本挂接）。
/// 键盘 AccessKey/Tab/Enter/Escape + 读屏 AutomationProperties.Name/LiveSetting。
/// （本机 WinUI 构建 / UI smoke / 屏幕读屏器未跑，方案 §10 如实登记）。
/// </summary>
public sealed partial class ConstraintPage : Page
{
    private readonly List<JsonObject> _packs = new();
    private readonly List<JsonObject> _rules = new();

    public ConstraintPage()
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

    private static List<string> Csv(string? raw) =>
        (raw ?? "").Split(',', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries)
            .Distinct(StringComparer.Ordinal).OrderBy(x => x, StringComparer.Ordinal).ToList();

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        base.OnNavigatedTo(e);
        RootText.Text = "数据根：" + (AppServices.Constraints?.Root ?? "(未就绪)") +
            " · constraint-pack-list/show/validate/eval 只读不写；constraint-attach 是写 op（fs_write + capability edit + consent），把 pinned {id,version,digest,disabled_rules?} 挂到 task 生成新 task 版本（旧任务文件不变）";
    }

    private void OnBack(object sender, RoutedEventArgs e)
    {
        if (Frame.CanGoBack) Frame.GoBack();
    }

    private void OnPageKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Escape && Frame.CanGoBack) { Frame.GoBack(); e.Handled = true; }
    }

    private void OnPackIdKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.Enter) { OnShow(sender, e); e.Handled = true; }
    }

    private void ClearOutputs()
    {
        ErrorText.Text = "";
        VerdictText.Text = "";
        ReportSummaryText.Text = "";
        DetailText.Text = "";
        AttachSummaryText.Text = "";
        ViolationList.Items.Clear();
    }

    private void OnClear(object sender, RoutedEventArgs e)
    {
        ClearOutputs();
        HelpText.Visibility = Visibility.Collapsed;
    }

    private void UpdateToggleState()
    {
        var dis = Csv(DisabledRulesBox.Text);
        var idx = RuleList.SelectedIndex;
        if (idx >= 0 && idx < _rules.Count)
        {
            var rid = S(_rules[idx]["id"]);
            ToggleStateText.Text = "所选规则 " + rid + "：" + (dis.Contains(rid) ? "当前禁用（重挂将写入 disabled_rules）" : "当前启用") +
                " · 禁用列表=[" + string.Join(",", dis) + "]";
        }
        else
        {
            ToggleStateText.Text = "未选规则 · 禁用列表=[" + string.Join(",", dis) + "]（空=全部启用）";
        }
    }

    private void OnRuleSelected(object sender, SelectionChangedEventArgs e) => UpdateToggleState();

    private void OnToggleRule(object sender, RoutedEventArgs e)
    {
        if (RuleList.SelectedIndex < 0 || RuleList.SelectedIndex >= _rules.Count)
        {
            ErrorText.Text = "请先在规则清单里选中一条规则，再点启用/禁用";
            return;
        }
        ErrorText.Text = "";
        var rid = S(_rules[RuleList.SelectedIndex]["id"]);
        var dis = Csv(DisabledRulesBox.Text);
        if (dis.Contains(rid)) dis.Remove(rid); else dis.Add(rid);
        dis.Sort(StringComparer.Ordinal);
        DisabledRulesBox.Text = string.Join(",", dis);
        UpdateToggleState();
    }

    private void RenderPack(JsonObject p)
    {
        PackSummaryText.Text = "约束包 " + S(p["id"]) + "@" + S(p["version"]) + " · " + S(p["title"]) +
            "\n  pack_digest=" + S(p["pack_digest"]) + " · rules=" + ((p["rules"] as JsonArray)?.Count ?? 0);
        RuleList.Items.Clear();
        _rules.Clear();
        if (p["rules"] is JsonArray ra)
        {
            foreach (var node in ra)
            {
                if (node is not JsonObject r) continue;
                _rules.Add(r);
                var en = S(r["enabled"]) == "true" ? "enabled" : "DISABLED(pack)";
                RuleList.Items.Add("rule " + S(r["id"]) + " · [" + S(r["level"]) + "/" + S(r["kind"]) + "] · " + en +
                    " · message=" + S(r["message"]) + " · fix=" + S(r["fix"]) +
                    " · params=" + (r["params"]?.ToJsonString() ?? "{}"));
            }
        }
        if (PackIdBox.Text.Trim().Length == 0) PackIdBox.Text = S(p["id"]);
        if (VersionBox.Text.Trim().Length == 0) VersionBox.Text = S(p["version"]);
        UpdateToggleState();
    }

    private void RenderReport(JsonObject r)
    {
        var c = r["counts"] as JsonObject;
        VerdictText.Text = (S(r["passed"]) == "true" ? "PASS 通过" : "FAIL 不通过") +
            " · violations=" + S(c?["violations"]) + " · errors=" + S(c?["errors"]) + " · warnings=" + S(c?["warnings"]) +
            " · rules_checked=" + S(c?["rules_checked"]) + " · rules_disabled=" + S(c?["rules_disabled"]) +
            " · truncated=" + S(r["truncated"]) + " · report_digest=" + S(r["report_digest"]);
        var lines = new List<string>();
        if (r["packs"] is JsonArray pa)
        {
            foreach (var node in pa)
            {
                if (node is not JsonObject p) continue;
                lines.Add("pack " + S(p["id"]) + "@" + S(p["version"]) + " · digest=" + S(p["pack_digest"]) + " · rules=" + S(p["rule_count"]) + " enabled=" + S(p["enabled_rule_count"]));
            }
        }
        if (r["rules"] is JsonArray ra)
        {
            foreach (var node in ra)
            {
                if (node is not JsonObject rr) continue;
                lines.Add("  rule " + S(rr["rule_id"]) + " [" + S(rr["level"]) + "/" + S(rr["kind"]) + "] " + S(rr["status"]) +
                    " · violations=" + S(rr["violations"]) + (S(rr["status"]) == "disabled" ? " · disabled_by=" + S(rr["disabled_by"]) : ""));
            }
        }
        var t = r["target"] as JsonObject;
        lines.Add("target kind=" + S(t?["kind"]) + " digest=" + S(t?["digest"]) + " · disabled_rules=[" + string.Join(",", (r["disabled_rules"] as JsonArray)?.Select(x => S(x)) ?? Array.Empty<string>()) + "]");
        ReportSummaryText.Text = string.Join("\n", lines);
        ViolationList.Items.Clear();
        DetailText.Text = "";
        if (r["violations"] is JsonArray va)
        {
            foreach (var node in va)
            {
                if (node is not JsonObject v) continue;
                var loc = v["offset"] is null
                    ? "无位置（缺失/结构类）"
                    : "offset=" + S(v["offset"]) + " line=" + S(v["line"]) + " column=" + S(v["column"]) + " match=" + S(v["match"]) + " context=" + S(v["context"]);
                ViolationList.Items.Add("[" + S(v["severity"]) + "] " + S(v["code"]) + " · rule=" + S(v["rule_id"]) + " (" + S(v["rule_kind"]) + "/" + S(v["level"]) + ")" +
                    " · pack=" + S(v["pack_id"]) + "@" + S(v["pack_version"]) + " · path=" + S(v["path"]) + " · " + loc +
                    " · expected=" + S(v["expected"]) + " found=" + S(v["found"]) + " · " + S(v["message"]) + " · fix: " + S(v["fix"]));
            }
        }
        if (r["violations"] is JsonArray va2 && va2.Count > 0) ViolationList.SelectedIndex = 0;
        if (ViolationList.Items.Count == 0) ViolationList.Items.Add("（无违规）");
    }

    private void OnList(object sender, RoutedEventArgs e)
    {
        if (AppServices.Constraints is null) { ErrorText.Text = "约束包服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        ClearOutputs();
        var res = AppServices.Constraints.List();
        if (res.Error is not null || res.Result is not JsonObject r) { ErrorText.Text = Err(res); return; }
        PackList.Items.Clear();
        _packs.Clear();
        if (r["packs"] is JsonArray pa)
        {
            foreach (var node in pa)
            {
                if (node is not JsonObject p) continue;
                _packs.Add(p);
                PackList.Items.Add(S(p["id"]) + "@" + S(p["version"]) + " · " + S(p["title"]) + " · rules=" + S(p["rule_count"]) + " enabled=" + S(p["enabled_rule_count"]) + " · digest=" + S(p["pack_digest"]));
            }
        }
        var lines = new List<string>
        {
            "约束包 " + S(r["count"]) + " 个 · invalid=" + ((r["invalid"] as JsonArray)?.Count ?? 0) + " · list_digest=" + S(r["list_digest"])
        };
        if (r["invalid"] is JsonArray ia)
        {
            foreach (var node in ia)
            {
                if (node is not JsonObject i) continue;
                lines.Add("  [INVALID] " + S(i["path"]) + " " + S(i["code"]) + ": " + S(i["message"]) + " · fix: " + S(i["fix"]));
            }
        }
        PackSummaryText.Text = string.Join("\n", lines);
        VerdictText.Text = "包列表（只读）：坏/被改/改名/非归一化的包进 invalid，不静默跳过；选中一行可查看规则";
    }

    private void OnPackSelected(object sender, SelectionChangedEventArgs e)
    {
        var idx = PackList.SelectedIndex;
        if (idx < 0 || idx >= _packs.Count) return;
        PackIdBox.Text = S(_packs[idx]["id"]);
        VersionBox.Text = S(_packs[idx]["version"]);
    }

    private void OnShow(object sender, RoutedEventArgs e)
    {
        if (AppServices.Constraints is null) { ErrorText.Text = "约束包服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        ClearOutputs();
        var res = AppServices.Constraints.Show(PackIdBox.Text, VersionBox.Text);
        if (res.Error is not null || res.Result is not JsonObject p) { ErrorText.Text = Err(res); VerdictText.Text = "查看失败（包不存在或被改）"; return; }
        RenderPack(p);
        VerdictText.Text = "已载入约束包 " + S(p["id"]) + "@" + S(p["version"]) + " · pack_digest=" + S(p["pack_digest"]) + " · 规则级 enabled 假=包内关闭；挂接处可再 disabled_rules";
    }

    private void RunEval(Func<CoreResponse> call)
    {
        if (AppServices.Constraints is null) { ErrorText.Text = "约束包服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        ClearOutputs();
        if (PackIdBox.Text.Trim().Length == 0) { ErrorText.Text = "请先填包 id（cp_…）或刷新包列表选一行"; return; }
        var res = call();
        if (res.Error is not null || res.Result is not JsonObject r) { ErrorText.Text = Err(res); VerdictText.Text = "检测失败（包不存在/被改/请求非法）"; return; }
        RenderReport(r);
    }

    private void OnEvalText(object sender, RoutedEventArgs e) =>
        RunEval(() => AppServices.Constraints!.Eval(PackIdBox.Text, VersionBox.Text, OutputBox.Text, DisabledRulesBox.Text));

    private void OnEvalOutput(object sender, RoutedEventArgs e) =>
        RunEval(() => AppServices.Constraints!.EvalOutput(PackIdBox.Text, VersionBox.Text, OutputBox.Text, DisabledRulesBox.Text));

    private void OnAttach(object sender, RoutedEventArgs e)
    {
        if (AppServices.Constraints is null) { ErrorText.Text = "约束包服务未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        ErrorText.Text = "";
        AttachSummaryText.Text = "";
        if (PackIdBox.Text.Trim().Length == 0 || TaskIdBox.Text.Trim().Length == 0)
        {
            ErrorText.Text = "需要包 id（先刷新包列表或查看规则）与 task_id（st_…）";
            return;
        }
        var res = AppServices.Constraints.Attach(PackIdBox.Text, VersionBox.Text, TaskIdBox.Text, DisabledRulesBox.Text,
            ConfirmCheck.IsChecked == true, ReasonBox.Text);
        if (res.Error is not null || res.Result is not JsonObject r) { ErrorText.Text = Err(res); VerdictText.Text = "挂接被拒绝（零写）"; return; }
        var att = r["attachment"] as JsonObject;
        AttachSummaryText.Text = "约束包已挂接：" + S(r["target_kind"]) + " " + S(r["previous_target_id"]) + " -> " + S(r["target_id"]) +
            " · already=" + S(r["already"]) + " · changed=" + S(r["changed"]) +
            "\n  attachment=" + S(att?["id"]) + "@" + S(att?["version"]) + " digest=" + S(att?["digest"]) +
            " disabled_rules=[" + string.Join(",", (att?["disabled_rules"] as JsonArray)?.Select(x => S(x)) ?? Array.Empty<string>()) + "]" +
            "\n  target_path=" + S(r["target_path"]) + " target_digest=" + S(r["target_digest"]) + " receipt_digest=" + S(r["receipt_digest"]) +
            (S(r["target_id"]) != S(r["previous_target_id"]) ? "\n  新任务版本：" + S(r["target_id"]) + "（旧任务 " + S(r["previous_target_id"]) + " 不变，旧引用仍钉住旧包版本/摘要）" : "\n  同版本（已存在同一挂接，already=true）");
        VerdictText.Text = "挂接成功：后续 candidate submit 用新 task_id=" + S(r["target_id"]);
        TaskIdBox.Text = S(r["target_id"]);
    }

    private void OnHelp(object sender, RoutedEventArgs e)
    {
        HelpText.Visibility = HelpText.Visibility == Visibility.Visible ? Visibility.Collapsed : Visibility.Visible;
        VerdictText.Text = "口径：offset=0-based Unicode 标量偏移；line=1-based（按换行）；column=1-based 字符列；length 的 chars 同 V6-25（CRLF/CR→LF 后数标量）；citation 默认 [id] 语法；passed=violations 为空（should=warning 仍阻断，要放行显式禁用）；pack_digest 不含自身；report_digest=sha256(canonical(报告去掉 report_digest))";
    }
}
