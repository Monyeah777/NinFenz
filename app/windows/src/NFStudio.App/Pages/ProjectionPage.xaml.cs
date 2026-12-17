using System.Text.Json.Nodes;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;
using NFStudio.CoreClient;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-30 同源多形投影 Studio 页：projection-list/show/history/impact 只读；projection-reproject/tweak/reset 写（需勾选确认）。
/// 左：来源图 sources（point_unit/computed_number/quantity typed ref + recorded/current digest + link）；中：三形态 placements
/// （form/unit_id/path/source_id/source_digest/render_digest/rendered/tweak/state）；影响面列表逐条 form/path/old→new digest，
/// 选中时高亮并可跳对应 placement。全部经 ProjectionService 调同一 core op（与 CLI/MCP 同 projection_digest/impact_digest）。
/// 键盘：列表回车加载/跳转；按钮 AccessKey；读屏：AutomationProperties.Name + LiveSetting；状态文字化不只颜色。
/// 调用链：ProjectionService（projection-show / projection-impact / projection-reproject / projection-tweak / projection-reset 等核心 op）。
/// 本机 WinUI 构建/UI smoke 未实跑时在方案 §10 如实登记。
/// </summary>
public sealed partial class ProjectionPage : Page
{
    private string _graphId = "";
    private string _currentDigest = "";
    private readonly List<string> _placementIds = new();
    private string _selectedPlacement = "";

    public ProjectionPage()
    {
        InitializeComponent();
        EmphasisBox.Items.Add("(无)");
        EmphasisBox.Items.Add("strong");
        EmphasisBox.Items.Add("em");
        EmphasisBox.SelectedIndex = 0;
    }

    private static string S(JsonNode? n)
    {
        if (n is null) return "";
        try { return n.GetValue<string>() ?? ""; } catch { return n.ToJsonString(); }
    }

    private static string Short(string? v)
    {
        var s = v ?? "";
        return s.Length > 16 ? s.Substring(0, 16) + "…" : s;
    }

