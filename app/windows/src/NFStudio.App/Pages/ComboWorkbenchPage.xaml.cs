using System.Text;
using System.Text.Json.Nodes;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;
using NFStudio.CoreClient;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-14 组合工作台页面：可搜索多选 packs/modules/assets → 四块（并集/去重/用量/缺口）→
/// 命名保存 / 重开 / 再编辑（expected_revision）→ 物化预览/确认 → 直接建生产单 draft。
/// 所有状态既显示文字也显示数字（不只颜色）；控件都有 AutomationProperties.Name，可纯键盘操作。
/// UI smoke / 读屏未跑时在方案 §10 如实登记。
/// </summary>
public sealed partial class ComboWorkbenchPage : Page
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private JsonObject? _catalog;
    private JsonObject? _doc;
    private string _id = "";
    private string _lastOrderId = "";
    private bool _suppress;
    private readonly HashSet<string> _selPacks = new();
    private readonly HashSet<string> _selModules = new();
    private readonly HashSet<string> _selAssets = new();
    private readonly List<string> _wbIds = new();
    private readonly List<string> _visPacks = new();
    private readonly List<string> _visModules = new();
    private readonly List<string> _visAssets = new();
    private JsonObject? _compat;
    private string _compatFilter = "";
    private readonly List<JsonObject> _compatFindings = new();
    private readonly List<string> _compatIds = new();

    public ComboWorkbenchPage()
    {
        InitializeComponent();
    }


    private static int I(JsonNode? node)
    {
        try { return node is null ? 0 : node.GetValue<int>(); } catch { return 0; }
    }


    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        _svc = e.Parameter as ServiceGraph ?? _svc;
        base.OnNavigatedTo(e);
        RootText.Text = "数据根：" + (_svc.ComboWorkbenches?.Root ?? "(未就绪)") +
            " · 工作台存 combos/workbenches/<cwb_id>.json（旧 revision 存 revisions/）；物化写 community/；建单写 orders/。";
        _ = LoadCatalogAsync();
        RefreshList();
    }


    private async Task LoadCatalogAsync()
    {
        var svc = _svc.ComboWorkbenches;
        if (svc is null) { StatusText.Text = "组合工作台服务未就绪：" + (_svc.Error ?? "请稍后重试"); return; }
        try
        {
            // Python CLI 是同步 WaitForExit 的：放到后台线程，别冻住 UI 线程。
            var res = await Task.Run(() => svc.Catalog());
            if (!res.Ok) { StatusText.Text = "候选目录载入失败：" + Err(res); return; }
            _catalog = res.Result as JsonObject;
            RebuildLists(SearchBox.Text ?? "");
            StatusText.Text = "候选已载入：包 " + I(_catalog?["counts"]?["packs"]) + " · 模块 " + I(_catalog?["counts"]?["modules"]) +
                " · 资产 " + I(_catalog?["counts"]?["assets"]) + "（本地过滤，不逐键重扫求解）";
        }
        catch (Exception ex) { App.ReportUiException(ex, "ComboWorkbenchPage.LoadCatalog"); }
    }

    private static bool Match(string hay, string q) => q.Length == 0 || hay.Contains(q, StringComparison.OrdinalIgnoreCase);

    private void RebuildLists(string query)
    {
        _suppress = true;
        try
        {
            var q = (query ?? "").Trim();
            _visPacks.Clear(); _visModules.Clear(); _visAssets.Clear();
            PacksList.Items.Clear(); ModulesList.Items.Clear(); AssetsList.Items.Clear();
            if (_catalog?["packs"] is JsonArray packs)
                foreach (var n in packs)
                {
                    if (n is not JsonObject p) continue;
                    var name = S(p["name"]);
                    if (!Match(name, q)) continue;
                    var label = name + " · " + I(p["module_count"]) + " 模块 · " + (p["assets"] as JsonArray)?.Count + " 资产";
                    _visPacks.Add(label); PacksList.Items.Add(label);
                    if (_selPacks.Contains(name)) PacksList.SelectedItems.Add(label);
                }
            if (_catalog?["modules"] is JsonArray mods)
                foreach (var n in mods)
                {
                    if (n is not JsonObject m) continue;
                    var id = S(m["id"]);
                    if (!Match(id, q) && !Match(S(m["pack"]), q)) continue;
                    var label = id + " · 层 " + S(m["layer"]);
                    _visModules.Add(label); ModulesList.Items.Add(label);
                    if (_selModules.Contains(id)) ModulesList.SelectedItems.Add(label);
                }
            if (_catalog?["assets"] is JsonArray assets)
                foreach (var n in assets)
                {
                    if (n is not JsonObject a) continue;
                    var spec = S(a["spec"]);
                    if (!Match(spec, q)) continue;
                    _visAssets.Add(spec); AssetsList.Items.Add(spec);
                    if (_selAssets.Contains(spec)) AssetsList.SelectedItems.Add(spec);
                }
            StatusText.Text = "当前可见候选：包 " + _visPacks.Count + " · 模块 " + _visModules.Count + " · 资产 " + _visAssets.Count +
                "；已选：包 " + _selPacks.Count + " · 模块 " + _selModules.Count + " · 资产 " + _selAssets.Count;
        }
        finally { _suppress = false; }
    }

    private void OnSearchChanged(object sender, TextChangedEventArgs e)
    {
        if (_catalog is null) return;
        RebuildLists(SearchBox.Text ?? "");
    }

    private void SyncSelection(ListView list, List<string> visible, HashSet<string> set, string keyKind)
    {
        if (_suppress) return;
        foreach (var label in visible)
        {
            var key = keyKind == "pack" ? label.Split(" · ")[0] : keyKind == "module" ? label.Split(" · ")[0] : label;
            if (list.SelectedItems.Contains(label)) set.Add(key); else set.Remove(key);
        }
        StatusText.Text = "已选：包 " + _selPacks.Count + " · 模块 " + _selModules.Count + " · 资产 " + _selAssets.Count + "（改选后请重新求解/保存）";
    }

    private void OnPackSelectionChanged(object sender, SelectionChangedEventArgs e) => SyncSelection(PacksList, _visPacks, _selPacks, "pack");
    private void OnModuleSelectionChanged(object sender, SelectionChangedEventArgs e) => SyncSelection(ModulesList, _visModules, _selModules, "module");
    private void OnAssetSelectionChanged(object sender, SelectionChangedEventArgs e) => SyncSelection(AssetsList, _visAssets, _selAssets, "asset");

    private void OnSolve(object sender, RoutedEventArgs e)
    {
        var svc = _svc.ComboWorkbenches;
        if (svc is null) { StatusText.Text = "服务未就绪"; return; }
        var res = svc.Solve(_selPacks, _selModules, _selAssets);
        if (!res.Ok) { StatusText.Text = "求解失败：" + Err(res); return; }
        var r = res.Result as JsonObject;
        RenderResult(r?["result"] as JsonObject);
        StatusText.Text = "只读试算（未保存）：legal=" + S(r?["legal"]) + " · state=" + S(r?["state"]) +
            " · selection_digest=" + S(r?["selection_digest"]) + " · combo_digest=" + S(r?["result"]?["combo_digest"]);
    }

    private JsonObject? SelectionObject() => new()
    {
        ["packs"] = new JsonArray(_selPacks.OrderBy(x => x, StringComparer.Ordinal).Select(x => (JsonNode?)JsonValue.Create(x)).ToArray()),
        ["modules"] = new JsonArray(_selModules.OrderBy(x => x, StringComparer.Ordinal).Select(x => (JsonNode?)JsonValue.Create(x)).ToArray()),
        ["assets"] = new JsonArray(_selAssets.OrderBy(x => x, StringComparer.Ordinal).Select(x => (JsonNode?)JsonValue.Create(x)).ToArray()),
    };

    private void OnNew(object sender, RoutedEventArgs e)
    {
        var svc = _svc.ComboWorkbenches;
        if (svc is null) { StatusText.Text = "服务未就绪"; return; }
        var name = (NameBox.Text ?? "").Trim();
        if (name.Length == 0) { StatusText.Text = "新建工作台需要名称（name 只是标签）"; return; }
        if (ConfirmEditCheck.IsChecked != true) { StatusText.Text = "新建工作台会写盘：请先勾选「我确认写盘」"; return; }
        var res = svc.New(name, _selPacks, _selModules, _selAssets, true);
        if (!res.Ok) { StatusText.Text = "新建失败：" + Err(res); return; }
        SetDoc(res.Result as JsonObject);
        StatusText.Text = "已新建并保存 revision 1：" + _id + "（state=" + S(_doc?["state"]) + "）";
        RefreshList();
    }

    private void OnSave(object sender, RoutedEventArgs e)
    {
        var svc = _svc.ComboWorkbenches;
        if (svc is null) { StatusText.Text = "服务未就绪"; return; }
        if (_id.Length == 0) { OnNew(sender, e); return; }
        var rev = I(_doc?["revision"]);
        if (ConfirmEditCheck.IsChecked != true) { StatusText.Text = "保存新 revision 会写盘：请先勾选「我确认写盘」"; return; }
        var res = svc.Edit(_id, rev, (NameBox.Text ?? "").Trim(), _selPacks, _selModules, _selAssets, true);
        if (!res.Ok) { StatusText.Text = "保存失败（expected_revision=" + rev + "）：" + Err(res); return; }
        SetDoc(res.Result as JsonObject);
        StatusText.Text = "已保存新 revision：" + _id + " → r" + I(_doc?["revision"]) + "（state=" + S(_doc?["state"]) + "）";
        RefreshList();
    }

    private void OnRefreshList(object sender, RoutedEventArgs e) => RefreshList();

    private void RefreshList()
    {
        var svc = _svc.ComboWorkbenches;
        if (svc is null) return;
        var res = svc.List();
        if (!res.Ok) { StatusText.Text = "列表失败：" + Err(res); return; }
        _suppress = true;
        try
        {
            WorkbenchList.Items.Clear(); _wbIds.Clear();
            if (res.Result?["workbenches"] is JsonArray rows)
                foreach (var n in rows)
                {
                    if (n is not JsonObject w) continue;
                    var id = S(w["id"]);
                    _wbIds.Add(id);
                    WorkbenchList.Items.Add(id + " · " + S(w["name"]) + " · r" + I(w["revision"]) + " · " + S(w["state"]) +
                        " · legal=" + (Truth(w["legal"]) ? "true" : "false") + " · " + S(w["selection_digest"]).PadRight(8)[..8]);
                }
            if (res.Result?["invalid"] is JsonArray bad && bad.Count > 0)
                StatusText.Text = "坏文件 " + bad.Count + " 个（未静默跳过；见 list --json 的 invalid[]）";
        }
        finally { _suppress = false; }
    }

    private void OnWorkbenchSelected(object sender, SelectionChangedEventArgs e)
    {
        if (_suppress) return;
        var idx = WorkbenchList.SelectedIndex;
        if (idx < 0 || idx >= _wbIds.Count) return;
        var svc = _svc.ComboWorkbenches;
        if (svc is null) return;
        var res = svc.Show(_wbIds[idx]);
        if (!res.Ok) { StatusText.Text = "重开失败：" + Err(res); return; }
        SetDoc(res.Result as JsonObject);
        StatusText.Text = "已重开 " + _id + " · r" + I(_doc?["revision"]) + " · state=" + S(_doc?["state"]);
    }

    private void OnShowRevision(object sender, RoutedEventArgs e)
    {
        var svc = _svc.ComboWorkbenches;
        if (svc is null || _id.Length == 0) { StatusText.Text = "先重开一个工作台再查旧 revision"; return; }
        if (!int.TryParse((RevisionBox.Text ?? "").Trim(), out var rev) || rev < 1) { StatusText.Text = "旧 revision 号需为正整数"; return; }
        var res = svc.Show(_id, rev);
        if (!res.Ok) { StatusText.Text = "旧 revision 读取失败：" + Err(res); return; }
        SetDoc(res.Result as JsonObject);
        StatusText.Text = "只读查看旧 revision：" + _id + "@r" + I(_doc?["revision"]) + "（当前文件未改动）";
    }

    private void SetDoc(JsonObject? d)
    {
        _doc = d;
        if (d is null) return;
        _id = S(d["id"]);
        NameBox.Text = S(d["name"]);
        _selPacks.Clear(); _selModules.Clear(); _selAssets.Clear();
        if (d["selection"]?["packs"] is JsonArray sp) foreach (var x in sp) _selPacks.Add(S(x));
        if (d["selection"]?["modules"] is JsonArray sm) foreach (var x in sm) _selModules.Add(S(x));
        if (d["selection"]?["assets"] is JsonArray sa) foreach (var x in sa) _selAssets.Add(S(x));
        RebuildLists(SearchBox.Text ?? "");
        DigestText.Text = "id=" + _id + " · r" + I(d["revision"]) + " · state=" + S(d["state"]) +
            " · selection_digest=" + S(d["selection_digest"]) +
            " · combo_digest=" + S(d["result"]?["combo_digest"]) +
            " · engine_cert=" + S(d["result"]?["engine_certificate_digest"]);
        var fr = d["freshness"] as JsonObject;
        FreshnessText.Text = fr is null ? "freshness：只读试算（未保存）" :
            "freshness：fresh=" + S(fr["fresh"]) + (Truth(fr["fresh"]) ? "" : (" · reason=" + S(fr["reason"]) +
            " · 旧 combo_digest=" + S(fr["stored_combo_digest"]) + " · 当前=" + S(fr["current_combo_digest"])));
        RenderResult(d["result"] as JsonObject);
        RenderSide(d);
        ResetCompat();  // 选择/重开变了：旧相容性报告不再对应当前 revision，物化/建单按钮先禁用直到重新生成
    }

    private void RenderResult(JsonObject? r)
    {
        if (r is null) return;
        var sb = new StringBuilder();
        var union = r["union"] as JsonObject;
        var mods = union?["modules"] as JsonArray;
        UnionText.Text = "【并集】模块 " + I(union?["counts"]?["modules"]) + " 个 · 资产 " + I(union?["counts"]?["assets"]) +
            " 个（certificate.modules 去重全集 + 资产来源归属）";
        UnionList.Items.Clear();
        if (mods is not null) foreach (var m in mods) UnionList.Items.Add(S(m));
        var dd = r["dedupe"] as JsonObject;
        DedupeText.Text = "【去重】raw 模块提及 " + I(dd?["raw_module_mentions"]) + " → 唯一 " + I(dd?["unique_modules"]) +
            "（重复项 " + (dd?["duplicates"] as JsonArray)?.Count + "，未知提及 " + I(dd?["unknown_module_mentions"]) + "）· raw 资产 " +
            I(dd?["raw_assets"]) + " → 唯一 " + I(dd?["unique_assets"]) + "（未解析 " + I(dd?["unresolved_asset_mentions"]) +
            "）· 借入模块 " + I(dd?["borrowed_modules"]);
        var u = r["usage"] as JsonObject;
        var byPack = u?["by_pack"] as JsonObject;
        var byPackText = byPack is null ? "" : string.Join(" ", byPack.Select(kv => kv.Key + "=" + S(kv.Value)));
        var byLayer = u?["by_layer"] as JsonObject;
        var byLayerText = byLayer is null ? "" : string.Join(" ", byLayer.Select(kv => kv.Key + "=" + S(kv.Value)));
        UsageText.Text = "【用量】模块 " + I(u?["modules"]) + " · 资产 " + I(u?["assets"]) + " · by_origin " +
            S(u?["by_origin"]) + " · 借入 " + S(u?["borrowed"]) + " · references " + I(u?["references"]) +
            "\n  by_pack：" + byPackText + "\n  by_layer：" + byLayerText;
        foreach (var kv in u?["modules_borrowed"] as JsonArray ?? new JsonArray())
            sb.AppendLine(S(kv?["module"]) + " ← " + S(kv?["from"]) + " · " + S(kv?["mode"]) + " · why: " + S(kv?["why"]));
        if (sb.Length > 0) UsageText.Text += "\n  借入 why：\n" + sb.ToString();
        var gaps = r["gaps"] as JsonArray;
        GapsSummaryText.Text = "【缺口】" + (gaps?.Count ?? 0) + " 条" + ((gaps?.Count ?? 0) == 0 ? "（无，合法；可物化/建单）" : "（非法：不能物化/建单）");
        GapsList.Items.Clear();
        if (gaps is not null) foreach (var g in gaps)
            GapsList.Items.Add(S(g?["kind"]) + " · " + S(g?["target"]) + " · " + S(g?["detail"]) + " · fix: " + S(g?["fix"]));
    }

    private void RenderSide(JsonObject d)
    {
        var m = d["materialized"] as JsonObject;
        MaterializeStatusText.Text = m is null ? "尚未物化" :
            "已物化：" + S(m["package"]) + " · " + S(m["path"]) + " · pipeline " + S(m["pipeline"]) +
            " · package_digest=" + S(m["digest"]) + " · combo_digest=" + S(m["combo_digest"]);
        var o = d["order_ref"] as JsonObject;
        if (o is not null)
        {
            _lastOrderId = S(o["order_id"]);
            OrderStatusText.Text = "已建生产单 draft：" + _lastOrderId + "@r" + I(o["revision"]) + "（未 release / 未 run）";
            OrderLinkText.Text = "V6-07 对象地址：" + S(o["address"]) + " · selection_digest=" + S(o["selection_digest"]) +
                " · combo_digest=" + S(o["combo_digest"]);
            RecipeLinkText.Text = "V6-08 做法卡：若该单带 recipe，可用 nf-app recipe card <recipe_id> --root <数据根> --json 看 nf-recipe-card/1；ComboWorkbenchPage 与订单详情互链。";
        }
        else
        {
            OrderLinkText.Text = "V6-07 地址：尚未建单（建单后给出 nf://order/<id>@<rev>）";
            RecipeLinkText.Text = "V6-08 做法卡：建单 patch 带 recipe 后可看做法卡（recipe card）。";
        }
    }

    private void OnPreview(object sender, RoutedEventArgs e)
    {
        var svc = _svc.ComboWorkbenches;
        if (svc is null || _id.Length == 0) { MaterializeStatusText.Text = "先保存/重开一个工作台"; return; }
        var res = svc.PreviewMaterialize(_id, PackageNameBox.Text ?? "");
        if (!res.Ok) { MaterializeStatusText.Text = "物化预览被拒：" + Err(res); FilesList.Items.Clear(); return; }
        var p = res.Result as JsonObject;
        MaterializeStatusText.Text = "dry-run 预览（不写盘）：package=" + S(p?["package"]) + " · pipeline=" + S(p?["pipeline"]) +
            " · 文件 " + I(p?["files"]) + " 件 · 待写 " + I(p?["will_write"]) + " · references " + I(p?["references"]) +
            " · 合法且当前（digest=" + S(p?["combo_digest"]) + "）";
        FilesList.Items.Clear();
        if (p?["paths"] is JsonArray paths) foreach (var x in paths) FilesList.Items.Add(S(x));
    }

    private void OnMaterialize(object sender, RoutedEventArgs e)
    {
        var svc = _svc.ComboWorkbenches;
        if (svc is null || _id.Length == 0) { MaterializeStatusText.Text = "先保存/重开一个工作台"; return; }
        if (ConfirmWriteCheck.IsChecked != true) { MaterializeStatusText.Text = "物化写盘前请先勾选确认（不勾选只做 dry-run 预览）"; return; }
        var res = svc.Materialize(_id, I(_doc?["revision"]), PackageNameBox.Text ?? "", S(_compat?["id"]), true);
        if (!res.Ok) { MaterializeStatusText.Text = "物化失败（已回滚，无半成品）：" + Err(res); return; }
        var p = res.Result as JsonObject;
        MaterializeStatusText.Text = "已物化：" + S(p?["package"]) + " · " + S(p?["path"]) + " · pipeline " + S(p?["pipeline"]) +
            " · 已写 " + I(p?["written"]) + " 件 · package_digest=" + S(p?["package_digest"]) + " · registered=" + S(p?["registered"]);
        FilesList.Items.Clear();
        if (p?["paths"] is JsonArray paths) foreach (var x in paths) FilesList.Items.Add(S(x));
        if (p?["workbench"] is JsonObject wb) SetDoc((JsonObject)wb.DeepClone());
        RefreshList();
    }

    private void OnCreateOrder(object sender, RoutedEventArgs e)
    {
        var svc = _svc.ComboWorkbenches;
        if (svc is null || _id.Length == 0) { OrderStatusText.Text = "先保存/重开一个合法且当前的工作台"; return; }
        if (ConfirmOrderCheck.IsChecked != true) { OrderStatusText.Text = "建单前请先勾选确认（只建 draft，不 release / 不 run）"; return; }
        var res = svc.CreateOrder(_id, I(_doc?["revision"]), OrderIdBox.Text ?? "", TitleBox.Text ?? "", PatchPathBox.Text ?? "", S(_compat?["id"]), true);
        if (!res.Ok) { OrderStatusText.Text = "建单失败（已回滚）：" + Err(res); return; }
        var o = res.Result as JsonObject;
        _lastOrderId = S(o?["order"]?["id"]);
        OrderStatusText.Text = "已建生产单 draft：po id=" + _lastOrderId + " · state=" + S(o?["order"]?["state"]) +
            " · 未 release / 未 run · combo_digest=" + S(o?["combo_workbench"]?["combo_digest"]);
        OrderLinkText.Text = "V6-07 对象地址：" + S(o?["links"]?["order"]) +
            " · selection_digest=" + S(o?["combo_workbench"]?["selection_digest"]);
        var recipeId = S(o?["links"]?["recipe"]);
        RecipeLinkText.Text = recipeId.Length > 0
            ? "V6-08 做法卡入口：nf-app recipe card " + recipeId + " --root <数据根> --json（nf-recipe-card/1）"
            : "V6-08 做法卡：本单未带 recipe（可在 patch 里给 recipe.id/version/digest 后再建单）";
        if (o?["workbench"] is JsonObject wb) SetDoc((JsonObject)wb.DeepClone());
        RefreshList();
    }

    private void OnOpenOrder(object sender, RoutedEventArgs e)
    {
        var svc = _svc.ComboWorkbenches;
        if (svc is null || _lastOrderId.Length == 0) { OrderStatusText.Text = "还没有从本页建出的生产单可打开"; return; }
        var path = System.IO.Path.Combine(svc.Root, "orders", _lastOrderId + ".json");
        Frame.Navigate(typeof(OrderDetailPage), path);
    }

    // ------------------------------------------------------------ V6-15 相容性报告区块
    private static string EvSummary(JsonObject f)
    {
        var sb = new StringBuilder();
        if (f["evidence"] is JsonArray ev)
            foreach (var e in ev)
                if (e is JsonObject eo)
                {
                    var dg = S(eo["digest"]);
                    sb.Append((sb.Length > 0 ? "; " : "") + S(eo["kind"]) + ":" + S(eo["path"] ?? eo["pack"]) + "#" + (dg.Length >= 8 ? dg[..8] : dg));
                }
        return sb.ToString();
    }

    private void SetGateButtons(bool canMat, bool canOrder)
    {
        MaterializeButton.IsEnabled = canMat;
        CreateOrderButton.IsEnabled = canOrder;
    }

    private void ResetCompat()
    {
        _compat = null; _compatFindings.Clear(); _compatFilter = "";
        CompatFindingsList.Items.Clear();
        CompatSummaryText.Text = "尚无相容性报告：物化/建单前先「重新生成报告」→ soft 需勾选确认并「保存报告/记录 ack」；hard 必须按 fix 改选择后重算。";
        CompatIdText.Text = ""; CompatFindingDetailText.Text = ""; CompatCoverageText.Text = ""; CompatCoverageList.Items.Clear();
        CompatStatusText.Text = ""; SetGateButtons(false, false);
    }

    private void RenderCompat(JsonObject? rep)
    {
        _compat = rep;
        _compatFindings.Clear();
        CompatFindingsList.Items.Clear();
        if (rep is null) { ResetCompat(); return; }
        var s = rep["summary"] as JsonObject;
        var state = S(rep["state"]); var fresh = S(rep["fresh"]);
        CompatSummaryText.Text = "【相容性报告】" + S(rep["id"]) + " · state=" + state + " · fresh=" + fresh +
            " · hard=" + I(s?["hard"]) + " · soft=" + I(s?["soft"]) + " · info=" + I(s?["info"]) +
            " · acked=" + I(s?["acked"]) + " · soft_unacked=" + I(s?["soft_unacked"]) +
            " · can_materialize=" + S(s?["can_materialize"]) + " · can_create_order=" + S(s?["can_create_order"]) +
            (state == "blocked" ? " · 硬冲突：物化/建单已禁用（改选择后重算）" :
             state == "warn" ? " · 软告警未 ack：物化/建单已禁用" :
             state == "stale" ? " · stale：旧报告不可作通过凭据，需重新生成" : " · 可通过门");
        CompatIdText.Text = "report_digest=" + S(rep["report_digest"]) + " · 绑定 workbench " + S(rep["workbench_ref"]?["workbench_id"]) +
            "@r" + I(rep["workbench_ref"]?["workbench_revision"]) + " · combo_digest=" + S(rep["workbench_ref"]?["combo_digest"]) +
            (S(rep["stale_reason"]).Length > 0 ? " · stale_reason=" + S(rep["stale_reason"]) : "");
        bool can = fresh == "true" && state == "ok" && Truth(s?["can_materialize"]);
        SetGateButtons(can, can && Truth(s?["can_create_order"]));
        RenderCompatFindings();
        var cov = rep["delivery_coverage"] as JsonArray;
        CompatCoverageList.Items.Clear();
        if (cov is null || cov.Count == 0) { CompatCoverageText.Text = "【交付形态覆盖】无声明/无证据（不写 covered）"; }
        else
        {
            CompatCoverageText.Text = "【交付形态覆盖】" + string.Join(" · ", cov.Select(x => S(x?["form"]) + "=" + S(x?["status"])));
            foreach (var c in cov)
                CompatCoverageList.Items.Add(S(c?["form"]) + " · " + S(c?["status"]) + " · 来源 " + (c?["sources"]?.ToJsonString() ?? "[]") +
                    " · 缺口 " + (c?["gaps"]?.ToJsonString() ?? "[]"));
        }
    }

    private void RenderCompatFindings()
    {
        _compatFindings.Clear(); CompatFindingsList.Items.Clear(); CompatFindingDetailText.Text = "";
        if (_compat is null) return;
        if (_compat["findings"] is JsonArray arr)
            foreach (var n in arr)
            {
                if (n is not JsonObject f) continue;
                if (_compatFilter.Length > 0 && S(f["category"]) != _compatFilter) continue;
                _compatFindings.Add(f);
                CompatFindingsList.Items.Add("[" + S(f["severity"]) + "] " + S(f["id"]) + " · " + S(f["code"]) + " · " + S(f["category"]) +
                    " · " + S(f["target"]) + " · " + S(f["message"]));
            }
        CompatStatusText.Text = "findings 显示 " + _compatFindings.Count + " / " + ((_compat["findings"] as JsonArray)?.Count ?? 0) +
            " 条（筛选=" + (_compatFilter.Length == 0 ? "全部" : _compatFilter) + "）；选中一条可看位置/证据/修法并定位或 ack。";
    }

    private JsonObject? SelectedCompatFinding()
    {
        var idx = CompatFindingsList.SelectedIndex;
        return idx >= 0 && idx < _compatFindings.Count ? _compatFindings[idx] : null;
    }

    private void OnCompatFilter(object sender, RoutedEventArgs e)
    {
        _compatFilter = (sender as Button)?.Tag as string ?? "";
        RenderCompatFindings();
    }

    private void OnCompatFindingSelected(object sender, SelectionChangedEventArgs e)
    {
        var f = SelectedCompatFinding();
        if (f is null) { CompatFindingDetailText.Text = ""; return; }
        CompatFindingDetailText.Text = "【" + S(f["severity"]) + "】" + S(f["id"]) + " · " + S(f["code"]) + " · " + S(f["category"]) +
            "\n位置 path=" + S(f["path"]) + " · target=" + S(f["target"]) +
            "\n原因：" + S(f["message"]) +
            "\n修法 fix：" + S(f["fix"]) +
            "\n证据 evidence：" + EvSummary(f) +
            "\nV6-14 gaps：" + (f["gaps"]?.ToJsonString() ?? "[]");
    }

    private void OnCompatRegen(object sender, RoutedEventArgs e)
    {
        var svc = _svc.ComboWorkbenches;
        if (svc is null || _id.Length == 0) { CompatStatusText.Text = "先保存/重开一个工作台再生成相容性报告"; return; }
        var res = svc.Compat(_id);
        if (!res.Ok) { CompatStatusText.Text = "生成失败：" + Err(res); ResetCompat(); return; }
        RenderCompat(res.Result as JsonObject);
        CompatStatusText.Text = "已生成（未保存）：soft 需勾选确认后保存并 ack；hard 不可 ack，按 fix 改选择后重新保存/生成。";
    }

    private void OnCompatSave(object sender, RoutedEventArgs e)
    {
        var svc = _svc.ComboWorkbenches;
        if (svc is null || _id.Length == 0) { CompatStatusText.Text = "先保存/重开一个工作台再保存报告"; return; }
        if (ConfirmEditCheck.IsChecked != true) { CompatStatusText.Text = "保存相容性报告会写盘：请先勾选「我确认写盘」"; return; }
        var res = svc.CompatSave(_id, true);
        if (!res.Ok) { CompatStatusText.Text = "保存报告失败：" + Err(res); return; }
        RenderCompat(res.Result as JsonObject);
        CompatStatusText.Text = "报告已保存：" + S(_compat?["id"]) + "（combos/compat_reports/）；未 ack soft 仍会拦物化/建单。";
    }

    private void OnCompatList(object sender, RoutedEventArgs e)
    {
        var svc = _svc.ComboWorkbenches;
        if (svc is null) return;
        var res = svc.CompatList();
        if (!res.Ok) { CompatStatusText.Text = "列出旧报告失败：" + Err(res); return; }
        CompatReportList.Items.Clear(); _compatIds.Clear();
        if (res.Result?["reports"] is JsonArray rows)
            foreach (var n in rows)
                if (n is JsonObject r)
                {
                    _compatIds.Add(S(r["id"]));
                    CompatReportList.Items.Add(S(r["id"]) + " · r" + I(r["workbench_revision"]) + " · state=" + S(r["state"]) + " · fresh=" + S(r["fresh"]));
                }
        CompatStatusText.Text = "已保存旧报告 " + _compatIds.Count + " 个（坏文件见 compat-list JSON 的 invalid）。";
    }

    private void OnCompatReportSelected(object sender, SelectionChangedEventArgs e)
    {
        var idx = CompatReportList.SelectedIndex;
        if (idx >= 0 && idx < _compatIds.Count) CompatReportIdBox.Text = _compatIds[idx];
    }

    private void OnCompatOpen(object sender, RoutedEventArgs e)
    {
        var svc = _svc.ComboWorkbenches;
        if (svc is null) return;
        var rid = (CompatReportIdBox.Text ?? "").Trim();
        if (rid.Length == 0) { CompatStatusText.Text = "给一个旧报告 id（ccp_...）或从旧报告列表选"; return; }
        var res = svc.CompatShow(rid);
        if (!res.Ok) { CompatStatusText.Text = "重开报告失败：" + Err(res); return; }
        RenderCompat(res.Result as JsonObject);
        CompatStatusText.Text = "已重开旧报告 " + rid + " · fresh=" + S(_compat?["fresh"]) + " · state=" + S(_compat?["state"]) +
            "（stale 旧报告只读保留，不可作通过凭据）";
    }

    private void OnCompatAck(object sender, RoutedEventArgs e)
    {
        var svc = _svc.ComboWorkbenches;
        if (svc is null || _compat is null) { CompatStatusText.Text = "先重新生成/打开相容性报告"; return; }
        var f = SelectedCompatFinding();
        if (f is null) { CompatStatusText.Text = "先在 findings 列表选中一条 soft finding"; return; }
        if (S(f["severity"]) != "soft") { CompatStatusText.Text = "只有 soft finding 可 ack；hard/info 不可 ack（hard 请按 fix 改选择后重算）"; return; }
        if (CompatAckCheck.IsChecked != true) { CompatStatusText.Text = "ack 前请先勾选「我已知悉该 soft 风险并显式确认」"; return; }
        var res = svc.CompatAck(S(_compat["id"]), S(f["id"]), "local-user", true);
        if (!res.Ok) { CompatStatusText.Text = "ack 失败：" + Err(res); return; }
        var keep = CompatFindingsList.SelectedIndex;
        RenderCompat(res.Result as JsonObject);
        if (keep >= 0 && keep < _compatFindings.Count) CompatFindingsList.SelectedIndex = keep;
        CompatStatusText.Text = "已记录显式 ack：" + S(f["id"]) + "（acks 带 finding_id/report_digest/by/at）；全部 soft ack 后放行。";
    }

    private void OnCompatLocate(object sender, RoutedEventArgs e)
    {
        var f = SelectedCompatFinding();
        if (f is null) { CompatStatusText.Text = "先选中一条 finding"; return; }
        var path = S(f["path"]);
        CompatStatusText.Text = "定位：" + path + " · target=" + S(f["target"]) + " · 修法：" + S(f["fix"]);
        if (path.StartsWith("selection.packs[", StringComparison.Ordinal)) PacksList.Focus(FocusState.Programmatic);
        else if (path.StartsWith("selection.modules[", StringComparison.Ordinal)) ModulesList.Focus(FocusState.Programmatic);
        else if (path.StartsWith("selection.assets[", StringComparison.Ordinal)) AssetsList.Focus(FocusState.Programmatic);
        else UnionList.Focus(FocusState.Programmatic);
    }
}
