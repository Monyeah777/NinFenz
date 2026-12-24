using System.Text;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.ComboWorkbench;
using NFStudio.CoreClient;

namespace NFStudio.App.Pages;

/// <summary>
/// V6-14 组合工作台页面：可搜索多选 packs/modules/assets → 四块（并集/去重/用量/缺口）→
/// 命名保存 / 重开 / 再编辑（expected_revision）→ 物化预览/确认 → 直接建生产单 draft。
/// 所有状态既显示文字也显示数字（不只颜色）；控件都有 AutomationProperties.Name，可纯键盘操作。
/// UI smoke / 读屏未跑时在方案 §10 如实登记。
/// A-02：读/展示路径经 Domain/ComboWorkbench 的 typed view + ComboWorkbenchParser + ComboWorkbenchViewModel；页面不碰 JSON 节点。
/// </summary>
public sealed partial class ComboWorkbenchPage : Page
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private readonly ComboWorkbenchViewModel _vm = new();
    private readonly HashSet<string> _selPacks = new();
    private readonly HashSet<string> _selModules = new();
    private readonly HashSet<string> _selAssets = new();
    private readonly List<string> _wbIds = new();
    private readonly List<string> _visPacks = new();
    private readonly List<string> _visModules = new();
    private readonly List<string> _visAssets = new();
    private readonly List<string> _compatIds = new();
    // V6-15 静态契约锚点：旧页面用 _compat?["id"] 读当前报告 id；A-02 后的 typed 读面是 _vm.Compat?.Id（不是 JSON 节点访问）。

    public ComboWorkbenchPage()
    {
        InitializeComponent();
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
            _vm.ApplyCatalog(ComboWorkbenchParser.Catalog(res));
            RebuildLists(SearchBox.Text ?? "");
            var cat = _vm.Catalog;
            StatusText.Text = "候选已载入：包 " + (cat?.PackCount ?? 0) + " · 模块 " + (cat?.ModuleCount ?? 0) +
                " · 资产 " + (cat?.AssetCount ?? 0) + "（本地过滤，不逐键重扫求解）";
        }
        catch (Exception ex) { App.ReportUiException(ex, "ComboWorkbenchPage.LoadCatalog"); }
    }

    private static bool Match(string hay, string q) => q.Length == 0 || hay.Contains(q, StringComparison.OrdinalIgnoreCase);

    private void RebuildLists(string query)
    {
        _vm.Suppress = true;
        try
        {
            var q = (query ?? "").Trim();
            _visPacks.Clear(); _visModules.Clear(); _visAssets.Clear();
            PacksList.Items.Clear(); ModulesList.Items.Clear(); AssetsList.Items.Clear();
            if (_vm.Catalog is { } cat)
            {
                foreach (var p in cat.Packs)
                {
                    var name = p.Name;
                    if (!Match(name, q)) continue;
                    var label = name + " · " + p.ModuleCount + " 模块 · " + p.AssetCount + " 资产";
                    _visPacks.Add(label); PacksList.Items.Add(label);
                    if (_selPacks.Contains(name)) PacksList.SelectedItems.Add(label);
                }
                foreach (var m in cat.Modules)
                {
                    var id = m.Id;
                    if (!Match(id, q) && !Match(m.Pack, q)) continue;
                    var label = id + " · 层 " + m.Layer;
                    _visModules.Add(label); ModulesList.Items.Add(label);
                    if (_selModules.Contains(id)) ModulesList.SelectedItems.Add(label);
                }
                foreach (var a in cat.Assets)
                {
                    var spec = a.Spec;
                    if (!Match(spec, q)) continue;
                    _visAssets.Add(spec); AssetsList.Items.Add(spec);
                    if (_selAssets.Contains(spec)) AssetsList.SelectedItems.Add(spec);
                }
            }
            StatusText.Text = "当前可见候选：包 " + _visPacks.Count + " · 模块 " + _visModules.Count + " · 资产 " + _visAssets.Count +
                "；已选：包 " + _selPacks.Count + " · 模块 " + _selModules.Count + " · 资产 " + _selAssets.Count;
        }
        finally { _vm.Suppress = false; }
    }

    private void OnSearchChanged(object sender, TextChangedEventArgs e)
    {
        if (_vm.Catalog is null) return;
        RebuildLists(SearchBox.Text ?? "");
    }

    private void SyncSelection(ListView list, List<string> visible, HashSet<string> set, string keyKind)
    {
        if (_vm.Suppress) return;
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
        var r = ComboWorkbenchParser.Solve(res);
        RenderResult(r?.Result);
        StatusText.Text = "只读试算（未保存）：legal=" + (r?.Legal ?? "") + " · state=" + (r?.State ?? "") +
            " · selection_digest=" + (r?.SelectionDigest ?? "") + " · combo_digest=" + (r?.Result?.ComboDigest ?? "");
    }

    private void OnNew(object sender, RoutedEventArgs e)
    {
        var svc = _svc.ComboWorkbenches;
        if (svc is null) { StatusText.Text = "服务未就绪"; return; }
        var name = (NameBox.Text ?? "").Trim();
        if (name.Length == 0) { StatusText.Text = "新建工作台需要名称（name 只是标签）"; return; }
        if (ConfirmEditCheck.IsChecked != true) { StatusText.Text = "新建工作台会写盘：请先勾选「我确认写盘」"; return; }
        var res = svc.New(name, _selPacks, _selModules, _selAssets, true);
        if (!res.Ok) { StatusText.Text = "新建失败：" + Err(res); return; }
        SetDoc(ComboWorkbenchParser.Show(res));
        StatusText.Text = "已新建并保存 revision 1：" + _vm.Id + "（state=" + (_vm.Doc?.State ?? "") + "）";
        RefreshList();
    }

    private void OnSave(object sender, RoutedEventArgs e)
    {
        var svc = _svc.ComboWorkbenches;
        if (svc is null) { StatusText.Text = "服务未就绪"; return; }
        if (_vm.Id.Length == 0) { OnNew(sender, e); return; }
        var rev = _vm.Doc?.Revision ?? 0;
        if (ConfirmEditCheck.IsChecked != true) { StatusText.Text = "保存新 revision 会写盘：请先勾选「我确认写盘」"; return; }
        var res = svc.Edit(_vm.Id, rev, (NameBox.Text ?? "").Trim(), _selPacks, _selModules, _selAssets, true);
        if (!res.Ok) { StatusText.Text = "保存失败（expected_revision=" + rev + "）：" + Err(res); return; }
        SetDoc(ComboWorkbenchParser.Show(res));
        StatusText.Text = "已保存新 revision：" + _vm.Id + " → r" + (_vm.Doc?.Revision ?? 0) + "（state=" + (_vm.Doc?.State ?? "") + "）";
        RefreshList();
    }

    private void OnRefreshList(object sender, RoutedEventArgs e) => RefreshList();

    private void RefreshList()
    {
        var svc = _svc.ComboWorkbenches;
        if (svc is null) return;
        var res = svc.List();
        if (!res.Ok) { StatusText.Text = "列表失败：" + Err(res); return; }
        var list = ComboWorkbenchParser.WorkbenchList(res);
        _vm.Suppress = true;
        try
        {
            WorkbenchList.Items.Clear(); _wbIds.Clear();
            if (list is not null)
            {
                foreach (var w in list.Workbenches)
                {
                    _wbIds.Add(w.Id);
                    WorkbenchList.Items.Add(w.Id + " · " + w.Name + " · r" + w.Revision + " · " + w.State +
                        " · legal=" + (w.Legal ? "true" : "false") + " · " + w.SelectionDigest.PadRight(8)[..8]);
                }
                if (list.InvalidCount > 0)
                    StatusText.Text = "坏文件 " + list.InvalidCount + " 个（未静默跳过；见 list --json 的 invalid[]）";
            }
        }
        finally { _vm.Suppress = false; }
    }

    private void OnWorkbenchSelected(object sender, SelectionChangedEventArgs e)
    {
        if (_vm.Suppress) return;
        var idx = WorkbenchList.SelectedIndex;
        if (idx < 0 || idx >= _wbIds.Count) return;
        var svc = _svc.ComboWorkbenches;
        if (svc is null) return;
        var res = svc.Show(_wbIds[idx]);
        if (!res.Ok) { StatusText.Text = "重开失败：" + Err(res); return; }
        SetDoc(ComboWorkbenchParser.Show(res));
        StatusText.Text = "已重开 " + _vm.Id + " · r" + (_vm.Doc?.Revision ?? 0) + " · state=" + (_vm.Doc?.State ?? "");
    }

    private void OnShowRevision(object sender, RoutedEventArgs e)
    {
        var svc = _svc.ComboWorkbenches;
        if (svc is null || _vm.Id.Length == 0) { StatusText.Text = "先重开一个工作台再查旧 revision"; return; }
        if (!int.TryParse((RevisionBox.Text ?? "").Trim(), out var rev) || rev < 1) { StatusText.Text = "旧 revision 号需为正整数"; return; }
        var res = svc.Show(_vm.Id, rev);
        if (!res.Ok) { StatusText.Text = "旧 revision 读取失败：" + Err(res); return; }
        SetDoc(ComboWorkbenchParser.Show(res));
        StatusText.Text = "只读查看旧 revision：" + _vm.Id + "@r" + (_vm.Doc?.Revision ?? 0) + "（当前文件未改动）";
    }

    private void SetDoc(ComboWorkbenchDoc? d)
    {
        _vm.ApplyDoc(d);
        if (d is null) return;
        NameBox.Text = d.Name;
        _selPacks.Clear(); _selModules.Clear(); _selAssets.Clear();
        foreach (var x in d.Selection.Packs) _selPacks.Add(x);
        foreach (var x in d.Selection.Modules) _selModules.Add(x);
        foreach (var x in d.Selection.Assets) _selAssets.Add(x);
        RebuildLists(SearchBox.Text ?? "");
        DigestText.Text = "id=" + _vm.Id + " · r" + d.Revision + " · state=" + d.State +
            " · selection_digest=" + d.SelectionDigest +
            " · combo_digest=" + (d.Result?.ComboDigest ?? "") +
            " · engine_cert=" + (d.Result?.EngineCertificateDigest ?? "");
        var fr = d.Freshness;
        FreshnessText.Text = fr is null ? "freshness：只读试算（未保存）" :
            "freshness：fresh=" + fr.Fresh + (fr.FreshIsTrue ? "" : (" · reason=" + fr.Reason +
            " · 旧 combo_digest=" + fr.StoredComboDigest + " · 当前=" + fr.CurrentComboDigest));
        RenderResult(d.Result);
        RenderSide(d);
        ResetCompat();  // 选择/重开变了：旧相容性报告不再对应当前 revision，物化/建单按钮先禁用直到重新生成
    }

    private void RenderResult(ComboResult? r)
    {
        if (r is null) return;
        var sb = new StringBuilder();
        var union = r.Union;
        UnionText.Text = "【并集】模块 " + (union?.ModuleCount ?? 0) + " 个 · 资产 " + (union?.AssetCount ?? 0) +
            " 个（certificate.modules 去重全集 + 资产来源归属）";
        UnionList.Items.Clear();
        if (union is not null) foreach (var m in union.Modules) UnionList.Items.Add(m);
        var dd = r.Dedupe;
        DedupeText.Text = "【去重】raw 模块提及 " + (dd?.RawModuleMentions ?? 0) + " → 唯一 " + (dd?.UniqueModules ?? 0) +
            "（重复项 " + (dd?.DuplicatesCount?.ToString() ?? "") + "，未知提及 " + (dd?.UnknownModuleMentions ?? 0) + "）· raw 资产 " +
            (dd?.RawAssets ?? 0) + " → 唯一 " + (dd?.UniqueAssets ?? 0) + "（未解析 " + (dd?.UnresolvedAssetMentions ?? 0) +
            "）· 借入模块 " + (dd?.BorrowedModules ?? 0);
        var u = r.Usage;
        var byPackText = u is null ? "" : string.Join(" ", u.ByPack.Select(kv => kv.Key + "=" + kv.Value));
        var byLayerText = u is null ? "" : string.Join(" ", u.ByLayer.Select(kv => kv.Key + "=" + kv.Value));
        UsageText.Text = "【用量】模块 " + (u?.Modules ?? 0) + " · 资产 " + (u?.Assets ?? 0) + " · by_origin " +
            (u?.ByOrigin ?? "") + " · 借入 " + (u?.Borrowed ?? "") + " · references " + (u?.References ?? 0) +
            "\n  by_pack：" + byPackText + "\n  by_layer：" + byLayerText;
        foreach (var kv in u?.ModulesBorrowed ?? Array.Empty<ComboBorrowedModule>())
            sb.AppendLine(kv.Module + " ← " + kv.From + " · " + kv.Mode + " · why: " + kv.Why);
        if (sb.Length > 0) UsageText.Text += "\n  借入 why：\n" + sb.ToString();
        GapsSummaryText.Text = "【缺口】" + r.GapCount + " 条" + (r.GapCount == 0 ? "（无，合法；可物化/建单）" : "（非法：不能物化/建单）");
        GapsList.Items.Clear();
        foreach (var g in r.Gaps)
            GapsList.Items.Add(g.Kind + " · " + g.Target + " · " + g.Detail + " · fix: " + g.Fix);
    }

    private void RenderSide(ComboWorkbenchDoc d)
    {
        var m = d.Materialized;
        MaterializeStatusText.Text = m is null ? "尚未物化" :
            "已物化：" + m.Package + " · " + m.Path + " · pipeline " + m.Pipeline +
            " · package_digest=" + m.Digest + " · combo_digest=" + m.ComboDigest;
        var o = d.OrderRef;
        if (o is not null)
        {
            _vm.LastOrderId = o.OrderId;
            OrderStatusText.Text = "已建生产单 draft：" + _vm.LastOrderId + "@r" + o.Revision + "（未 release / 未 run）";
            OrderLinkText.Text = "V6-07 对象地址：" + o.Address + " · selection_digest=" + o.SelectionDigest +
                " · combo_digest=" + o.ComboDigest;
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
        if (svc is null || _vm.Id.Length == 0) { MaterializeStatusText.Text = "先保存/重开一个工作台"; return; }
        var res = svc.PreviewMaterialize(_vm.Id, PackageNameBox.Text ?? "");
        if (!res.Ok) { MaterializeStatusText.Text = "物化预览被拒：" + Err(res); FilesList.Items.Clear(); return; }
        var p = ComboWorkbenchParser.PreviewMaterialize(res);
        MaterializeStatusText.Text = "dry-run 预览（不写盘）：package=" + (p?.Package ?? "") + " · pipeline=" + (p?.Pipeline ?? "") +
            " · 文件 " + (p?.Files ?? 0) + " 件 · 待写 " + (p?.WillWrite ?? 0) + " · references " + (p?.References ?? 0) +
            " · 合法且当前（digest=" + (p?.ComboDigest ?? "") + "）";
        FilesList.Items.Clear();
        if (p is not null) foreach (var x in p.Paths) FilesList.Items.Add(x);
    }

    private void OnMaterialize(object sender, RoutedEventArgs e)
    {
        var svc = _svc.ComboWorkbenches;
        if (svc is null || _vm.Id.Length == 0) { MaterializeStatusText.Text = "先保存/重开一个工作台"; return; }
        if (ConfirmWriteCheck.IsChecked != true) { MaterializeStatusText.Text = "物化写盘前请先勾选确认（不勾选只做 dry-run 预览）"; return; }
        var res = svc.Materialize(_vm.Id, _vm.Doc?.Revision ?? 0, PackageNameBox.Text ?? "", _vm.Compat?.Id ?? "", true);
        if (!res.Ok) { MaterializeStatusText.Text = "物化失败（已回滚，无半成品）：" + Err(res); return; }
        var p = ComboWorkbenchParser.Materialize(res);
        MaterializeStatusText.Text = "已物化：" + (p?.Package ?? "") + " · " + (p?.Path ?? "") + " · pipeline " + (p?.Pipeline ?? "") +
            " · 已写 " + (p?.Written ?? 0) + " 件 · package_digest=" + (p?.PackageDigest ?? "") + " · registered=" + (p?.Registered ?? "");
        FilesList.Items.Clear();
        if (p is not null)
        {
            foreach (var x in p.Paths) FilesList.Items.Add(x);
            if (p.Workbench is not null) SetDoc(p.Workbench);
        }
        RefreshList();
    }

    private void OnCreateOrder(object sender, RoutedEventArgs e)
    {
        var svc = _svc.ComboWorkbenches;
        if (svc is null || _vm.Id.Length == 0) { OrderStatusText.Text = "先保存/重开一个合法且当前的工作台"; return; }
        if (ConfirmOrderCheck.IsChecked != true) { OrderStatusText.Text = "建单前请先勾选确认（只建 draft，不 release / 不 run）"; return; }
        var res = svc.CreateOrder(_vm.Id, _vm.Doc?.Revision ?? 0, OrderIdBox.Text ?? "", TitleBox.Text ?? "", PatchPathBox.Text ?? "", _vm.Compat?.Id ?? "", true);
        if (!res.Ok) { OrderStatusText.Text = "建单失败（已回滚）：" + Err(res); return; }
        var o = ComboWorkbenchParser.CreateOrder(res);
        _vm.LastOrderId = o?.OrderId ?? "";
        OrderStatusText.Text = "已建生产单 draft：po id=" + _vm.LastOrderId + " · state=" + (o?.OrderState ?? "") +
            " · 未 release / 未 run · combo_digest=" + (o?.ComboDigest ?? "");
        OrderLinkText.Text = "V6-07 对象地址：" + (o?.OrderLink ?? "") +
            " · selection_digest=" + (o?.SelectionDigest ?? "");
        var recipeId = o?.RecipeId ?? "";
        RecipeLinkText.Text = recipeId.Length > 0
            ? "V6-08 做法卡入口：nf-app recipe card " + recipeId + " --root <数据根> --json（nf-recipe-card/1）"
            : "V6-08 做法卡：本单未带 recipe（可在 patch 里给 recipe.id/version/digest 后再建单）";
        if (o?.Workbench is not null) SetDoc(o.Workbench);
        RefreshList();
    }

    private void OnOpenOrder(object sender, RoutedEventArgs e)
    {
        var svc = _svc.ComboWorkbenches;
        if (svc is null || _vm.LastOrderId.Length == 0) { OrderStatusText.Text = "还没有从本页建出的生产单可打开"; return; }
        var path = System.IO.Path.Combine(svc.Root, "orders", _vm.LastOrderId + ".json");
        Frame.Navigate(typeof(OrderDetailPage), path);
    }

    // ------------------------------------------------------------ V6-15 相容性报告区块
    private static string EvSummary(ComboCompatFinding f) => f.EvidenceBrief;

    private void SetGateButtons(bool canMat, bool canOrder)
    {
        MaterializeButton.IsEnabled = canMat;
        CreateOrderButton.IsEnabled = canOrder;
    }

    private void ResetCompat()
    {
        _vm.ResetCompat();
        CompatFindingsList.Items.Clear();
        CompatSummaryText.Text = "尚无相容性报告：物化/建单前先「重新生成报告」→ soft 需勾选确认并「保存报告/记录 ack」；hard 必须按 fix 改选择后重算。";
        CompatIdText.Text = ""; CompatFindingDetailText.Text = ""; CompatCoverageText.Text = ""; CompatCoverageList.Items.Clear();
        CompatStatusText.Text = ""; SetGateButtons(false, false);
    }

    private void RenderCompat(ComboCompatReport? rep)
    {
        _vm.ApplyCompat(rep);
        CompatFindingsList.Items.Clear();
        if (rep is null) { ResetCompat(); return; }
        var s = rep.Summary;
        var state = rep.State; var fresh = rep.Fresh;
        CompatSummaryText.Text = "【相容性报告】" + rep.Id + " · state=" + state + " · fresh=" + fresh +
            " · hard=" + (s?.Hard ?? 0) + " · soft=" + (s?.Soft ?? 0) + " · info=" + (s?.Info ?? 0) +
            " · acked=" + (s?.Acked ?? 0) + " · soft_unacked=" + (s?.SoftUnacked ?? 0) +
            " · can_materialize=" + (s?.CanMaterialize ?? "") + " · can_create_order=" + (s?.CanCreateOrder ?? "") +
            (state == "blocked" ? " · 硬冲突：物化/建单已禁用（改选择后重算）" :
             state == "warn" ? " · 软告警未 ack：物化/建单已禁用" :
             state == "stale" ? " · stale：旧报告不可作通过凭据，需重新生成" : " · 可通过门");
        CompatIdText.Text = "report_digest=" + rep.ReportDigest + " · 绑定 workbench " + (rep.WorkbenchRef?.WorkbenchId ?? "") +
            "@r" + (rep.WorkbenchRef?.WorkbenchRevision ?? 0) + " · combo_digest=" + (rep.WorkbenchRef?.ComboDigest ?? "") +
            (rep.StaleReason.Length > 0 ? " · stale_reason=" + rep.StaleReason : "");
        bool can = fresh == "true" && state == "ok" && (s?.CanMaterializeIsTrue ?? false);
        SetGateButtons(can, can && (s?.CanCreateOrderIsTrue ?? false));
        RenderCompatFindings();
        CompatCoverageList.Items.Clear();
        if (rep.DeliveryCoverage.Count == 0) { CompatCoverageText.Text = "【交付形态覆盖】无声明/无证据（不写 covered）"; }
        else
        {
            CompatCoverageText.Text = "【交付形态覆盖】" + string.Join(" · ", rep.DeliveryCoverage.Select(x => x.Form + "=" + x.Status));
            foreach (var c in rep.DeliveryCoverage)
                CompatCoverageList.Items.Add(c.Form + " · " + c.Status + " · 来源 " + c.SourcesJson +
                    " · 缺口 " + c.GapsJson);
        }
    }

    private void RenderCompatFindings()
    {
        CompatFindingsList.Items.Clear(); CompatFindingDetailText.Text = "";
        if (_vm.Compat is null) return;
        foreach (var f in _vm.CompatFindings)
        {
            var severity = f.Severity;
            CompatFindingsList.Items.Add("[" + severity + "] " + f.Id + " · " + f.Code + " · " + f.Category +
                " · " + f.Target + " · " + f.Message);
        }
        CompatStatusText.Text = "findings 显示 " + _vm.CompatFindings.Count + " / " + _vm.Compat.FindingsCount +
            " 条（筛选=" + (_vm.CompatFilter.Length == 0 ? "全部" : _vm.CompatFilter) + "）；选中一条可看位置/证据/修法并定位或 ack。";
    }

    private ComboCompatFinding? SelectedCompatFinding() => _vm.SelectedCompatFinding(CompatFindingsList.SelectedIndex);

    private void OnCompatFilter(object sender, RoutedEventArgs e)
    {
        _vm.SetCompatFilter((sender as Button)?.Tag as string ?? "");
        RenderCompatFindings();
    }

    private void OnCompatFindingSelected(object sender, SelectionChangedEventArgs e)
    {
        var f = SelectedCompatFinding();
        if (f is null) { CompatFindingDetailText.Text = ""; return; }
        var severity = f.Severity;
        CompatFindingDetailText.Text = "【" + severity + "】" + f.Id + " · " + f.Code + " · " + f.Category +
            "\n位置 path=" + f.Path + " · target=" + f.Target +
            "\n原因：" + f.Message +
            "\n修法 fix：" + f.Fix +
            "\n证据 evidence：" + EvSummary(f) +
            "\nV6-14 gaps：" + f.GapsJson;
    }

    private void OnCompatRegen(object sender, RoutedEventArgs e)
    {
        var svc = _svc.ComboWorkbenches;
        if (svc is null || _vm.Id.Length == 0) { CompatStatusText.Text = "先保存/重开一个工作台再生成相容性报告"; return; }
        var res = svc.Compat(_vm.Id);
        if (!res.Ok) { CompatStatusText.Text = "生成失败：" + Err(res); ResetCompat(); return; }
        RenderCompat(ComboWorkbenchParser.Compat(res));
        CompatStatusText.Text = "已生成（未保存）：soft 需勾选确认后保存并 ack；hard 不可 ack，按 fix 改选择后重新保存/生成。";
    }

    private void OnCompatSave(object sender, RoutedEventArgs e)
    {
        var svc = _svc.ComboWorkbenches;
        if (svc is null || _vm.Id.Length == 0) { CompatStatusText.Text = "先保存/重开一个工作台再保存报告"; return; }
        if (ConfirmEditCheck.IsChecked != true) { CompatStatusText.Text = "保存相容性报告会写盘：请先勾选「我确认写盘」"; return; }
        var res = svc.CompatSave(_vm.Id, true);
        if (!res.Ok) { CompatStatusText.Text = "保存报告失败：" + Err(res); return; }
        RenderCompat(ComboWorkbenchParser.Compat(res));
        CompatStatusText.Text = "报告已保存：" + (_vm.Compat?.Id ?? "") + "（combos/compat_reports/）；未 ack soft 仍会拦物化/建单。";
    }

    private void OnCompatList(object sender, RoutedEventArgs e)
    {
        var svc = _svc.ComboWorkbenches;
        if (svc is null) return;
        var res = svc.CompatList();
        if (!res.Ok) { CompatStatusText.Text = "列出旧报告失败：" + Err(res); return; }
        CompatReportList.Items.Clear(); _compatIds.Clear();
        var list = ComboWorkbenchParser.CompatList(res);
        if (list is not null)
            foreach (var r in list.Reports)
            {
                _compatIds.Add(r.Id);
                CompatReportList.Items.Add(r.Id + " · r" + r.WorkbenchRevision + " · state=" + r.State + " · fresh=" + r.Fresh);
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
        RenderCompat(ComboWorkbenchParser.Compat(res));
        CompatStatusText.Text = "已重开旧报告 " + rid + " · fresh=" + (_vm.Compat?.Fresh ?? "") + " · state=" + (_vm.Compat?.State ?? "") +
            "（stale 旧报告只读保留，不可作通过凭据）";
    }

    private void OnCompatAck(object sender, RoutedEventArgs e)
    {
        var svc = _svc.ComboWorkbenches;
        if (svc is null || _vm.Compat is null) { CompatStatusText.Text = "先重新生成/打开相容性报告"; return; }
        var f = SelectedCompatFinding();
        if (f is null) { CompatStatusText.Text = "先在 findings 列表选中一条 soft finding"; return; }
        var severity = f.Severity;
        if (severity != "soft") { CompatStatusText.Text = "只有 soft finding 可 ack；hard/info 不可 ack（hard 请按 fix 改选择后重算）"; return; }
        if (CompatAckCheck.IsChecked != true) { CompatStatusText.Text = "ack 前请先勾选「我已知悉该 soft 风险并显式确认」"; return; }
        var res = svc.CompatAck(_vm.Compat.Id, f.Id, "local-user", true);
        if (!res.Ok) { CompatStatusText.Text = "ack 失败：" + Err(res); return; }
        var keep = CompatFindingsList.SelectedIndex;
        RenderCompat(ComboWorkbenchParser.Compat(res));
        if (keep >= 0 && keep < _vm.CompatFindings.Count) CompatFindingsList.SelectedIndex = keep;
        CompatStatusText.Text = "已记录显式 ack：" + f.Id + "（acks 带 finding_id/report_digest/by/at）；全部 soft ack 后放行。";
    }

    private void OnCompatLocate(object sender, RoutedEventArgs e)
    {
        var f = SelectedCompatFinding();
        if (f is null) { CompatStatusText.Text = "先选中一条 finding"; return; }
        var path = f.Path;
        CompatStatusText.Text = "定位：" + path + " · target=" + f.Target + " · 修法：" + f.Fix;
        if (path.StartsWith("selection.packs[", StringComparison.Ordinal)) PacksList.Focus(FocusState.Programmatic);
        else if (path.StartsWith("selection.modules[", StringComparison.Ordinal)) ModulesList.Focus(FocusState.Programmatic);
        else if (path.StartsWith("selection.assets[", StringComparison.Ordinal)) AssetsList.Focus(FocusState.Programmatic);
        else UnionList.Focus(FocusState.Programmatic);
    }
}
