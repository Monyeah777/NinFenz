using System.Text.Json;
using System.Text.Json.Nodes;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;
using NFStudio.CoreClient;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-26 要点单元（Point Unit）Studio 页：要点库（列表/搜索/新建）→ 详情（statement/来源/证据状态/版本/digest）
/// → 来源跳 claim/input 定位 → 被谁引用 usage 清单（count/list/kind 一致，locator 可跳，stale 文字+图标）
/// → 改 statement 一次 + if_match_digest 保存 → 旧 view 标 stale → 重渲染后 longform 段落 / card 一句 / qa 摘要同源同步。
/// 全部经 PointService 走同一 Rust 核心 op，与 CLI/MCP 同 point_digest/render_digest/usage_digest；不在 C# 另造 digest/usage。
/// 键盘可达（Tab/Enter/Space 列表项）、AutomationProperties.Name、LiveSetting 读屏；状态/错误用文字表达、不只颜色。
/// UI smoke / WinUI 实跑与否见方案 §10（本机未跑时如实登记）。
/// </summary>
public sealed partial class PointPage : Page
{
    private JsonArray? _points;
    private JsonArray? _sources;
    private JsonArray? _usageRows;
    private JsonObject? _point;
    private string _digest = "";

    public PointPage()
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

    private void SetStatus(string s) => StatusText.Text = s;
    private void SetError(string s) => ErrorText.Text = s;

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        base.OnNavigatedTo(e);
        RootText.Text = "数据根：" + (AppServices.Points?.Root ?? "未初始化") + " · 写入落点：point-units/<id>/v<version>.json · point-views/<point_id>/<view_id>.json · 历史：point-view-history/";
        LoadList(SearchBox.Text);
    }

    private void OnBack(object sender, RoutedEventArgs e)
    {
        if (Frame.CanGoBack) Frame.GoBack();
    }

    private int SelectedIndex(ListView list)
    {
        var s = (list.SelectedItem?.ToString() ?? "").Trim();
        var bar = s.IndexOf('｜');
        if (bar <= 0) return -1;
        return int.TryParse(s.Substring(0, bar), out var idx) ? idx : -1;
    }

    // ---------------------------------------------------------------- library

    private void LoadList(string? query)
    {
        SetError("");
        var res = AppServices.Points!.List(query);
        if (res.Result is JsonObject r && r["points"] is JsonArray pts)
        {
            _points = pts;
            PointsList.Items.Clear();
            foreach (var n in pts)
            {
                if (n is not JsonObject p) continue;
                var u = p["usage"] as JsonObject;
                var idx = _points.Count - 1;
                // ListView item index prefix is the position in _points (same order as pts).
                var pos = 0;
                foreach (var _ in _points) { if (ReferenceEquals(_, n)) break; pos++; }
                PointsList.Items.Add(pos + "｜" + S(p["id"]) + " v" + S(p["version"])
                    + " · [" + (S(p["state"]) == "valid" ? "✓ VALID" : "⚠ INVALID") + "]"
                    + " · usage=" + S(u?["total"]) + "(stale=" + S(u?["stale"]) + ")"
                    + " · " + S(p["title"]) + " — " + S(p["statement"]));
            }
            if (pts.Count == 0) PointsList.Items.Add("（要点库为空：填标题/statement/source JSON，勾选确认后点「新建要点」）");
            LibraryStatus.Text = "要点 " + S(r["count"]) + " 条（扫描 " + S(r["scanned"]) + " 条记录）· 无效记录 " + ((r["invalid"] as JsonArray)?.Count ?? 0) + " 条";
        }
        else SetError(Err(res));
    }

    private void OnSearch(object sender, RoutedEventArgs e) => LoadList(SearchBox.Text);

    private void OnCreate(object sender, RoutedEventArgs e)
    {
        SetError("");
        if (ConfirmCheck.IsChecked != true) { SetError("新建要点是写入：请先勾选「我确认本次写入（需确认）」。缺省不写入。"); return; }
        JsonObject? source;
        try { source = JsonNode.Parse(string.IsNullOrWhiteSpace(NewSourceBox.Text) ? "null" : NewSourceBox.Text) as JsonObject; }
        catch (JsonException ex) { SetError("source JSON 解析失败：" + ex.Message); return; }
        if (source is null) { SetError("source 必须是 JSON 对象：claim_refs 或 input_refs 至少一条（无来源要点不成立）。"); return; }
        var res = AppServices.Points!.Create(NewTitleBox.Text ?? "", NewStatementBox.Text ?? "", source, NewLabelsBox.Text, true, null, (ByBox.Text ?? "").Trim());
        if (res.Result is JsonObject r && r["point"] is JsonObject p)
        {
            SetStatus("要点" + (Truth(r["already"]) ? "已存在(already)" : "已创建") + "：" + S(p["id"]) + " v" + S(p["version"]) + " · point_digest=" + S(p["point_digest"]));
            LoadList(SearchBox.Text);
            LoadPoint(S(p["id"]));
        }
        else SetError(Err(res));
    }

    private void OnPointSelected(object sender, SelectionChangedEventArgs e)
    {
        var idx = SelectedIndex(PointsList);
        if (idx >= 0 && _points is not null && idx < _points.Count && _points[idx] is JsonObject p) LoadPoint(S(p["id"]));
    }

    private void OnPointKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter || e.Key == Windows.System.VirtualKey.Space)
        {
            var idx = SelectedIndex(PointsList);
            if (idx >= 0 && _points is not null && idx < _points.Count && _points[idx] is JsonObject p) { LoadPoint(S(p["id"])); e.Handled = true; }
        }
    }

    // ---------------------------------------------------------------- detail / source

    private void LoadPoint(string id)
    {
        SetError("");
        var res = AppServices.Points!.Show(id);
        if (res.Result is not JsonObject r || r["point"] is not JsonObject p) { SetError(Err(res)); return; }
        _point = p;
        _digest = S(p["point_digest"]);
        var st = S(r["state"]);
        DetailText.Text = "要点 " + S(p["id"]) + " v" + S(p["version"]) + "/" + S(r["current_version"]) + " · " + (st == "valid" ? "✓ VALID" : "⚠ INVALID") + " · " + S(p["title"])
            + " · labels=" + S(p["labels"]) + " · updated_at=" + S(p["updated_at"]) + " by=" + S(p["by"])
            + " · point_digest=" + _digest + " · is_current=" + S(r["is_current"])
            + "\nstatement（唯一 canonical 文本）: " + S(p["statement"]);
        if (!string.IsNullOrEmpty(EditStatementBox.Text) && EditStatementBox.Text != S(p["statement"]) && S(r["is_current"]) == "true") { /* keep user's draft */ }
        else if (S(r["is_current"]) == "true" || string.IsNullOrEmpty(EditStatementBox.Text)) EditStatementBox.Text = S(p["statement"]);
        var issues = r["issues"] as JsonArray ?? new JsonArray();
        if (issues.Count > 0)
        {
            var lines = new System.Collections.Generic.List<string>();
            foreach (var i in issues) if (i is JsonObject io) lines.Add("[" + S(io["code"]) + "] " + S(io["path"]) + " · " + S(io["message"]) + " → 修复：" + S(io["fix"]));
            SetError("来源/证据问题（要点仍可读，但不构成有效依据）：" + string.Join("\n", lines));
        }
        _sources = new JsonArray();
        SourceList.Items.Clear();
        if (p["source"] is JsonObject src)
        {
            if (src["claim_refs"] is JsonArray crs) foreach (var c in crs) { if (c is not JsonObject co) continue; _sources.Add(co.DeepClone()); SourceList.Items.Add((_sources.Count - 1) + "｜claim · ledger=" + S(co["ledger_id"]) + " · claim=" + S(co["claim_id"]) + " · evidence_sha256=" + S(co["evidence_sha256"])); }
            if (src["input_refs"] is JsonArray irs) foreach (var c in irs) { if (c is not JsonObject co) continue; _sources.Add(co.DeepClone()); SourceList.Items.Add((_sources.Count - 1) + "｜input · " + S(co["kind"]) + " · " + S(co["id"]) + " · locator=" + S(co["locator"]) + " · digest=" + S(co["digest"])); }
        }
        SourceJumpText.Text = "来源定位（选中来源后显示可跳 locator；claim 是证据层，不在本页修改）：" + (_sources.Count == 0 ? "无" : "共 " + _sources.Count + " 条");
        var vs = r["versions"] as JsonArray ?? new JsonArray();
        var vlines = new System.Collections.Generic.List<string>();
        foreach (var v in vs) if (v is JsonObject vo) vlines.Add("v" + S(vo["version"]) + (Truth(vo["is_current"]) ? "★" : "") + " · " + S(vo["point_digest"]).Substring(0, Math.Min(12, S(vo["point_digest"]).Length)) + " · " + S(vo["updated_at"]) + " by " + S(vo["by"]));
        VersionsText.Text = "版本历史（旧版本仍可读，不可无版本覆盖）：" + string.Join("；", vlines);
        HistoryText.Text = "旧版本仍可读：nf point show " + S(p["id"]) + " --version N；旧 view 的旧渲染保留在 point-view-history/" + S(p["id"]) + "/。";
        LoadUsage(S(p["id"]));
        LoadViews(S(p["id"]));
    }

    private void ShowSourceJump(int idx)
    {
        if (_sources is null || idx < 0 || idx >= _sources.Count || _sources[idx] is not JsonObject o) return;
        if (S(o["claim_id"]).Length > 0)
        {
            var lp = S(o["ledger_path"]); if (lp.Length == 0) lp = "claim-ledgers/" + S(o["ledger_id"]) + ".json";
            SourceJumpText.Text = "跳来源（claim，证据层）：" + lp + "#/claims/" + S(o["claim_id"]) + " · ledger_sha256=" + S(o["ledger_sha256"])
                + " · evidence=claim-evidence/" + S(o["evidence_sha256"]) + ".json · claim 仍是依据，要点只是表述";
        }
        else
        {
            SourceJumpText.Text = "跳来源（input）：locator=" + S(o["locator"]) + " · kind=" + S(o["kind"]) + " · id=" + S(o["id"]) + " · sha256=" + S(o["digest"]) + "（root 内相对路径，摘要不符即 invalid）";
        }
        SetStatus("已定位来源（只读）；证据失效会显示 invalid + code/fix。");
    }

    private void OnSourceSelected(object sender, SelectionChangedEventArgs e) => ShowSourceJump(SelectedIndex(SourceList));

    private void OnSourceKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter || e.Key == Windows.System.VirtualKey.Space)
        {
            ShowSourceJump(SelectedIndex(SourceList)); e.Handled = true;
        }
    }

    // ---------------------------------------------------------------- usage

    private void LoadUsage(string id)
    {
        var res = AppServices.Points!.Usage(id);
        if (res.Result is not JsonObject u || u["used_by"] is not JsonArray rows) { SetError(Err(res)); return; }
        _usageRows = rows;
        var bf = u["by_form"] as JsonObject;
        var sm = u["summary"] as JsonObject;
        UsageSummaryText.Text = "被谁引用：total=" + S(sm?["total"]) + " fresh=" + S(sm?["fresh"]) + " stale=" + S(sm?["stale"])
            + " · by_form longform=" + S(bf?["longform"]) + " card=" + S(bf?["card"]) + " qa=" + S(bf?["qa"])
            + " · point_state=" + (S(u["point_state"]) == "valid" ? "✓ VALID" : "⚠ INVALID")
            + " · usage_digest=" + S(u["usage_digest"]) + " · scope=" + S(u["scope"]);
        UsageList.Items.Clear();
        for (var i = 0; i < rows.Count; i++)
        {
            if (rows[i] is not JsonObject row) continue;
            UsageList.Items.Add(i + "｜[" + S(row["form"]) + "] " + (Truth(row["stale"]) ? "⚠ STALE（需重渲染）" : "✓ FRESH") + " · doc=" + S(row["doc"]) + " path=" + S(row["path"]) + " · view=" + S(row["view_id"]) + " · point v" + S(row["point_version"]));
        }
        if (rows.Count == 0) UsageList.Items.Add("（如实 0：没有被任何 view 引用；扫描范围见上方 scope）");
        var inv = u["invalid"] as JsonArray ?? new JsonArray();
        if (inv.Count > 0)
        {
            var msgs = new System.Collections.Generic.List<string>();
            foreach (var v in inv) if (v is JsonObject vo) msgs.Add(S(vo["path"]) + "（" + S(vo["message"]) + "）");
            SetError("无效 view 记录（不静默漏）：" + string.Join("；", msgs));
        }
    }

    private void ShowUsageJump(int idx)
    {
        if (_usageRows is null || idx < 0 || idx >= _usageRows.Count || _usageRows[idx] is not JsonObject row) return;
        UsageJumpText.Text = "跳引用（" + S(row["form"]) + " · " + (Truth(row["stale"]) ? "⚠ STALE" : "✓ FRESH") + "）：locator=" + S(row["locator"])
            + " · address=" + S(row["address"]) + " · doc=" + S(row["doc"]) + " path=" + S(row["path"]) + " · view=" + S(row["view_id"])
            + " · 所钉 point v" + S(row["point_version"]) + " digest=" + S(row["point_digest"]);
        var vres = AppServices.Points!.ViewShow(S(row["view_id"]));
        if (vres.Result is JsonObject st)
        {
            var form = S(st["form"]);
            var text = S(st["rendered_text"]);
            if (form == "longform") LongformText.Text = text;
            else if (form == "card") CardText.Text = text;
            else if (form == "qa") QaText.Text = text;
            PreviewStateText.Text = "从引用跳转到 view " + S(st["view_id"]) + "：form=" + form + " state=" + S(st["state"]) + " · 渲染=" + text + (Truth(st["stale"]) ? " · ⚠ 旧 view 仍钉 v" + S(st["point_version"]) + "，当前 point v" + S(st["current_point_version"]) + "，不得当最新" : "");
        }
        else SetError(Err(vres));
    }

    private void OnUsageSelected(object sender, SelectionChangedEventArgs e) => ShowUsageJump(SelectedIndex(UsageList));

    private void OnUsageKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter || e.Key == Windows.System.VirtualKey.Space)
        {
            ShowUsageJump(SelectedIndex(UsageList)); e.Handled = true;
        }
    }

    // ---------------------------------------------------------------- previews

    private void LoadViews(string id)
    {
        var res = AppServices.Points!.Views(id);
        if (res.Result is not JsonObject r || r["views"] is not JsonArray views) { SetError(Err(res)); return; }
        var any = false;
        var states = new System.Collections.Generic.List<string>();
        var digests = new System.Collections.Generic.List<string>();
        var byForm = new System.Collections.Generic.Dictionary<string, JsonObject>();
        foreach (var n in views) if (n is JsonObject v) byForm[S(v["form"])] = v;
        string[] forms = { "longform", "card", "qa" };
        foreach (var f in forms)
        {
            if (!byForm.TryGetValue(f, out var v))
            {
                if (f == "longform") LongformText.Text = "（未绑定 longform view：点「应用到三形态」）";
                else if (f == "card") CardText.Text = "（未绑定 card view：点「应用到三形态」）";
                else { QaQuestionText.Text = ""; QaText.Text = "（未绑定 qa view：点「应用到三形态」）"; }
                continue;
            }
            any = true;
            var st = S(v["state"]);
            var mark = st == "fresh" ? "✓ FRESH" : (st == "stale" ? "⚠ STALE" : "⚠ INVALID");
            states.Add(f + "=" + mark + "（v" + S(v["point_version"]) + "→当前 v" + S(v["current_point_version"]) + "）");
            if (st == "stale") states.Add(f + " 需 nf point render / 点「重渲染该点三形态」");
            if (f == "longform") LongformText.Text = S(v["rendered_text"]);
            else if (f == "card") CardText.Text = S(v["rendered_text"]);
            else { QaQuestionText.Text = "Q: " + S(v["view"]["question"]); QaText.Text = S(v["rendered_text"]); }
            digests.Add(f + ": view=" + S(v["view_id"]) + " · render_digest=" + S(v["render_digest"]) + " · point_digest=" + S(v["point_digest"]));
        }
        PreviewStateText.Text = any ? "三形态状态：" + string.Join(" · ", states) : "尚无 view（三个形态都只引用 point，不复制正文）。";
        PreviewDigestText.Text = string.Join("\n", digests);
    }

    private void OnApplyForms(object sender, RoutedEventArgs e)
    {
        SetError("");
        if (_point is null) { SetError("先在要点库中选择一个要点。"); return; }
        if (ConfirmCheck.IsChecked != true) { SetError("绑定三形态 view 是写入：请先勾选确认。缺省不写入。"); return; }
        var id = S(_point["id"]);
        var views = AppServices.Points!.Views(id);
        var existing = new System.Collections.Generic.HashSet<string>();
        if (views.Result is JsonObject vr && vr["views"] is JsonArray va) foreach (var v in va) if (v is JsonObject vo) existing.Add(S(vo["form"]));
        var by = (ByBox.Text ?? "").Trim();
        var forms = new[] {
            new { Form = "longform", Doc = "guide-main", Path = "body/0", Q = (string?)null },
            new { Form = "card", Doc = "card-3", Path = "cards[0].line", Q = (string?)null },
            new { Form = "qa", Doc = "faq-1", Path = "qa[0].answer", Q = (string?)"这个要点说了什么？" },
        };
        var made = 0;
        foreach (var f in forms)
        {
            if (existing.Contains(f.Form)) continue;
            var res = AppServices.Points!.ViewCreate(f.Form, id, f.Doc, f.Path, true, f.Q, by);
            if (res.Result is JsonObject r) made++; else { SetError(Err(res)); return; }
        }
        SetStatus("已绑定 " + made + " 个 view（已存在的保持不变）；三形态均引用同一点。");
        LoadPoint(id);
    }

    // ---------------------------------------------------------------- edit / rerender

    private void OnEdit(object sender, RoutedEventArgs e)
    {
        SetError("");
        if (_point is null) { SetError("先在要点库中选择一个要点。"); return; }
        if (ConfirmCheck.IsChecked != true) { SetError("编辑要点是写入：请先勾选确认。缺省不写入。"); return; }
        var id = S(_point["id"]);
        var res = AppServices.Points!.Edit(id, _digest, EditStatementBox.Text ?? "", null, null, false, true, EditNoteBox.Text, (ByBox.Text ?? "").Trim());
        if (res.Result is JsonObject r && r["point"] is JsonObject p)
        {
            if (Truth(r["already"])) { SetStatus("无变更：仍是 v" + S(p["version"]) + "（零写入）。"); return; }
            SetStatus("已保存 statement：v" + S(r["previous_version"]) + " → v" + S(p["version"]) + " · changed=" + S(r["changed"]) + " · point_digest=" + S(p["point_digest"]) + "；旧 view 现在 stale，点「重渲染该点三形态」同步。");
            EditNoteBox.Text = "";
            LoadList(SearchBox.Text);
            LoadPoint(id);
        }
        else SetError(Err(res));
    }

    private void OnRerender(object sender, RoutedEventArgs e)
    {
        SetError("");
        if (_point is null) { SetError("先在要点库中选择一个要点。"); return; }
        if (ConfirmCheck.IsChecked != true) { SetError("重渲染是写入：请先勾选确认。缺省不写入。"); return; }
        var id = S(_point["id"]);
        var res = AppServices.Points!.Render(id, true, null, null, (ByBox.Text ?? "").Trim());
        if (res.Result is JsonObject r)
        {
            SetStatus("重渲染完成：changed=" + S(r["changed"]) + " total=" + S(r["total"]) + (Truth(r["already"]) ? "（已同步，零写入）" : "") + " · point v" + S(r["point_version"]) + " digest=" + S(r["point_digest"]) + "；三形态已从同一 statement 同步。");
            LoadPoint(id);
        }
        else SetError(Err(res));
    }
}
