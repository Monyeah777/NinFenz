using System.Text.Json.Nodes;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;
using NFStudio.CoreClient;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-25 长度预算槽位（nf-length-budget/1 + nf-length-check/1）Studio 页：
/// 模板预算加载 → 槽位内容实时输入（每次 TextChanged 调同一 core length-check）→ 文字化显示 used/min/max/remaining/over_by/under_by
/// 与「超 37 字 / 还差 12 字」→ 列表选中/回车/空格/按钮跳到对应槽位 → 模板预算编辑（需勾选确认，只改 slot.budget，不碰正文）。
/// 全部经 LengthService 走同一 Rust 核心 op，与 CLI/MCP 同 used/limits/issues/check_digest；不在 C# 另造计数规则。
/// 键盘可达、AutomationProperties.Name、LiveSetting 读屏；状态/错误用文字表达，不只颜色；无预算显示 n/a，不冒充通过。
/// UI smoke / WinUI 实跑与否见方案 §10（本机未跑时如实登记）。
/// </summary>
public sealed partial class LengthPage : Page
{
    private JsonObject? _spec;
    private JsonObject? _report;
    private JsonArray? _items;
    private string _specRel = "";
    private readonly Dictionary<string, TextBox> _slotBoxes = new();

    public LengthPage()
    {
        InitializeComponent();
    }

    private static string S(JsonNode? n)
    {
        if (n is null) return "";
        try { return n.GetValue<string>() ?? ""; } catch { return n.ToJsonString(); }
    }

    private static bool Truth(JsonNode? n)
    {
        try { return n is JsonValue v && v.TryGetValue<bool>(out var b) && b; } catch { return false; }
    }

    private static string Err(CoreResponse r) =>
        (r.Error?.Code ?? "") + " · " + (r.Error?.Message ?? "") + " · 修复指引：" + (r.Error?.Fix ?? "");

    private static string Icon(string status) => status switch
    {
        "over" => "▲ OVER（超限）",
        "under" => "▼ UNDER（不足）",
        "unknown" => "？UNKNOWN（缺内容）",
        "ok" => "✓ OK",
        _ => "— N/A",
    };

    private static string Label(string unit) => unit == "chars" ? "字" : (unit == "words" ? "词" : unit);

    private void SetStatus(string s) => StatusText.Text = s;
    private void SetError(string s) => ErrorText.Text = s;

    private JsonObject? ReadSpecFile(string rel)
    {
        SetError("");
        var root = System.IO.Path.GetFullPath(AppServices.Length!.Root);
        var full = System.IO.Path.GetFullPath(System.IO.Path.Combine(root, rel));
        if (!full.StartsWith(root, StringComparison.OrdinalIgnoreCase))
        {
            SetError("spec 路径越界：必须是数据根内的相对路径（不允许 .. 或绝对路径）。");
            return null;
        }
        if (!System.IO.File.Exists(full))
        {
            SetError("spec 文件不存在：" + rel + "（把模板的 nf-md-spec/1 放到数据根内，或用 CLI nf length budget show --spec ... 查看）");
            return null;
        }
        try
        {
            var node = JsonNode.Parse(System.IO.File.ReadAllText(full, System.Text.Encoding.UTF8));
            if (node is not JsonObject obj)
            {
                SetError("spec JSON 顶层必须是对象。");
                return null;
            }
            if (S(obj["schema"]) != "nf-md-spec/1")
            {
                SetError("该文件不是 nf-md-spec/1（schema=" + S(obj["schema"]) + "）。");
                return null;
            }
            return obj;
        }
        catch (Exception ex)
        {
            SetError("读取/解析 spec 失败：" + ex.Message);
            return null;
        }
    }

    private void OnLoadSpec(object sender, RoutedEventArgs e)
    {
        SetError("");
        _specRel = (SpecPathBox.Text ?? "").Trim();
        LoadSpecFromDisk();
    }

