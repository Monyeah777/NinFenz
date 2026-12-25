using System.Text.Json.Nodes;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.Ui;
using NFStudio.CoreClient;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-24 数据陈旧标记（nf-data-stale/1）Studio 页：
/// 只读检查（state/summary/stale_items/unknown_items/preflight）→ 陈旧徽标（文字 + 图标「⚠ STALE」/「？UNKNOWN」，不只颜色）
/// → 展开 old/new digest、原因、来源 dataset、path → 查看旧稿（明确「旧稿：基于旧数据，不是新数」）
/// → 重算受影响部分（需勾选确认；只 stale；before→after / 失败 code+path+fix）→ 暂不重算（记录 ack 后仍 stale）。
/// 全部经 DataStaleService 走同一 Rust 核心 op，与 CLI/MCP 同 report_digest/states/digests；不在 C# 另造 stale 判定。
/// 键盘可达（Tab/Enter/Space：列表回车查看旧稿）、AutomationProperties.Name、LiveSetting 读屏；状态/错误用文字表达、不只颜色。
/// UI smoke / WinUI 实跑与否见方案 §10（本机未跑时如实登记）。
/// </summary>
public sealed partial class StalePage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private JsonObject? _report;
    private JsonArray? _rows;

    public StalePage()
    {
        InitializeComponent();
    }


    private static bool Truth(JsonNode? n)
    {
        try { return n is JsonValue v && v.TryGetValue<bool>(out var b) && b; } catch { return false; }
    }


    private void SetStatus(string s) => StatusText.Text = s;

    private void SetError(string s)
    {
        ErrorText.Text = s;
        if (s.Length == 0) ErrorState.Hide();
    }

    private static string Icon(string state) => state == "stale" ? "⚠ STALE" : (state == "unknown" ? "？UNKNOWN" : "✓ FRESH");

    private static string Line(JsonObject it)
    {
        var st = S(it["state"]);
        return Icon(st) + " · " + S(it["kind"]) + " · " + S(it["id"]) + " · path=" + S(it["path"]) + " · reason=" + S(it["reason"]);
    }

    private void FillReport(JsonObject rep)
    {
        _report = rep;
        var sm = rep["summary"] as JsonObject ?? new();
        var pf = rep["preflight"] as JsonObject ?? new();
        SummaryText.Text = "state=" + S(rep["state"]) + " · stale=" + S(sm["stale"]) + " fresh=" + S(sm["fresh"])
            + " unknown=" + S(sm["unknown"]) + " · stale_outputs=" + S(sm["stale_outputs"])
            + " · blocking=" + S(pf["blocking"]) + " can_deliver=" + S(pf["can_deliver"])
            + " · report_digest=" + S(rep["report_digest"]) + " · id=" + S(rep["id"]);

        _rows = new JsonArray();
        StaleList.Items.Clear();
        BlockerList.Items.Clear();
        foreach (var key in new[] { "stale_items", "unknown_items" })
        {
            if (rep[key] is not JsonArray arr) continue;
            foreach (var n in arr)
            {
                if (n is not JsonObject o) continue;
                var idx = _rows.Count;
                _rows.Add(o.DeepClone());
                StaleList.Items.Add(idx + "｜" + Line(o));
                BlockerList.Items.Add("阻断 [" + (S(o["state"]) == "stale" ? "data_stale" : "data_stale_unknown") + "] "
                    + S(o["kind"]) + " " + S(o["id"]) + " · path=" + S(o["path"]) + " · reason=" + S(o["reason"])
                    + " → 修复：nf stale recompute --confirm（只重算受影响项）；ignore 只记录 ack，不解除阻断");
            }
        }
        ReportsEmptyState.Hide();
        if (_rows.Count == 0)
        {
            StaleList.Visibility = Visibility.Collapsed;
            AllFreshState.Show(PageStates.StaleAllFresh());
            DetailText.Text = "无受影响项。";
            DigestText.Text = "report_digest=" + S(rep["report_digest"]);
            OldDraftText.Text = "没有旧稿需要标注：当前产物与活动数据集摘要一致。";
        }
        else
        {
            AllFreshState.Hide();
            StaleList.Visibility = Visibility.Visible;
        }
    }

    private JsonObject? SelectedItem()
    {
        var s = (StaleList.SelectedItem?.ToString() ?? "").Trim();
        var bar = s.IndexOf('｜');
        if (bar <= 0 || _rows is null) return null;
        if (!int.TryParse(s.Substring(0, bar), out var idx)) return null;
        if (idx < 0 || idx >= _rows.Count) return null;
        return _rows[idx] as JsonObject;
    }

    private void ShowDetail(JsonObject it)
    {
        DetailText.Text = Icon(S(it["state"])) + " · kind=" + S(it["kind"]) + " · id=" + S(it["id"])
            + " · name=" + S(it["name"]) + " · path=" + S(it["path"]) + " · source=" + S(it["source"])
            + " · reason=" + S(it["reason"]) + " · slot=" + S(it["slot"]) + " · node_id=" + S(it["node_id"])
            + " · document_id=" + S(it["document_id"]) + " · target_ref=" + S(it["target_ref"]);
        DigestText.Text = "recorded_digest=" + S(it["recorded_digest"]) + " → current_digest=" + S(it["current_digest"])
            + " · value_digest=" + S(it["value_digest"])
            + " · computed=" + S(it["recorded_computed_digest"]) + " → " + S(it["current_computed_digest"])
            + " · dataset=" + S(it["recorded_dataset_digest"]) + " → " + S(it["current_dataset_digest"])
            + " · recorded_output_digest=" + S(it["recorded_output_digest"]);
        OldDraftText.Text = "旧稿（基于旧数据，不是新数）：id=" + S(it["id"]) + " · 旧值=" + S(it["recorded_value"])
            + " · 旧显示=" + S(it["recorded_display"]) + " · 旧 value_digest=" + S(it["value_digest"])
            + " · 它记录的 dataset_digest=" + S(it["recorded_dataset_digest"])
            + " · 当前活动 dataset_digest=" + S(it["current_dataset_digest"])
            + " · 原因=" + S(it["reason"]) + "。该内容不是新数；交付前请重算受影响部分。";
        if (it["current_error"] is JsonObject ce)
            SetError("当前数据集上重算会失败：" + S(ce["code"]) + " · " + S(ce["message"]) + " · 修复：" + S(ce["fix"]));
        else
            SetError("");
    }


    private void OnCheck(object sender, RoutedEventArgs e)
    {
        SetError("");
        var svc = _svc.Stale;
        if (svc is null) { ShowStaleServiceUnavailable(); return; }
        var res = svc.Check();
        if (res.Result is JsonObject r && S(r["schema"]) == "nf-data-stale/1")
        {
            FillReport(r);
            SetStatus("检查完成（只读）：state=" + S(r["state"]) + "；旧稿可看但已标 stale，交付前预检会阻断未处理项。");
        }
        else ShowStaleFailure(Err(res));
    }

    private void OnPreflight(object sender, RoutedEventArgs e)
    {
        SetError("");
        var svc = _svc.Stale;
        if (svc is null) { ShowStaleServiceUnavailable(); return; }
        var res = svc.Preflight();
        if (res.Result is JsonObject pf && S(pf["schema"]) == "nf-data-stale-preflight/1")
        {
            if (pf["report"] is JsonObject rep) FillReport(rep);
            PreflightText.Text = "交付前预检：can_deliver=" + S(pf["can_deliver"]) + " · state=" + S(pf["state"])
                + " · stale=" + S((pf["summary"] as JsonObject)?["stale"]) + " unknown=" + S((pf["summary"] as JsonObject)?["unknown"])
                + " · blockers=" + ((pf["blockers"] as JsonArray)?.Count ?? 0) + " · report_digest=" + S(pf["report_digest"]);
            var blockers = pf["blockers"] as JsonArray ?? new JsonArray();
            BlockerList.Items.Clear();
            foreach (var b in blockers)
            {
                if (b is not JsonObject bo) continue;
                BlockerList.Items.Add("阻断 [" + S(bo["code"]) + "] " + S(bo["kind"]) + " " + S(bo["id"])
                    + " · path=" + S(bo["path"]) + " · " + S(bo["message"]) + " → 修复：" + S(bo["fix"]));
            }
            SetStatus(Truth(pf["can_deliver"]) ? "预检通过：无 stale、无 unknown，可按新稿交付。" : "预检未通过：不得当新数交付；先重算受影响部分（ignore 只记录 ack，不解除阻断）。");
        }
        else ShowStaleFailure(Err(res));
    }

    private void OnShowReports(object sender, RoutedEventArgs e)
    {
        SetError("");
        var svc = _svc.Stale;
        if (svc is null) { ShowStaleServiceUnavailable(); return; }
        var res = svc.Show();
        if (res.Result is JsonObject r && r["reports"] is JsonArray reps)
        {
            StaleList.Items.Clear();
            _rows = null;
            AllFreshState.Hide();
            foreach (var n in reps)
            {
                if (n is not JsonObject o) continue;
                StaleList.Items.Add("已保存报告 · " + S(o["id"]) + " · state=" + S(o["state"]) + " · path=" + S(o["path"]) + " · report_digest=" + S(o["report_digest"]));
            }
            if (reps.Count == 0) ShowReportsEmpty(); else HideReportsEmpty();
            SetStatus("已保存报告 " + reps.Count + " 份（按 report_digest 不可变保存，可回看旧报告）。");
        }
        else ShowStaleFailure(Err(res));
    }

    private void OnStaleSelected(object sender, SelectionChangedEventArgs e)
    {
        var it = SelectedItem();
        if (it is not null) ShowDetail(it);
    }

    private void OnStaleKeyDown(object sender, KeyRoutedEventArgs e)
    {
        // 键盘可达：Enter / Space 查看所选陈旧项详情与旧稿（读屏可读）。
        if (e.Key == Windows.System.VirtualKey.Enter || e.Key == Windows.System.VirtualKey.Space)
        {
            var it = SelectedItem();
            if (it is not null) { ShowDetail(it); e.Handled = true; }
        }
    }

    private void OnViewOld(object sender, RoutedEventArgs e)
    {
        var it = SelectedItem();
        if (it is null) { SetError("先在列表中选择一个 stale 项，再查看旧稿。"); return; }
        ShowDetail(it);
        SetStatus("正在查看旧稿：内容基于旧数据（不是新数），已显式标 stale；可一键重算受影响部分。");
    }

    private void OnRecompute(object sender, RoutedEventArgs e)
    {
        SetError("");
        var confirm = ConfirmCheck.IsChecked == true;
        if (!confirm)
        {
            SetError("重算会写入节点与输出；请先勾选「我确认本次写入（需确认）」。缺省不写入。");
            return;
        }
        var svc = _svc.Stale;
        if (svc is null) { ShowStaleServiceUnavailable(); return; }
        var res = svc.Recompute(confirm);
        if (res.Result is JsonObject op)
        {
            if (Truth(op["ok"]) && op["report"] is JsonObject rep)
            {
                FillReport(rep);
                ResultText.Text = "重算完成（before=" + S(op["report_before_digest"]) + " → after=" + S(op["report_after_digest"]) + "）"
                    + " · changed=" + ((op["changed"] as JsonArray)?.Count ?? 0) + " · path=" + S(op["path"]);
                SetStatus("只重算了 stale 受影响项；fresh 节点字节不变；旧值/旧 trace/旧 report 保留。");
            }
            else
            {
                var failed = op["failed"] as JsonArray ?? new JsonArray();
                var lines = new System.Collections.Generic.List<string>();
                foreach (var f in failed)
                {
                    if (f is not JsonObject fo) continue;
                    lines.Add("[" + S(fo["code"]) + "] " + S(fo["path"]) + " · " + S(fo["message"]) + " → 修复：" + S(fo["fix"]));
                }
                ResultText.Text = "重算失败（整次回滚，无半写）：仍保持 stale/blocked。";
                SetError(string.Join("\n", lines).Length > 0 ? string.Join("\n", lines) : Err(res));
                SetStatus("重算失败：旧值与旧报告保留，未变 fresh；按 code/path/fix 修复后重试。");
            }
        }
        else SetError(Err(res));
    }

    private void OnIgnore(object sender, RoutedEventArgs e)
    {
        SetError("");
        var confirm = ConfirmCheck.IsChecked == true;
        var by = (ByBox.Text ?? "").Trim();
        if (!confirm) { SetError("ignore 是写入（记录 ack）：请先勾选确认（需确认）。"); return; }
        if (by.Length == 0) { SetError("ignore 必须填写记录人 by（谁）——不接受静默忽略。"); return; }
        var svc = _svc.Stale;
        if (svc is null) { ShowStaleServiceUnavailable(); return; }
        var res = svc.Ignore(by, (NoteBox.Text ?? "").Trim(), confirm);
        if (res.Result is JsonObject op && op["report"] is JsonObject rep)
        {
            FillReport(rep);
            ResultText.Text = "已记录 ignore ack（already=" + S(op["already"]) + "，by=" + S(op["by"]) + "）· acks=" + ((op["acks"] as JsonArray)?.Count ?? 0);
            SetStatus("已记录暂不重算：内容仍 stale，can_deliver 仍为 false（ignore 不解除交付阻断）。");
        }
        else SetError(Err(res));
    }
}
