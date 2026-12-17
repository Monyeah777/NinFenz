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
/// V6-35 形态投影声明 Studio 页（静态面）：经 ProjectionSpecService 调同一 core op
/// projection-spec-list/show/validate/preview/apply。
/// 声明（nf-projection-spec/1）是可编辑纯数据：source_kind→form/unit/path/template/order/limit；
/// 校验错误逐条 code/path/message/fix 文字化；预览只读零写盘（placements/rendered/render_digest/graph_digest/preview_digest）；
/// 应用需勾选确认，经 V6-30 projection-create 真实生成 graph（改声明 → 新 spec_digest → 新派生 graph id，旧 graph 不重写）。
/// 键盘：列表回车加载；AccessKey；读屏：AutomationProperties.Name + LiveSetting；状态文字化不只颜色。
/// 不写死 longform/cards/qa：目标 form 来自 V6-29 注册表（含域包新 form）；不 eval 任何模板/表达式。
/// 本机 WinUI 构建/UI smoke 未实跑，方案 §10 如实登记。
/// </summary>
public sealed partial class ProjectionSpecPage : Page
{
    private bool _loading;
    private readonly System.Collections.Generic.List<string> _ids = new();

    public ProjectionSpecPage()
    {
        InitializeComponent();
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
        "[" + (r.Error?.Code ?? "NF-E") + "] " + (r.Error?.Message ?? "核心调用失败") + " · 修复：" + (r.Error?.Fix ?? "按声明 issues 的 path/fix 修；见 nf projection-spec --help");

    private void ClearErrors()
    {
        ErrorText.Text = "";
        IssueList.Items.Clear();
    }

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        base.OnNavigatedTo(e);
        RootText.Text = "数据根：" + (AppServices.ProjectionSpecs?.Root ?? "(未就绪)") +
            " · 来源：builtin spec_core_three / spec_longform_compact + <root>/projection-specs/*.json（source/path/digest 可追）";
        RefreshAll();
    }

    private void OnBack(object sender, RoutedEventArgs e)
    {
        if (Frame.CanGoBack) Frame.GoBack();
    }

    private void ShowIssues(JsonArray? issues)
    {
        IssueList.Items.Clear();
        foreach (var it in issues ?? new JsonArray())
        {
            if (it is not JsonObject o) continue;
            IssueList.Items.Add("[" + S(o["code"]) + "] path=" + S(o["path"]) + " · " + S(o["message"]) + " → 修：" + S(o["fix"]));
        }
    }

    private void ShowPlacements(JsonArray? rows)
    {
        PlacementList.Items.Clear();
        foreach (var p in rows ?? new JsonArray())
        {
            if (p is not JsonObject o) continue;
            PlacementList.Items.Add(S(o["id"]) + " · " + S(o["form"]) + "/" + S(o["unit_id"]) + " · " + S(o["path"]) +
                " → " + S(o["rendered"]) + " · render_digest=" + Short(S(o["render_digest"])) +
                " · rule=" + S(o["rule_id"]) + " · template=" + S(o["template"]));
        }
    }

