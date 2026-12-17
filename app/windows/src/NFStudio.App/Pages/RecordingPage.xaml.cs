using System.Text.Json.Nodes;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;
using NFStudio.CoreClient;
using Windows.System;

namespace NFStudio.App.Pages;

/// <summary>V6-13 录制为做法：显式开始/停止/取消，录制中可见「● 录制中 · N 步」；步骤审阅编辑/删除/恢复；check → recompile → Replay → 确认 Save。</summary>
public sealed partial class RecordingPage : Page
{
    private static readonly string[] Actions = { "slot.set", "slot.edit", "param.set", "assemble", "export" };
    private JsonObject? _draft;
    private string _recId = "";

    public RecordingPage()
    {
        InitializeComponent();
        foreach (var a in Actions) ActionBox.Items.Add(a);
        ActionBox.SelectedIndex = 0;
        foreach (var f in new[] { "md", "json" }) FormatBox.Items.Add(f);
        FormatBox.SelectedIndex = 0;
        UpdateActionFields();
    }

    private static string S(JsonNode? node)
    {
        if (node is null) return "";
        try { return node.GetValue<string>() ?? ""; } catch { return node.ToJsonString(); }
    }
    private static string Raw(JsonNode? node) => node is null ? "" : node.ToJsonString();
    private static string Err(CoreResponse r) =>
        (r.Error?.Code ?? "") + " · " + (r.Error?.Message ?? "") + " · fix: " + (r.Error?.Fix ?? "");

    private static JsonNode? ParseOrString(string raw)
    {
        try { return JsonNode.Parse(raw); } catch { return JsonValue.Create(raw); }
    }