    private void LoadSpecFromDisk()
    {
        var spec = ReadSpecFile(_specRel);
        if (spec is null) return;
        _spec = spec;
        var bres = AppServices.Length!.BuildBudget(spec);
        if (bres.Result is JsonObject budget && S(budget["schema"]) == "nf-length-budget/1")
        {
            FillBudget(budget);
            RebuildSlotBoxes(budget);
            RunCheck();
            SetStatus("已加载模板预算（只读）：budget_digest=" + S(budget["budget_digest"]) + " · 输入槽位内容即实时重算；无预算为 n/a，不冒充通过。");
        }
        else SetError(Err(bres));
    }

    private void FillBudget(JsonObject b)
    {
        var parts = new List<string>
        {
            "budget_id=" + S(b["id"]),
            "budget_digest=" + S(b["budget_digest"]),
            "units: chars=unicode_scalar_lf / words=whitespace_tokens / tokens=ascii_runs_cjk_v1",
        };
        if (b["slots"] is JsonArray slots)
        {
            foreach (var n in slots)
            {
                if (n is not JsonObject s) continue;
                var min = S(s["min"]); var max = S(s["max"]);
                parts.Add("槽位 " + S(s["slot_id"]) + (S(s["section_id"]).Length > 0 ? "（" + S(s["section_id"]) + "）" : "")
                    + " " + (min.Length > 0 ? min : "-") + "–" + (max.Length > 0 ? max : "-") + " " + S(s["unit"]));
            }
        }
        if (b["sections"] is JsonArray sections)
        {
            foreach (var n in sections)
            {
                if (n is not JsonObject s) continue;
                parts.Add("章节 " + S(s["section_id"]) + " " + S(s["min"]) + "–" + S(s["max"]) + " " + S(s["unit"]));
            }
        }
        if (b["totals"] is JsonArray totals)
        {
            foreach (var n in totals)
            {
                if (n is not JsonObject t) continue;
                parts.Add("全篇 " + S(t["min"]) + "–" + S(t["max"]) + " " + S(t["unit"]));
            }
        }
        if ((b["slots"] as JsonArray)?.Count == 0 && (b["sections"] as JsonArray)?.Count == 0 && (b["totals"] as JsonArray)?.Count == 0)
            parts.Add("无预算（n/a）：未声明任何长度约束；不是通过。");
        BudgetText.Text = string.Join(" · ", parts);
    }

    private void RebuildSlotBoxes(JsonObject budget)
    {
        var old = new Dictionary<string, string>();
        foreach (var kv in _slotBoxes)
            old[kv.Key] = kv.Value.Text ?? "";
        SlotsPanel.Children.Clear();
        _slotBoxes.Clear();
        var seen = new HashSet<string>();
        if (budget["slots"] is JsonArray slots)
        {
            foreach (var n in slots)
            {
                if (n is not JsonObject s) continue;
                var sid = S(s["slot_id"]);
                if (sid.Length == 0 || !seen.Add(sid)) continue;
                var tb = new TextBox
                {
                    Header = "槽位 " + sid + " 内容（输入即实时计算；不自动截断）",
                    TextWrapping = TextWrapping.Wrap,
                    AcceptsReturn = true,
                    MinHeight = 64,
                    Tag = sid,
                };
                AutomationProperties.SetName(tb, "槽位 " + sid + " 内容：输入时调用同一核心 length-check 实时显示已用 上限 剩余 超多少或还差多少");
                if (old.TryGetValue(sid, out var oldText)) tb.Text = oldText;
                tb.TextChanged += OnSlotTextChanged;
                _slotBoxes[sid] = tb;
                SlotsPanel.Children.Add(tb);
            }
        }
        if (_slotBoxes.Count == 0)
        {
            SlotsPanel.Children.Add(new TextBlock
            {
                Text = "该模板没有槽位级长度预算（可能只声明了章节/全篇预算或无预算 n/a）；无需输入槽位内容。",
                TextWrapping = TextWrapping.Wrap,
            });
        }
    }

    private JsonObject CollectContents()
    {
        var o = new JsonObject();
        foreach (var kv in _slotBoxes)
            o[kv.Key] = kv.Value.Text ?? "";
        return o;
    }

    private void OnSlotTextChanged(object sender, TextChangedEventArgs e)
    {
        if (_spec is not null) RunCheck();
    }