    private void RefreshAll()
    {
        if (AppServices.ProjectionSpecs is null)
        {
            StatusText.Text = "投影声明服务未就绪：" + (AppServices.Error ?? "请稍后重试");
            return;
        }
        _loading = true;
        ClearErrors();
        SpecList.Items.Clear();
        _ids.Clear();
        var res = AppServices.ProjectionSpecs.SpecList();
        if (res.Result is not JsonObject list)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = "读取投影声明列表失败（见错误与修复）";
            _loading = false;
            return;
        }
        foreach (var it in (list["specs"] as JsonArray) ?? new JsonArray())
        {
            if (it is not JsonObject o) continue;
            var src = o["source"] as JsonObject;
            _ids.Add(S(o["id"]));
            SpecList.Items.Add(S(o["id"]) + "@" + S(o["version"]) + " · " + S(o["title"]) +
                " · valid=" + (o["valid"] != null && o["valid"]!.GetValue<bool>() ? "true" : "false") +
                " · rules=" + S(o["rules_count"]) + " · digest=" + Short(S(o["spec_digest"])) +
                " · source=" + S(src?["kind"]) + ":" + S(src?["path"]));
        }
        foreach (var iv in (list["invalid"] as JsonArray) ?? new JsonArray())
        {
            if (iv is not JsonObject o) continue;
            SpecList.Items.Add("INVALID " + S(o["id"]) + " [" + S(o["code"]) + "] " + S(o["message"]) + " → 修：" + S(o["fix"]));
        }
        StatusText.Text = "投影声明列表已刷新：specs=" + S(list["count"]) + " · invalid=" + S(list["invalid_count"]) + "（只读，未写盘）";
        _loading = false;
    }

    private void OnSpecKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter) OnShow(sender, new RoutedEventArgs());
    }

    private void OnSpecSelected(object sender, SelectionChangedEventArgs e)
    {
        if (_loading || SpecList.SelectedIndex < 0 || SpecList.SelectedIndex >= _ids.Count) return;
        LoadSpec(_ids[SpecList.SelectedIndex]);
    }

    private void LoadSpec(string id)
    {
        if (AppServices.ProjectionSpecs is null || string.IsNullOrWhiteSpace(id)) return;
        ClearErrors();
        var res = AppServices.ProjectionSpecs.SpecShow(id);
        if (res.Result is not JsonObject shown || shown["spec"] is not JsonObject spec)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = "加载声明 " + id + " 失败（见错误与修复）";
            return;
        }
        SpecEditor.Text = spec.ToJsonString();
        DigestText.Text = "spec_id=" + S(shown["spec_id"]) + " · spec_version=" + S(shown["spec_version"]) +
            " · spec_digest=" + S(shown["spec_digest"]) + " · declared=" + Short(S(shown["declared_spec_digest"]));
        ShowIssues(shown["issues"] as JsonArray);
        StatusText.Text = "已加载声明 " + id + "（valid=" + (shown["valid"] != null && shown["valid"]!.GetValue<bool>() ? "true" : "false") + "；只读）";
    }

    private void OnRefresh(object sender, RoutedEventArgs e) => RefreshAll();

    private void OnShow(object sender, RoutedEventArgs e)
    {
        if (SpecList.SelectedIndex < 0 || SpecList.SelectedIndex >= _ids.Count)
        {
            StatusText.Text = "先在列表选一个声明（或在声明编辑器直接编辑后点校验）";
            return;
        }
        LoadSpec(_ids[SpecList.SelectedIndex]);
    }

    private JsonObject? ReadSpec()
    {
        try
        {
            if (JsonNode.Parse(SpecEditor.Text ?? "") is JsonObject o) return o;
            ErrorText.Text = "[NF-E-002] 声明不是 JSON 对象 · 修复：nf-projection-spec/1 顶层必须是 {schema,id,version,rules,...}";
            return null;
        }
        catch (JsonException ex)
        {
            ErrorText.Text = "[NF-E-002] 声明 JSON 解析失败：" + ex.Message + " · 修复：检查 JSON 语法（UTF-8、无尾逗号）";
            return null;
        }
    }

    private JsonArray? ReadSources()
    {
        var text = (SourcesEditor.Text ?? "").Trim();
        if (text.Length == 0) return null;
        try
        {
            var node = JsonNode.Parse(text);
            if (node is JsonArray arr) return arr;
            if (node is JsonObject o)
            {
                if (o["sources"] is JsonArray inner) return inner;
                if (o["kind"] is not null && o["ref"] is not null) return new JsonArray(o.DeepClone());
            }
            ErrorText.Text = "[NF-E-003] sources 需是数组或 {sources:[...]} 或 {kind,ref} · 修复：按 CLI.md V6-35 的 sources 形状给";
            return null;
        }
        catch (JsonException ex)
        {
            ErrorText.Text = "[NF-E-002] sources JSON 解析失败：" + ex.Message + " · 修复：检查 JSON 语法";
            return null;
        }
    }

    private string SourceGraph() => (SourceGraphBox.Text ?? "").Trim();

    private void OnValidate(object sender, RoutedEventArgs e)
    {
        if (AppServices.ProjectionSpecs is null) return;
        ClearErrors();
        PlacementList.Items.Clear();
        var spec = ReadSpec();
        if (spec is null) return;
        var res = AppServices.ProjectionSpecs.SpecValidate(spec);
        if (res.Result is not JsonObject v)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = "校验调用失败（见错误与修复）";
            return;
        }
        var ok = v["valid"] != null && v["valid"]!.GetValue<bool>();
        ShowIssues(v["issues"] as JsonArray);
        DigestText.Text = "spec_id=" + S(v["spec_id"]) + " · spec_version=" + S(v["spec_version"]) +
            " · spec_digest=" + S(v["spec_digest"]) + " · declared=" + Short(S(v["declared_spec_digest"])) +
            " · rules=" + S(v["rules_count"]) + " · index_base=" + S(v["index_base"]);
        StatusText.Text = ok ? "声明合法（未写盘）" : "声明不合法：issues=" + S(v["error_count"]) + "（未写盘，见问题列表）";
    }

    private void OnPreview(object sender, RoutedEventArgs e)
    {
        if (AppServices.ProjectionSpecs is null) return;
        ClearErrors();
        PlacementList.Items.Clear();
        var spec = ReadSpec();
        if (spec is null) return;
        var sources = ReadSources();
        if (ErrorText.Text.Length > 0) return;
        var res = AppServices.ProjectionSpecs.SpecPreview(spec, sources, SourceGraph());
        if (res.Result is not JsonObject p)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = "预览调用失败（见错误与修复）";
            return;
        }
        var ok = p["valid"] != null && p["valid"]!.GetValue<bool>();
        ShowIssues(p["issues"] as JsonArray);
        ShowPlacements(p["placements"] as JsonArray);
        DigestText.Text = "spec_digest=" + S(p["spec_digest"]) + " · graph_id=" + S(p["graph_id"]) +
            " · graph_digest=" + S(p["graph_digest"]) + " · preview_digest=" + S(p["preview_digest"]) +
            " · placements=" + S(p["placement_count"]) + " · writes=" + S(p["writes"]);
        StatusText.Text = ok ? "预览通过：将生成 " + S(p["placement_count"]) + " 个放置（只读零写盘；确认后点应用）"
            : "预览不通过：issues=" + S(p["error_count"]) + "（只读零写盘；见问题列表）";
    }

    private void OnApply(object sender, RoutedEventArgs e)
    {
        if (AppServices.ProjectionSpecs is null) return;
        ClearErrors();
        if (ConfirmCheck.IsChecked != true)
        {
            StatusText.Text = "需先勾选「我确认应用声明」再点应用：未确认零写入";
            return;
        }
        var spec = ReadSpec();
        if (spec is null) return;
        var sources = ReadSources();
        if (ErrorText.Text.Length > 0) return;
        var res = AppServices.ProjectionSpecs.SpecApply(spec, true, sources, SourceGraph());
        if (res.Result is not JsonObject a)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = "应用失败（零写入；见错误与修复）";
            return;
        }
        ShowIssues(null);
        var graph = a["graph"] as JsonObject;
        ShowPlacements(graph?["placements"] as JsonArray);
        var already = a["already"] != null && a["already"]!.GetValue<bool>();
        DigestText.Text = "graph_id=" + S(a["graph_id"]) + " · projection_digest=" + S(a["projection_digest"]) +
            " · graph_digest=" + S(a["graph_digest"]) + " · preview_digest=" + S(a["preview_digest"]) +
            " · spec_digest=" + S(a["spec_digest"]) + " · path=" + S(a["path"]);
        StatusText.Text = already ? "已存在同内容 graph（幂等，未重写）：" + S(a["graph_id"])
            : "已应用：生成 graph " + S(a["graph_id"]) + " · placements=" + S(a["placement_count"]) + "（旧 graph 不重写）";
    }
}