    private static string StepLine(JsonObject st)
    {
        var ex = S(st["exposure"]);
        var mark = ex == "public" || ex.Length == 0 ? "" : " 🔒";
        return "#" + S(st["seq"]) + " [" + S(st["action"]) + "] " + S(st["label"]) + " · " + S(st["status"]) +
               " · exposure=" + ex + mark + " · 结果: " + S(st["preview"]);
    }

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        base.OnNavigatedTo(e);
        RootText.Text = "数据根：" + (AppServices.Recordings?.Root ?? "(未就绪)") + " · 草案在 recordings/；save 只写新 recipe/spec/graph（新 id），不改旧对象";
        var svc = AppServices.Recordings;
        if (svc is null) return;
        if ((SlotsBox.Text ?? "").Trim().Length == 0 && TitleBox.Text is not null) TitleBox.Text = "";
        var active = svc.Active();
        if (active.Ok) SetDraft(active.Result as JsonObject);
    }

    private void OnBack(object sender, RoutedEventArgs e)
    {
        if (Frame.CanGoBack) Frame.GoBack();
    }

    private void OnPageKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == VirtualKey.F5)
        {
            OnReplay(this, new RoutedEventArgs());
            e.Handled = true;
        }
        else if (e.Key == VirtualKey.S && (Microsoft.UI.Input.InputKeyboardSource.GetKeyStateForCurrentThread(VirtualKey.Control) & Windows.UI.Core.CoreVirtualKeyStates.Down) != 0)
        {
            OnSave(this, new RoutedEventArgs());
            e.Handled = true;
        }
    }

    private void OnActionChanged(object sender, SelectionChangedEventArgs e) => UpdateActionFields();

    private void UpdateActionFields()
    {
        if (SlotBox is null || ParamBox is null || ValueBox is null || FormatBox is null) return;
        var action = ActionBox?.SelectedItem as string ?? "slot.set";
        var needsSlot = action == "slot.set" || action == "slot.edit";
        var needsParam = action == "param.set";
        SlotBox.IsEnabled = needsSlot;
        ParamBox.IsEnabled = needsParam;
        ValueBox.IsEnabled = needsSlot || needsParam;
        FormatBox.IsEnabled = action == "export";
    }

    private void SetDraft(JsonObject? d)
    {
        _draft = d;
        if (d is null) return;
        _recId = S(d["id"]);
        var state = S(d["state"]);
        var steps = d["steps"] as JsonArray ?? new JsonArray();
        RecordingBannerText.Text = state == "recording"
            ? ("● 录制中 · " + steps.Count + " 步")
            : ("○ " + state + " · " + steps.Count + " 步（已冻结/已停止）");
        StartStatusText.Text = "recording_id=" + _recId + " · state=" + state + " · recording_digest=" + S(d["recording_digest"]);
        StepsList.Items.Clear();
        foreach (var n in steps) if (n is JsonObject st) StepsList.Items.Add(StepLine(st));
        var saved = d["recipe"] is JsonObject;
        StartButton.IsEnabled = state != "recording" && !saved;
        StopButton.IsEnabled = state == "recording";
        CancelButton.IsEnabled = state == "recording" || state == "stopped" || state == "compiled" || state == "replay_failed";
        StepButton.IsEnabled = state == "recording";
        EditButton.IsEnabled = !saved && state != "recording" && state != "rejected";
        RemoveButton.IsEnabled = EditButton.IsEnabled;
        RestoreButton.IsEnabled = EditButton.IsEnabled;
        RecompileButton.IsEnabled = EditButton.IsEnabled;
        CheckButton.IsEnabled = _recId.Length > 0;
        ReplayButton.IsEnabled = _recId.Length > 0 && state != "recording" && state != "rejected";
        SaveButton.IsEnabled = state == "replay_ok" && !saved;
        StepStatusText.Text = state == "recording"
            ? ("录制中 · 已有 " + steps.Count + " 步；可继续记录语义动作，停止后审阅。")
            : (state == "replay_ok" ? "回放通过（replay_ok）：可确认保存为新做法。" : "审阅/重验后请 Replay；最终 digest 一致才可保存。");
        var rep = d["replay"] as JsonObject;
        if (rep is not null)
        {
            ReplayStatusText.Text = "回放 ok=" + S(rep["ok"]) + " · fresh_root=" + S(rep["fresh_root"]) +
                " · final_digest=" + S(rep["final_digest"]) + " · expected=" + S(rep["expected_final_digest"]);
            ReplayList.Items.Clear();
            if (rep["steps"] is JsonArray rsteps)
                foreach (var n in rsteps) if (n is JsonObject row)
                    ReplayList.Items.Add("#" + S(row["seq"]) + " [" + S(row["action"]) + "] " + (S(row["match"]) == "true" ? "match" : S(row["status"])) +
                        " · expected_after=" + S(row["expected_after"]) + " · actual_after=" + S(row["actual_after"]));
            IssuesText.Text = rep["failure"] is JsonObject f
                ? ("回放失败 seq=" + S(f["seq"]) + " · code=" + S(f["code"]) + " · expected=" + S(f["expected"]) + " · actual=" + S(f["actual"]) +
                   "\nfix: " + S(f["fix"]))
                : "";
        }
        var red = d["redactions"] as JsonArray;
        if (red is not null && red.Count > 0)
        {
            var items = new List<string>();
            foreach (var n in red) if (n is JsonObject r)
                items.Add("seq=" + S(r["seq"]) + ":" + S(r["field"]) + "(" + S(r["exposure"]) + ")");
            IssuesText.Text = (IssuesText.Text ?? "") + "\n敏感脱敏登记（原文不入录制/错误/recipe）: " + string.Join(", ", items);
        }
    }

    private JsonObject? SelectedStep()
    {
        var idx = StepsList.SelectedIndex;
        if (_draft is null || idx < 0) return null;
        if (_draft["steps"] is JsonArray arr && idx < arr.Count && arr[idx] is JsonObject st) return st;
        return null;
    }

    private void OnStepSelected(object sender, SelectionChangedEventArgs e)
    {
        var st = SelectedStep();
        if (st is null) { StepDetailText.Text = ""; return; }
        StepDetailText.Text = "选中 #" + S(st["seq"]) + " [" + S(st["action"]) + "] " + S(st["label"]) + " · status=" + S(st["status"]) +
            " · exposure=" + S(st["exposure"]) + " · target=" + S(st["target"]) +
            " · before=" + S(st["before_digest"]) + " → after=" + S(st["after_digest"]) +
            (S(st["exposure"]) != "public" ? " · 敏感值只记 [redacted] + value_digest（原文不显示、不写入录制）" : "") +
            (st["original"] is JsonObject ? " · original/diff=" + Raw(st["original"]?["diff"]) : "");
        ReviewLabelBox.Text = S(st["label"]);
        JsonObject? inp = st["input"] as JsonObject;
        var action = S(st["action"]);
        if (action == "slot.set" || action == "slot.edit" || action == "param.set")
            ReviewValueBox.Text = S(st["exposure"]) == "public" ? S(inp?["value"]) : "";
        else
            ReviewValueBox.Text = "";
    }

    private bool TrySeq(out int seq)
    {
        seq = 0;
        var st = SelectedStep();
        if (st is null) return false;
        return int.TryParse(S(st["seq"]), out seq) && seq > 0;
    }

    private void OnStart(object sender, RoutedEventArgs e)
    {
        var svc = AppServices.Recordings;
        if (svc is null) { StartStatusText.Text = "核心尚未就绪：" + (AppServices.Error ?? "请稍后重试"); return; }
        var slots = new Dictionary<string, string>();
        foreach (var line in (SlotsBox.Text ?? "").Split('\n', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries))
        {
            var i = line.IndexOf('=');
            if (i > 0) slots[line[..i].Trim()] = line[(i + 1)..];
        }
        var res = svc.Start((TitleBox.Text ?? "").Trim(), (OrderIdBox.Text ?? "").Trim(), null, slots, null);
        if (!res.Ok) { StartStatusText.Text = "开始录制失败：" + Err(res); return; }
        SetDraft(res.Result as JsonObject);
        StartStatusText.Text = "已开始录制 " + _recId + "（显式 start）。敏感字段只记 [redacted]；原文不写入录制。";
    }

    private void OnStop(object sender, RoutedEventArgs e)
    {
        var svc = AppServices.Recordings;
        if (svc is null || _recId.Length == 0) { StartStatusText.Text = "先开始录制"; return; }
        var res = svc.Stop(_recId);
        if (!res.Ok) { StartStatusText.Text = "stop 失败：" + Err(res); return; }
        SetDraft(res.Result as JsonObject);
        StartStatusText.Text = "已停止（stopped）：步骤冻结；可审阅 edit/remove/restore 后 check → recompile → Replay → Save。";
    }

    private void OnCancel(object sender, RoutedEventArgs e)
    {
        var svc = AppServices.Recordings;
        if (svc is null || _recId.Length == 0) { StartStatusText.Text = "先开始录制"; return; }
        var res = svc.Cancel(_recId);
        if (!res.Ok) { StartStatusText.Text = "cancel 失败：" + Err(res); return; }
        SetDraft(res.Result as JsonObject);
        StartStatusText.Text = "已取消（rejected）：已录步骤保留审计、不参与回放/保存。";
    }

    private void OnStep(object sender, RoutedEventArgs e)
    {
        var svc = AppServices.Recordings;
        if (svc is null || _recId.Length == 0) { StepStatusText.Text = "先开始录制（start）"; return; }
        var action = ActionBox.SelectedItem as string ?? "slot.set";
        JsonObject input;
        if (action == "slot.set" || action == "slot.edit")
            input = new JsonObject { ["slot"] = (SlotBox.Text ?? "").Trim(), ["value"] = ValueBox.Text ?? "" };
        else if (action == "param.set")
            input = new JsonObject { ["param"] = (ParamBox.Text ?? "").Trim(), ["value"] = ParseOrString(ValueBox.Text ?? "") ?? JsonValue.Create("") };
        else if (action == "export")
            input = new JsonObject { ["format"] = FormatBox.SelectedItem as string ?? "md" };
        else
            input = new JsonObject();
        var res = svc.Step(_recId, action, input, (LabelBox.Text ?? "").Trim());
        if (!res.Ok) { StepStatusText.Text = "step 失败：" + Err(res) + "（值原文不会回显）"; return; }
        SetDraft(res.Result as JsonObject);
        StepStatusText.Text = "已记录一步。敏感字段只记 [redacted] + value_digest（原文不写入录制/错误/recipe）。";
        ValueBox.Text = "";
        LabelBox.Text = "";
    }

    private void OnEdit(object sender, RoutedEventArgs e)
    {
        var svc = AppServices.Recordings;
        if (svc is null || _recId.Length == 0) { ReviewStatusText.Text = "先开始录制并停止"; return; }
        if (!TrySeq(out var seq)) { ReviewStatusText.Text = "先在步骤列表选一步"; return; }
        var st = SelectedStep();
        var label = (ReviewLabelBox.Text ?? "").Trim();
        var val = ReviewValueBox.Text ?? "";
        JsonNode? v = null;
        if (val.Length > 0)
            v = st is not null && S(st["action"]) == "param.set" ? ParseOrString(val) : JsonValue.Create(val);
        var res = svc.Decide(_recId, seq, "edit", label.Length > 0 ? label : null, v, null);
        if (!res.Ok) { ReviewStatusText.Text = "edit 失败：" + Err(res); return; }
        SetDraft(res.Result as JsonObject);
        ReviewStatusText.Text = "已修改第 " + seq + " 步（edited，original/diff 保留）；旧回放作废，需重新 check/recompile/Replay。";
    }

    private void OnRemove(object sender, RoutedEventArgs e) => DecideSimple("remove");
    private void OnRestore(object sender, RoutedEventArgs e) => DecideSimple("restore");

    private void DecideSimple(string action)
    {
        var svc = AppServices.Recordings;
        if (svc is null || _recId.Length == 0) { ReviewStatusText.Text = "先开始录制并停止"; return; }
        if (!TrySeq(out var seq)) { ReviewStatusText.Text = "先在步骤列表选一步"; return; }
        var res = svc.Decide(_recId, seq, action);
        if (!res.Ok) { ReviewStatusText.Text = action + " 失败：" + Err(res); return; }
        SetDraft(res.Result as JsonObject);
        ReviewStatusText.Text = "已 " + action + " 第 " + seq + " 步；removed 保留记录但不参与回放，必须重新校验/回放。";
    }

    private void OnCheck(object sender, RoutedEventArgs e)
    {
        var svc = AppServices.Recordings;
        if (svc is null || _recId.Length == 0) { CheckStatusText.Text = "先开始录制"; return; }
        var res = svc.Check(_recId);
        if (!res.Ok) { CheckStatusText.Text = "check 调用失败：" + Err(res); return; }
        var rep = res.Result as JsonObject;
        CheckStatusText.Text = "verdict=" + S(rep?["verdict"]) + " · ok=" + S(rep?["ok"]) + " · state=" + S(rep?["state"]) +
            " · chain_ok=" + S(rep?["chain_ok"]) + " · dependencies_ok=" + S(rep?["dependencies_ok"]) +
            " · digest_ok=" + S(rep?["digest_ok"]) + " · base_ok=" + S(rep?["base_ok"]) +
            " · recording_digest=" + S(rep?["recording_digest"]);
        var lines = new List<string>();
        if (rep?["issues"] is JsonArray issues)
            foreach (var n in issues) if (n is JsonObject it)
                lines.Add(S(it["code"]) + " · seq=" + S(it["seq"]) + " · " + S(it["path"]) + " · " + S(it["message"]) + " · fix: " + S(it["fix"]));
        if (rep?["dependencies"] is JsonArray deps)
            foreach (var n in deps) if (n is JsonObject dp)
                lines.Add("依赖: 第 " + S(dp["seq"]) + " 步需要 " + S(dp["what"]) + "（缺失来源 seq=" + S(dp["needs_seq"]) + "）");
        IssuesText.Text = lines.Count == 0 ? (S(rep?["ok"]) == "true" ? "完整性校验通过" : "") : string.Join("\n", lines);
    }

    private void OnRecompile(object sender, RoutedEventArgs e)
    {
        var svc = AppServices.Recordings;
        if (svc is null || _recId.Length == 0) { CheckStatusText.Text = "先开始录制"; return; }
        var res = svc.Recompile(_recId);
        if (!res.Ok) { CheckStatusText.Text = "recompile 失败：" + Err(res); return; }
        SetDraft(res.Result as JsonObject);
        CheckStatusText.Text = "已按当前 kept 步骤重算期望（state=compiled）：下一步 Replay。";
    }

    private void OnReplay(object sender, RoutedEventArgs e)
    {
        var svc = AppServices.Recordings;
        if (svc is null || _recId.Length == 0) { ReplayStatusText.Text = "先开始录制"; return; }
        var res = svc.Replay(_recId);
        if (!res.Ok) { ReplayStatusText.Text = "replay 调用失败：" + Err(res); return; }
        var result = res.Result as JsonObject;
        var report = result?["report"] as JsonObject;
        if (result?["draft"] is JsonObject upd) SetDraft(upd);
        if (report is null) { ReplayStatusText.Text = "replay 未返回 report"; return; }
        ReplayStatusText.Text = "回放 ok=" + S(report["ok"]) + " · fresh_root=" + S(report["fresh_root"]) +
            " · final_digest=" + S(report["final_digest"]) + " · expected=" + S(report["expected_final_digest"]) +
            " · replay_digest=" + S(report["replay_digest"]);
        ReplayList.Items.Clear();
        if (report["steps"] is JsonArray rows)
            foreach (var n in rows) if (n is JsonObject row)
                ReplayList.Items.Add("#" + S(row["seq"]) + " [" + S(row["action"]) + "] " + (S(row["match"]) == "true" ? "match" : S(row["status"])) +
                    " · expected_after=" + S(row["expected_after"]) + " · actual_after=" + S(row["actual_after"]));
        if (report["failure"] is JsonObject f)
            IssuesText.Text = "回放失败 seq=" + S(f["seq"]) + " · code=" + S(f["code"]) + " · expected=" + S(f["expected"]) +
                " · actual=" + S(f["actual"]) + "\nmessage: " + S(f["message"]) + "\nfix: " + S(f["fix"]);
        else
            IssuesText.Text = S(report["ok"]) == "true" ? "回放通过（每一步 match 且最终 digest 一致）：可确认保存为新做法。" : "";
    }

    private void OnSave(object sender, RoutedEventArgs e)
    {
        var svc = AppServices.Recordings;
        if (svc is null || _recId.Length == 0) { SaveStatusText.Text = "先开始录制"; return; }
        if (ConfirmSaveCheck.IsChecked != true) { SaveStatusText.Text = "先勾选「我确认保存为新的 nf-recipe」再保存（未确认不写任何文件）"; return; }
        var res = svc.Save(_recId, true);
        if (!res.Ok) { SaveStatusText.Text = "保存失败：" + Err(res); return; }
        var r = res.Result as JsonObject;
        if (r?["draft"] is JsonObject upd) SetDraft(upd);
        SaveStatusText.Text = "已保存新做法：recipe=" + S(r?["recipe"]?["id"]) + " v" + S(r?["recipe"]?["version"]) +
            " · digest=" + S(r?["recipe"]?["digest"]) + " · already_saved=" + S(r?["already_saved"]) +
            " · spec=" + S(r?["spec"]?["id"]) + " · graph=" + S(r?["graph"]?["id"]) +
            "（新 id/version；derived_from.kind=recipe-recording；旧 order/recipe 未改）";
    }
}