    private void OnCheck(object sender, RoutedEventArgs e)
    {
        SetError("");
        if (_spec is null)
        {
            SetError("先点「加载模板预算（只读）」，再检查用量。");
            return;
        }
        RunCheck();
    }

    private void RunCheck()
    {
        if (_spec is null) return;
        var res = AppServices.Length!.Check(_spec, CollectContents());
        if (res.Result is JsonObject r && S(r["schema"]) == "nf-length-check/1")
            FillReport(r);
        else
            SetError(Err(res));
    }

    private void FillReport(JsonObject r)
    {
        _report = r;
        _items = r["items"] as JsonArray ?? new JsonArray();
        var sm = r["summary"] as JsonObject ?? new JsonObject();
        var state = S(r["state"]);
        SummaryText.Text = "state=" + state + " · applicable=" + S(r["applicable"]) + " · ok=" + S(sm["ok"])
            + " over=" + S(sm["over"]) + " under=" + S(sm["under"]) + " unknown=" + S(sm["unknown"])
            + " total=" + S(sm["total"]) + " · check_digest=" + S(r["check_digest"]) + " · budget_digest=" + S(r["budget_digest"]);
        ItemsList.Items.Clear();
        var detailLines = new List<string>();
        foreach (var n in _items)
        {
            if (n is not JsonObject it) continue;
            var idx = ItemsList.Items.Count;
            var line = idx + "｜" + Icon(S(it["status"])) + " · " + S(it["kind"]) + " " + S(it["id"])
                + " · used=" + (it["used"] is null ? "缺内容" : S(it["used"])) + " " + S(it["unit"])
                + " · min=" + (it["min"] is null ? "-" : S(it["min"])) + " max=" + (it["max"] is null ? "-" : S(it["max"]))
                + " · remaining=" + (it["remaining"] is null ? "-" : S(it["remaining"]))
                + " · over_by=" + S(it["over_by"]) + " under_by=" + S(it["under_by"])
                + " · path=" + S(it["path"]) + " · 修复：" + S(it["fix"]);
            ItemsList.Items.Add(line);
        }
        // 实时用量文字（读屏可读）：每个槽位已用/上限/剩余/超多少/还差多少。
        var usage = new List<string>();
        foreach (var n in _items)
        {
            if (n is not JsonObject it) continue;
            if (S(it["kind"]) != "slot") continue;
            var unit = S(it["unit"]);
            var used = it["used"] is null ? "缺内容" : S(it["used"]);
            var max = it["max"] is null ? "无上限" : S(it["max"]);
            var min = it["min"] is null ? "无下限" : S(it["min"]);
            var remaining = it["remaining"] is null ? "-" : S(it["remaining"]);
            var piece = S(it["slot_id"]) + "（" + unit + "）已用 " + used + " / 上限 " + max + " · 剩余 " + remaining
                + "（下限 " + min + "）";
            if (S(it["status"]) == "over") piece += " · 超 " + S(it["over_by"]) + " " + Label(unit);
            if (S(it["status"]) == "under") piece += " · 还差 " + S(it["under_by"]) + " " + Label(unit);
            if (S(it["status"]) == "unknown") piece += " · 缺内容 unknown（不等于 ok）";
            usage.Add(piece);
        }
        if (state == "na")
            UsageText.Text = "无预算（n/a）：未声明长度约束，不显示绿色通过，也不误拦预检。";
        else if (usage.Count > 0)
            UsageText.Text = "实时用量[" + state + "]：" + string.Join("；", usage);
        else
            UsageText.Text = "实时用量[" + state + "]：ok=" + S(sm["ok"]) + " over=" + S(sm["over"]) + " under=" + S(sm["under"]) + " unknown=" + S(sm["unknown"]);

        var overs = new List<string>();
        if (r["issues"] is JsonArray issues)
        {
            foreach (var n in issues)
            {
                if (n is not JsonObject isu) continue;
                var line = "[" + S(isu["code"]) + "] " + S(isu["kind"]) + " " + S(isu["id"])
                    + " · " + S(isu["message"]) + " · path=" + S(isu["path"]) + " · 修复：" + S(isu["fix"]);
                overs.Add(line);
            }
        }
        OverText.Text = state == "na" ? "无预算（n/a）：没有可超限/不足的约束。"
            : (overs.Count == 0 ? "无超限/不足/缺内容。" : string.Join("\n", overs));
        if (state == "violations") SetStatus("检查完成（只读）：有超限/不足（预检会阻断）——按每项修复调整内容或预算，不自动截断原文。");
        else if (state == "unknown") SetStatus("检查完成（只读）：有预算槽位缺内容（unknown 不等于 ok，预检会阻断）。");
        else if (state == "na") SetStatus("检查完成（只读）：无预算 n/a（不冒充通过，不误拦）。");
        else SetStatus("检查完成（只读）：全部长度预算满足。");
    }

