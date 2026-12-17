using System.Text.Json.Nodes;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;
using NFStudio.CoreClient;
using Windows.ApplicationModel.DataTransfer;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-19 引用影响面（谁在用）Studio 页：target → 只读 nf-reference-impact/1（数量/受影响列表/按类型筛选/
/// 每处位置 path+via+relation+证据/coverage/unresolved）→ locate 跳转对象/字段/块 → 显式确认保存 → verify 复核 digest/stale。
/// 金额/计数字段全部文字+数字（不只颜色）；所有控件 AutomationProperties.Name、键盘可达；状态 LiveSetting 可读屏。
/// 与 CLI/MCP 同一核心 op、同一 report_digest。UI smoke/WinUI 构建实跑与否如实登记方案 §10。
/// </summary>
public sealed partial class ReferenceImpactPage : Page
{
    private JsonObject? _report;
    private readonly List<JsonObject> _affected = new();
    private readonly List<JsonObject> _locs = new();

    public ReferenceImpactPage()
    {
        InitializeComponent();
    }

    private static string S(JsonNode? n)
    {
        if (n is null) return "";
        try { return n.GetValue<string>() ?? ""; } catch { return n.ToJsonString(); }
    }

    private static int I(JsonNode? n)
    {
        try { return n?.GetValue<int>() ?? 0; } catch { return 0; }
    }

    private static string Err(CoreResponse r) =>
        (r.Error?.Code ?? "") + " · " + (r.Error?.Message ?? "") + " · 修复指引：" + (r.Error?.Fix ?? "");