    private static string Err(CoreResponse r) =>
        "[" + (r.Error?.Code ?? "NF-E") + "] " + (r.Error?.Message ?? "核心调用失败") + " · 修复：" + (r.Error?.Fix ?? "检查 projection graph 输入");

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        base.OnNavigatedTo(e);
        RootText.Text = "数据根：" + (AppServices.Projections?.Root ?? "(未就绪)") +
            " · 来源本体：<root>/point-units、<root>/computed-numbers（只读引用不复制）；投影：<root>/projections、<root>/projection-history";
        RefreshList();
    }

    private void OnBack(object sender, RoutedEventArgs e)
    {
        if (Frame.CanGoBack) Frame.GoBack();
    }

    private void RefreshList()
    {
        if (AppServices.Projections is null)
        {
            StatusText.Text = "投影服务未就绪：" + (AppServices.Error ?? "请稍后重试");
            return;
        }
        ProjectionList.Items.Clear();
        var res = AppServices.Projections.List();
        if (res.Result is not JsonObject list)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = "读取 projection 列表失败";
            return;
        }
        foreach (var it in (list["projections"] as JsonArray) ?? new JsonArray())
        {
            if (it is not JsonObject o) continue;
            var id = S(o["id"]);
            ProjectionList.Items.Add(id + " · " + S(o["title"]) + " · state=" + S(o["state"]) +
                " · affected=" + S(o["affected"]) + " · fresh=" + S(o["fresh"]) +
                " · placements=" + S(o["placement_count"]) + " · digest=" + Short(S(o["projection_digest"])));
        }
        StatusText.Text = "投影图数：" + S(list["count"]) + "（只读列表；选择后点「加载投影」或回车）";
    }

    private void OnRefresh(object sender, RoutedEventArgs e) { RefreshList(); }

    private string IdFromSelection()
    {
        if (!string.IsNullOrWhiteSpace(IdBox.Text)) return IdBox.Text.Trim();
        var line = (ProjectionList.SelectedItem?.ToString() ?? "").Trim();
        if (line.Length == 0) return "";
        return line.Split(' ')[0];
    }

    private void OnProjectionSelected(object sender, SelectionChangedEventArgs e)
    {
        var id = IdFromSelection();
        if (id.Length > 0) IdBox.Text = id;
    }

    private void OnProjectionKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter) LoadProjection();
    }

    private void OnLoad(object sender, RoutedEventArgs e) => LoadProjection();

    private void OnImpact(object sender, RoutedEventArgs e) => LoadImpact();

    private void LoadProjection()
    {
        if (AppServices.Projections is null) return;
        var id = IdFromSelection();
        if (id.Length == 0) { StatusText.Text = "请选择或输入 projection graph id"; return; }
        var res = AppServices.Projections.Show(id);
        if (res.Result is not JsonObject sh)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = "加载投影失败";
            return;
        }
        ErrorText.Text = "";
        _graphId = id;
        _currentDigest = S(sh["projection_digest"]);
        IdBox.Text = id;
        SourceList.Items.Clear();
        PlacementList.Items.Clear();
        _placementIds.Clear();
        foreach (var s in (sh["sources"] as JsonArray) ?? new JsonArray())
        {
            if (s is not JsonObject o) continue;
            SourceList.Items.Add(S(o["id"]) + " · " + S(o["kind"]) + " · ref=" + S(o["ref"]) +
                " · recorded=" + Short(S(o["recorded_digest"])) + " · current=" + Short(S(o["current_digest"])) +
                " · state=" + S(o["state"]) + " · link=" + S(((o["link"] as JsonObject)?["path"])));
        }
        foreach (var p in (sh["placements"] as JsonArray) ?? new JsonArray())
        {
            if (p is not JsonObject o) continue;
            var pid = S(o["id"]);
            var state = S(o["state"]);
            _placementIds.Add(pid);
            var tag = state == "affected" ? "[AFFECTED]" : (state == "fresh" ? "[fresh]" : "[" + state + "]");
            PlacementList.Items.Add(tag + " " + pid + " · form=" + S(o["form"]) + " · unit=" + S(o["unit_id"]) +
                " · path=" + S(o["path"]) + " · src=" + S(o["source_id"]) + " · digest=" + Short(S(o["source_digest"])) +
                " · tweaked=" + (o["tweak"] is JsonObject ? "true" : "false") + " · render=" + Short(S(o["render_digest"])));
        }
        ProjectionDigestText.Text = "projection_digest=" + _currentDigest + " · state=" + S(sh["state"]) +
            " · fresh=" + S(sh["fresh"]) + " · affected=" + S(sh["affected"]) +
            (sh["historical"]?.GetValue<bool>() == true ? " · historical snapshot" : "");
        var issues = sh["issues"] as JsonArray;
        if (issues is not null && issues.Count > 0)
            ErrorText.Text = string.Join("\n", issues.Select(i => "[" + S(i?["code"]) + "] " + S(i?["path"]) + " " + S(i?["message"]) + " → 修复：" + S(i?["fix"])));
        StatusText.Text = "已加载投影 " + id + "（" + _placementIds.Count + " placements；受影响行有 [AFFECTED] 文字标记）";
        LoadImpact();
    }

    private void LoadImpact()
    {
        if (AppServices.Projections is null) return;
        var id = IdFromSelection();
        if (id.Length == 0) return;
        var res = AppServices.Projections.Impact(id);
        ImpactList.Items.Clear();
        if (res.Result is not JsonObject imp)
        {
            ErrorText.Text = Err(res);
            return;
        }
        foreach (var a in (imp["affected"] as JsonArray) ?? new JsonArray())
        {
            if (a is not JsonObject o) continue;
            ImpactList.Items.Add(S(o["placement_id"]) + " · form=" + S(o["form"]) + " · unit=" + S(o["unit_id"]) +
                " · path=" + S(o["path"]) + " · source=" + S(o["source_id"]) + " · tweaked=" + (o["tweaked"]?.GetValue<bool>() == true ? "true" : "false") +
                " · old=" + Short(S(o["old_digest"])) + " → new=" + Short(S(o["new_digest"])) +
                " · old_render=" + Short(S(o["old_render_digest"])) + " → new_render=" + Short(S(o["new_render_digest"])));
        }
        var sm = imp["summary"] as JsonObject;
        var cs = imp["changed_sources"] as JsonArray;
        var changed = cs is null ? "" : string.Join(", ", cs.Select(c => S(c?["id"]) + ":" + Short(S(c?["old_digest"])) + "→" + Short(S(c?["new_digest"]))));
        StatusText.Text = "影响面：affected=" + S(sm?["affected"]) + " · fresh=" + S(sm?["fresh"]) + " · tweaked_affected=" + S(sm?["tweaked_affected"]) +
            " · changed_sources=[" + changed + "] · impact_digest=" + Short(S(imp["impact_digest"])) + (imp["complete"]?.GetValue<bool>() == false ? " · INCOMPLETE（有坏 source，见 issues）" : "");
        var issues = imp["issues"] as JsonArray;
        if (issues is not null && issues.Count > 0)
            ErrorText.Text = string.Join("\n", issues.Select(i => "[" + S(i?["code"]) + "] " + S(i?["path"]) + " " + S(i?["message"]) + " → 修复：" + S(i?["fix"])));
    }

    private void OnImpactSelected(object sender, SelectionChangedEventArgs e) => JumpToSelectedImpact();

    private void JumpToSelectedImpact()
    {
        var line = ImpactList.SelectedItem?.ToString() ?? "";
        if (line.Length == 0) return;
        var pid = line.Split(' ')[0];
        _selectedPlacement = pid;
        var idx = _placementIds.IndexOf(pid);
        if (idx >= 0 && idx < PlacementList.Items.Count) PlacementList.SelectedIndex = idx;
        PlacementDetailText.Text = "跳转到 placement " + pid + " · " + line;
    }

    private void OnImpactKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter) JumpToSelectedImpact();
    }

    private void OnPlacementSelected(object sender, SelectionChangedEventArgs e) => ShowSelectedPlacement();

    private void ShowSelectedPlacement()
    {
        var i = PlacementList.SelectedIndex;
        if (i < 0 || i >= _placementIds.Count) return;
        _selectedPlacement = _placementIds[i];
        if (AppServices.Projections is null || _graphId.Length == 0) return;
        var res = AppServices.Projections.Show(_graphId);
        if (res.Result is not JsonObject sh) return;
        foreach (var p in (sh["placements"] as JsonArray) ?? new JsonArray())
        {
            if (p is not JsonObject o || S(o["id"]) != _selectedPlacement) continue;
            PlacementDetailText.Text = "placement " + _selectedPlacement + " · state=" + S(o["state"]) +
                " · rendered: " + S(o["rendered"]) + " · render_digest=" + S(o["render_digest"]) +
                " · source_id=" + S(o["source_id"]) + " · source_version=" + S(o["source_version"]) + " · source_digest=" + S(o["source_digest"]) +
                " · tweak=" + (o["tweak"] is JsonObject t ? t.ToJsonString() : "null") + " · tweak_digest=" + S(o["tweak_digest"]);
            return;
        }
    }

    private void OnPlacementKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter) ShowSelectedPlacement();
    }

    private JsonObject BuildTweak()
    {
        var t = new JsonObject();
        if (!string.IsNullOrWhiteSpace(PrefixBox.Text)) t["prefix"] = PrefixBox.Text;
        if (!string.IsNullOrWhiteSpace(SuffixBox.Text)) t["suffix"] = SuffixBox.Text;
        if (!string.IsNullOrWhiteSpace(LabelBox.Text)) t["label"] = LabelBox.Text;
        var em = EmphasisBox.SelectedIndex == 1 ? "strong" : (EmphasisBox.SelectedIndex == 2 ? "em" : "");
        if (em.Length > 0) t["emphasis"] = em;
        return t;
    }

    private bool EnsureWritable()
    {
        if (AppServices.Projections is null) return false;
        if (_graphId.Length == 0) { StatusText.Text = "请先加载投影"; return false; }
        if (ConfirmBox.IsChecked != true) { StatusText.Text = "写操作需先勾选「确认写入」（零副作用）"; return false; }
        if (_selectedPlacement.Length == 0) { StatusText.Text = "请先在 placements 列表选一个 placement"; return false; }
        return true;
    }

    private void OnTweak(object sender, RoutedEventArgs e)
    {
        if (!EnsureWritable()) return;
        var t = BuildTweak();
        if (t.Count == 0) { StatusText.Text = "tweak 至少填 prefix/suffix/label/emphasis 之一"; return; }
        var res = AppServices.Projections!.Tweak(_graphId, _selectedPlacement, t, true, _currentDigest);
        HandleWrite(res, "已本地微调 " + _selectedPlacement + "（来源链保留）");
    }

    private void OnReset(object sender, RoutedEventArgs e)
    {
        if (!EnsureWritable()) return;
        var res = AppServices.Projections!.Reset(_graphId, _selectedPlacement, true, _currentDigest);
        HandleWrite(res, "已还原 " + _selectedPlacement + " 到 canonical source（来源链不变）");
    }

    private void OnReproject(object sender, RoutedEventArgs e)
    {
        if (AppServices.Projections is null) return;
        if (_graphId.Length == 0) { StatusText.Text = "请先加载投影"; return; }
        if (ConfirmBox.IsChecked != true) { StatusText.Text = "重投影需要先勾选「确认写入」（零副作用）"; return; }
        var res = AppServices.Projections.Reproject(_graphId, true, _currentDigest);
        HandleWrite(res, "已重投影 affected placements（fresh 字节不变；旧 projection 快照保留）");
    }

    private void HandleWrite(CoreResponse res, string okMessage)
    {
        if (res.Result is not JsonObject op)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = "写操作失败（未写入/按核心错误零写入）";
            return;
        }
        ErrorText.Text = "";
        var changed = (op["changed"] as JsonArray)?.Count ?? 0;
        StatusText.Text = okMessage + " · changed=" + changed + " · untouched=" + S(op["untouched"]) +
            " · projection_digest=" + Short(S(op["projection_digest"])) + (op["already"]?.GetValue<bool>() == true ? " · already（幂等，未写盘）" : "");
        RefreshList();
        LoadProjection();
    }
}