    private JsonObject? SelectedItem()
    {
        var s = (ItemsList.SelectedItem?.ToString() ?? "").Trim();
        var bar = s.IndexOf('｜');
        if (bar <= 0 || _items is null) return null;
        if (!int.TryParse(s.Substring(0, bar), out var idx)) return null;
        if (idx < 0 || idx >= _items.Count) return null;
        return _items[idx] as JsonObject;
    }

    private void ShowDetail(JsonObject it)
    {
        DetailText.Text = Icon(S(it["status"])) + " · kind=" + S(it["kind"]) + " · id=" + S(it["id"])
            + " · slot_id=" + S(it["slot_id"]) + " · section_id=" + S(it["section_id"])
            + " · path=" + S(it["path"]) + " · unit=" + S(it["unit"])
            + " · used=" + S(it["used"]) + " min=" + S(it["min"]) + " max=" + S(it["max"])
            + " · remaining=" + S(it["remaining"]) + " · over_by=" + S(it["over_by"]) + " under_by=" + S(it["under_by"])
            + " · 修复：" + S(it["fix"]);
    }

    private void OnItemSelected(object sender, SelectionChangedEventArgs e)
    {
        var it = SelectedItem();
        if (it is not null) ShowDetail(it);
    }

    private void OnItemKeyDown(object sender, KeyRoutedEventArgs e)
    {
        // 键盘可达：Enter / Space 跳到所选检查项对应的槽位输入框。
        if (e.Key == Windows.System.VirtualKey.Enter || e.Key == Windows.System.VirtualKey.Space)
        {
            JumpToSelected();
            e.Handled = true;
        }
    }

    private void OnJumpToSlot(object sender, RoutedEventArgs e) => JumpToSelected();

    private void JumpToSelected()
    {
        var it = SelectedItem();
        if (it is null && _items is not null)
        {
            foreach (var n in _items)
            {
                if (n is JsonObject o && S(o["status"]) != "ok" && o["slot_id"] is not null) { it = o; break; }
            }
        }
        if (it is null)
        {
            SetError("先在列表中选择一个检查项（或先检查出有问题的槽位），再跳到槽位。");
            return;
        }
        var sid = S(it["slot_id"]);
        if (sid.Length == 0 || !_slotBoxes.TryGetValue(sid, out var box))
        {
            SetError("所选项不是槽位级预算（kind=" + S(it["kind"]) + "，path=" + S(it["path"]) + "）；章节/全篇请按 path 定位到所属槽位后修改。");
            return;
        }
        box.Focus(FocusState.Programmatic);
        SetStatus("已跳到槽位 " + sid + "（path=" + S(it["path"]) + "，status=" + S(it["status"]) + "）；修改内容即时重算，不自动截断。");
    }

    private void OnPreflight(object sender, RoutedEventArgs e)
    {
        SetError("");
        if (_spec is null) { SetError("先加载模板预算并输入槽位内容，再做长度预检。"); return; }
        RunCheck();
        if (_report is null) return;
        var state = S(_report["state"]);
        var sm = _report["summary"] as JsonObject ?? new JsonObject();
        string verdict;
        if (state == "violations")
            verdict = "阻断（blocking=true）：有 " + S(sm["violations"]) + " 项超限/不足；按 path/slot_id 定位修复后再预检。";
        else if (state == "unknown")
            verdict = "阻断（blocking=true）：有 " + S(sm["unknown"]) + " 项缺内容 unknown（不等于 ok）；补内容后再预检。";
        else if (state == "na")
            verdict = "n/a：未声明长度预算，不误拦预检（无预算不冒充通过）。";
        else
            verdict = "通过：全部长度预算满足（ok=" + S(sm["ok"]) + "）。";
        var first = "";
        if (_report["issues"] is JsonArray arr && arr.Count > 0 && arr[0] is JsonObject i0)
            first = " · 首项：[" + S(i0["code"]) + "] " + S(i0["message"]) + " · path=" + S(i0["path"]);
        PreflightText.Text = "长度预检：state=" + state + " · " + verdict + first + " · check_digest=" + S(_report["check_digest"]);
        SetStatus("长度预检完成（只读）：state=" + state + "；与 nf order can-build --length 同一判定口径。");
    }