    private static string ShortDigest(string v) => v.Length > 16 ? v.Substring(0, 16) + "…" : v;

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        base.OnNavigatedTo(e);
        RootText.Text = "数据根：" + (AppServices.ReferenceImpacts?.Root ?? "(未就绪)") +
            " · scope=data_root（live 扫描，不写缓存；旧 reuse-impact 内容块图保留，不混入本计数）";
        LinksText.Text = "交叉入口：V6-07 地址 nf://order/<id>@<rev> 可开 OrderDetailPage；V6-18 migration、V6-16 lock、V6-14 workbench selection、V6-17 domain_pack 生成物、V6-03 provenance 的引用字段都计入。未扫 kind 见 coverage；unresolved 不是无影响。";
        if (AppServices.ReferenceImpacts is null)
        {
            StatusText.Text = "引用影响面服务未就绪：" + (AppServices.Error ?? "请稍后重试");
            return;
        }
        if (e.Parameter is string p && p.Length > 0)
        {
            var idx = p.IndexOf(":");
            if (idx > 0)
            {
                SelectKind(p.Substring(0, idx));
                TargetIdBox.Text = p.Substring(idx + 1);
            }
        }
        StatusText.Text = "填目标后点「谁在用」；只读查询不写任何对象。constraint 跨 spec 同名需填 scope。";
    }

    private void SelectKind(string kind)
    {
        for (var i = 0; i < TargetKindBox.Items.Count; i++)
        {
            if (TargetKindBox.Items[i] is ComboBoxItem c && (c.Content?.ToString() ?? "") == kind)
            {
                TargetKindBox.SelectedIndex = i;
                return;
            }
        }
    }

    private string Kind() => (TargetKindBox.SelectedItem as ComboBoxItem)?.Content?.ToString() ?? "module";

    private void OnBack(object sender, RoutedEventArgs e)
    {
        if (Frame.CanGoBack) Frame.GoBack();
    }

    private void OnLookup(object sender, RoutedEventArgs e)
    {
        ErrorText.Text = "";
        var svc = AppServices.ReferenceImpacts;
        if (svc is null) { ErrorText.Text = "引用影响面服务未就绪"; return; }
        var res = svc.WhoUses(Kind(), TargetIdBox.Text, VersionBox.Text, DigestBox.Text, ScopeBox.Text);
        if (res.Result is not JsonObject rep)
        {
            ErrorText.Text = Err(res);
            StatusText.Text = "查询失败：" + Err(res);
            return;
        }
        ApplyReport(rep);
        var t = rep["target"] as JsonObject;
        StatusText.Text = "查询完成（只读）：" + S(t?["kind"]) + ":" + S(t?["id"]) + " · report_digest=" + S(rep["report_digest"]);
    }

    private void ApplyReport(JsonObject rep)
    {
        _report = rep;
        var sm = rep["summary"] as JsonObject ?? new JsonObject();
        var by = sm["by_kind"] as JsonObject ?? new JsonObject();
        var parts = new List<string>();
        foreach (var kv in by) parts.Add(kv.Key + "=" + S(kv.Value));
        SummaryText.Text = "受影响对象 " + S(sm["affected_objects"]) + " · 位置 " + S(sm["locations"]) +
            " · unresolved " + S(sm["unresolved"]) + " · possible_missing " + S(sm["possible_missing"]) +
            " · 按类型：" + (parts.Count == 0 ? "（无）" : string.Join(" ", parts));
        DigestText.Text = "report_digest=" + S(rep["report_digest"]) + " · index_digest=" + S((rep["index"] as JsonObject)?["index_digest"]) +
            " · files=" + S((rep["index"] as JsonObject)?["files_scanned"]) + " objects=" + S((rep["index"] as JsonObject)?["objects_scanned"]) +
            " edges=" + S((rep["index"] as JsonObject)?["edges_scanned"]);
        var cov = rep["coverage"] as JsonObject ?? new JsonObject();
        var sk = cov["scanned_by_kind"] as JsonObject ?? new JsonObject();
        var skParts = new List<string>();
        foreach (var kv in sk) skParts.Add(kv.Key + ":" + S(kv.Value));
        var notScanned = new List<string>();
        if (cov["not_scanned_kinds"] is JsonArray ns) foreach (var n in ns) notScanned.Add(S(n));
        var fail = cov["failures"] as JsonArray ?? new JsonArray();
        var uns = cov["unsupported_shapes"] as JsonArray ?? new JsonArray();
        CoverageText.Text = "scope=" + S(cov["scope"]) + " · complete=" + S(cov["complete"]) + " · 已扫：" + string.Join(" ", skParts) +
            " · 未扫：" + string.Join(",", notScanned) + " · failures=" + fail.Count + " · unsupported_shapes=" + uns.Count +
            " · warnings=" + ((cov["warnings"] as JsonArray)?.Count ?? 0);
        UnresolvedList.Items.Clear();
        foreach (var u in rep["unresolved"] as JsonArray ?? new JsonArray())
        {
            if (u is not JsonObject uo) continue;
            UnresolvedList.Items.Add("? " + S(uo["source_kind"]) + ":" + S(uo["source_id"]) + " path=" + S(uo["path"]) +
                " reason=" + S(uo["reason"]) + " possible_missing=" + S(uo["possible_missing"]) +
                " raw=" + ShortDigest(S(uo["raw"])) + " · fix=" + S(uo["fix"]));
        }
        RebuildAffected();
        LocationsList.Items.Clear();
        _locs.Clear();
        LocatorBox.Text = "";
        JumpDetailText.Text = "";
    }

    private void RebuildAffected()
    {
        if (AffectedList is null) return;
        AffectedList.Items.Clear();
        _affected.Clear();
        LocationsList.Items.Clear();
        _locs.Clear();
        if (_report is null) return;
        var kindFilter = (KindFilterBox.Text ?? "").Trim();
        var transOnly = TransitiveOnlyCheck.IsChecked == true;
        var all = _report["affected"] as JsonArray ?? new JsonArray();
        foreach (var a in all)
        {
            if (a is not JsonObject ao) continue;
            if (kindFilter.Length > 0 && S(ao["kind"]) != kindFilter) continue;
            var locs = ao["locations"] as JsonArray ?? new JsonArray();
            var trans = false;
            foreach (var l in locs) if (l is JsonObject lo && S(lo["relation"]) == "transitive") { trans = true; break; }
            if (transOnly && !trans) continue;
            _affected.Add(ao);
            var rev = ao["revision"] is null ? "" : "@r" + S(ao["revision"]);
            AffectedList.Items.Add("[" + S(ao["kind"]) + "] " + S(ao["id"]) + rev + " · state=" + (S(ao["state"]).Length == 0 ? "-" : S(ao["state"])) +
                " · " + S(ao["locations_count"]) + " 处 · " + (trans ? "含转导(transitive)" : "直接(direct)") +
                " · " + (S(ao["address"]).Length > 0 ? S(ao["address"]) : S(ao["locator"])));
        }
        FilterCountText.Text = "显示 " + _affected.Count + " / 总 " + all.Count + " 个受影响对象";
    }

    private void OnFilterTextChanged(object sender, TextChangedEventArgs e) => RebuildAffected();

    private void OnFilterChanged(object sender, RoutedEventArgs e) => RebuildAffected();

    private void OnAffectedSelected(object sender, SelectionChangedEventArgs e)
    {
        LocationsList.Items.Clear();
        _locs.Clear();
        LocatorBox.Text = "";
        JumpDetailText.Text = "";
        var i = AffectedList.SelectedIndex;
        if (i < 0 || i >= _affected.Count) return;
        var ao = _affected[i];
        foreach (var l in ao["locations"] as JsonArray ?? new JsonArray())
        {
            if (l is not JsonObject lo) continue;
            _locs.Add(lo);
            var th = lo["through"] as JsonObject;
            LocationsList.Items.Add(S(lo["path"]) + " · via=" + S(lo["via"]) + " · relation=" + S(lo["relation"]) +
                (th is null ? "" : " · through=" + S(th["kind"]) + ":" + S(th["id"])) +
                " · pointer=" + S(lo["json_pointer"]) + " · locator=" + S(lo["locator"]));
        }
        JumpDetailText.Text = "已选受影响对象 " + S(ao["kind"]) + ":" + S(ao["id"]) + "；位置 " + _locs.Count + " 处。选一个位置后点「跳转到受影响对象 / 字段」。";
    }

    private void OnAffectedKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter && AffectedList.SelectedIndex >= 0)
        {
            LocationsList.Focus(FocusState.Programmatic);
            if (LocationsList.Items.Count > 0) LocationsList.SelectedIndex = 0;
        }
    }

    private void OnLocationSelected(object sender, SelectionChangedEventArgs e)
    {
        var i = LocationsList.SelectedIndex;
        if (i < 0 || i >= _locs.Count) return;
        var lo = _locs[i];
        LocatorBox.Text = S(lo["locator"]);
        JumpDetailText.Text = "path=" + S(lo["path"]) + " · via=" + S(lo["via"]) + " · relation=" + S(lo["relation"]) +
            " · value=" + S(lo["value"]) + " · source_digest=" + ShortDigest(S(lo["source_digest"])) +
            " · evidence_digest=" + ShortDigest(S(lo["evidence_digest"])) + "；可点「跳转」或「复制 locator」。";
    }

    private void OnLocationKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter) OnJump(sender, new RoutedEventArgs());
    }

    private void OnJump(object sender, RoutedEventArgs e)
    {
        ErrorText.Text = "";
        var svc = AppServices.ReferenceImpacts;
        if (svc is null) { ErrorText.Text = "引用影响面服务未就绪"; return; }
        var locator = (LocatorBox.Text ?? "").Trim();
        if (locator.Length == 0) { JumpDetailText.Text = "先选一个引用位置（LocationsList）再跳转。"; return; }
        var res = svc.Locate(locator);
        if (res.Result is not JsonObject lr) { ErrorText.Text = Err(res); JumpDetailText.Text = "定位失败：" + Err(res); return; }
        if (S(lr["ok"]) == "True" || S(lr["ok"]) == "true")
        {
            JumpDetailText.Text = "已定位 " + S(lr["source_kind"]) + ":" + S(lr["source_id"]) + " · " + S(lr["file"]) +
                " · pointer=" + S(lr["json_pointer"]) + " · value_digest=" + S(lr["value_digest"]) +
                " · address=" + (S(lr["address"]).Length == 0 ? "(path_fallback)" : S(lr["address"])) +
                " · value=" + S(lr["value"]);
            var src = _affected.Count > 0 && AffectedList.SelectedIndex >= 0 ? _affected[AffectedList.SelectedIndex] : null;
            var kind = S(lr["source_kind"]);
            var root = svc.Root;
            if (kind == "order" && src is not null)
            {
                var path = Path.Combine(root, S(src["source_file"]).Replace("/", Path.DirectorySeparatorChar.ToString()));
                if (File.Exists(path)) { StatusText.Text = "打开受影响生产单（字段位置见上方 pointer）：" + path; Frame?.Navigate(typeof(OrderDetailPage), path); }
                else JumpDetailText.Text += " · 源文件不在盘：" + path;
            }
            else if (kind == "document")
            {
                var addr = S(lr["address"]);
                JumpDetailText.Text += " · 文档块/字段已按 locator 校验；V6-07 地址 " + (addr.Length == 0 ? "(无，path_fallback)" : addr) + " 可在 IADE 文档页打开。";
            }
            else JumpDetailText.Text += " · 该源 kind 无 V6-07 顶层地址，用 path_fallback 文件+JSON Pointer 定位（上方已校验）。";
        }
        else
        {
            var issues = lr["issues"] as JsonArray ?? new JsonArray();
            var first = issues.Count > 0 ? issues[0] as JsonObject : null;
            JumpDetailText.Text = "定位失败（" + S(first?["code"]) + "）：" + S(first?["message"]) + " · 修复：" + S(first?["fix"]);
        }
    }

    private void OnCopyLocator(object sender, RoutedEventArgs e)
    {
        var loc = LocatorBox.Text ?? "";
        if (loc.Length == 0) { StatusText.Text = "没有可复制的 locator：先选位置。"; return; }
        try
        {
            var dp = new DataPackage();
            dp.SetText(loc);
            Clipboard.SetContent(dp);
            StatusText.Text = "已复制 locator：" + loc;
        }
        catch (Exception ex)
        {
            StatusText.Text = "复制失败（可手动选中 LocatorBox 文本复制）：" + ex.Message;
        }
    }

    private void OnSave(object sender, RoutedEventArgs e)
    {
        ErrorText.Text = "";
        var svc = AppServices.ReferenceImpacts;
        if (svc is null) { ErrorText.Text = "引用影响面服务未就绪"; return; }
        if (SaveConfirmCheck.IsChecked != true)
        {
            ErrorText.Text = "NF-REF-006 · 保存报告需先勾选确认（写盘 op；不修改任何源对象）。";
            SaveResultText.Text = "未保存：缺显式确认，零写盘。";
            return;
        }
        var res = svc.Save(Kind(), TargetIdBox.Text, VersionBox.Text, DigestBox.Text, ScopeBox.Text, true, OutPathBox.Text);
        if (res.Result is not JsonObject sv) { ErrorText.Text = Err(res); SaveResultText.Text = "保存失败：" + Err(res); return; }
        ReportIdBox.Text = S(sv["report_id"]);
        var saved = sv["saved"] as JsonObject;
        SaveResultText.Text = "已保存 " + S(sv["report_id"]) + " → " + S(saved?["path"]) + " · " + S(saved?["bytes"]) +
            " bytes · sha256=" + ShortDigest(S(saved?["sha256"])) + " · already_saved=" + S(sv["already_saved"]) +
            " · report_digest=" + S(sv["report_digest"]);
        StatusText.Text = "保存完成；可点「复核报告」确认 digest 与是否 fresh。";
    }

    private void OnVerify(object sender, RoutedEventArgs e)
    {
        ErrorText.Text = "";
        var svc = AppServices.ReferenceImpacts;
        if (svc is null) { ErrorText.Text = "引用影响面服务未就绪"; return; }
        var rid = (ReportIdBox.Text ?? "").Trim();
        if (rid.Length == 0) { VerifyResultText.Text = "先填已保存的 report_id（ref_<16hex>，保存后自动填入）。"; return; }
        var res = svc.Verify(rid);
        if (res.Result is not JsonObject v) { ErrorText.Text = Err(res); VerifyResultText.Text = "复核失败：" + Err(res); return; }
        var lines = new List<string>
        {
            "verdict=" + S(v["verdict"]) + " · ok=" + S(v["ok"]) + " · digest_match=" + S(v["digest_match"]) +
                " · stale=" + S(v["stale"]),
            "report_digest=" + S(v["report_digest"]) + " · computed=" + S(v["computed_report_digest"]),
            "index_digest saved=" + S(v["saved_index_digest"]) + " · current=" + S(v["current_index_digest"]),
        };
        foreach (var it in v["issues"] as JsonArray ?? new JsonArray())
        {
            if (it is JsonObject io) lines.Add("! " + S(io["code"]) + " " + S(io["path"]) + ": " + S(io["message"]) + " · fix=" + S(io["fix"]));
        }
        VerifyResultText.Text = string.Join("\n", lines);
        if (v["current"] is JsonObject cur && S(cur["schema"]) == "nf-reference-impact/1")
        {
            var curSm = cur["summary"] as JsonObject;
            VerifyResultText.Text += "\n当前重算：affected_objects=" + S(curSm?["affected_objects"]) + " · report_digest=" + S(cur["report_digest"]);
            if (S(v["stale"]) == "True" || S(v["stale"]) == "true")
            {
                ApplyReport(cur);
                StatusText.Text = "旧报告 stale：已用当前重算结果刷新列表（旧报告仍保留在盘，不再当作当前结论）。";
            }
        }
    }
}