    private void OnSaveBudget(object sender, RoutedEventArgs e)
    {
        SetError("");
        if (_spec is null) { SetError("先加载模板预算（只读），再编辑预算。"); return; }
        if (ConfirmCheck.IsChecked != true)
        {
            SetError("保存模板预算是写入：请先勾选「我确认本次写入（需确认）」。缺省不写入、零副作用。");
            return;
        }
        var slotId = (SlotIdBox.Text ?? "").Trim();
        var unit = ((UnitBox.SelectedItem as ComboBoxItem)?.Content?.ToString() ?? "chars").Trim();
        if (slotId.Length == 0) { SetError("请填写要改预算的槽位 slot_id（如 SLT-01）。"); return; }
        var patch = new JsonObject { ["slot_id"] = slotId, ["unit"] = unit };
        if (ClearCheck.IsChecked == true)
        {
            patch["clear"] = true;
        }
        else
        {
            var minText = (MinBox.Text ?? "").Trim();
            var maxText = (MaxBox.Text ?? "").Trim();
            if (minText.Length == 0 && maxText.Length == 0) { SetError("至少填 min 或 max 之一（或勾选清除）。"); return; }
            if (minText.Length > 0)
            {
                if (!int.TryParse(minText, out var minv) || minv < 0) { SetError("min 必须是 >=0 的整数。"); return; }
                patch["min"] = minv;
            }
            if (maxText.Length > 0)
            {
                if (!int.TryParse(maxText, out var maxv) || maxv < 1) { SetError("max 必须是 >=1 的整数。"); return; }
                patch["max"] = maxv;
            }
        }
        var res = AppServices.Length!.SetSpecBudget(_specRel, patch, true);
        if (res.Result is JsonObject op && Truth(op["ok"]))
        {
            ResultText.Text = "模板预算已写（需确认通过）：slot=" + slotId + " unit=" + unit
                + " · budget_digest=" + S(op["budget_digest"]) + " · changed_slots=" + (op["changed_slots"]?.ToJsonString() ?? "[]")
                + " · template_path=" + S(op["template_path"]) + " · before=" + S(op["before_digest"]) + " → after=" + S(op["after_digest"])
                + " · already=" + S(op["already"]) + "。槽位正文与其他字段未改。";
            LoadSpecFromDisk();
            SetStatus("模板预算已保存并重新加载：预算变更会让旧检查 stale；请重新检查/预检。");
        }
        else SetError(Err(res));
    }

    private void OnSavePreset(object sender, RoutedEventArgs e)
    {
        SetError("");
        if (_spec is null) { SetError("先加载模板预算（只读），再保存预算。"); return; }
        if (ConfirmCheck.IsChecked != true)
        {
            SetError("保存预算到数据根是写入：请先勾选「我确认本次写入（需确认）」。缺省不写入。");
            return;
        }
        var res = AppServices.Length!.SaveBudget(_spec, true);
        if (res.Result is JsonObject op && Truth(op["ok"]))
        {
            ResultText.Text = "预算已保存到数据根（需确认通过）：" + S(op["budget_id"]) + " · budget_digest=" + S(op["budget_digest"])
                + " · path=" + S(op["path"]) + " · already=" + S(op["already"]);
            SetStatus("规范化长度预算已落盘（length/budgets/<id>.json）；不修改任何槽位正文。");
        }
        else SetError(Err(res));
    }

    private void OnBack(object sender, RoutedEventArgs e)
    {
        if (Frame.CanGoBack) Frame.GoBack();
    }
}
