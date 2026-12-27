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
public sealed partial class ComboWorkbenchPage : CancellablePage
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
        RootText.Text = UxText.Get("UxCode_Combo_DataRootPrefix") + (_svc.ComboWorkbenches?.Root ?? UxText.Get("UxCode_Combo_NotReadyParen")) +
            UxText.Get("UxCode_Combo_RootStorageHint");
        _ = LoadCatalogAsync();
        RefreshList();
    }


    private async Task LoadCatalogAsync()
    {
        var svc = _svc.ComboWorkbenches;
        if (svc is null) { StatusText.Text = UxText.Get("UxCode_Combo_ComboServiceNotReady") + (_svc.Error ?? UxText.Get("UxCode_Combo_TryAgainLater")); return; }
        var lease = PageOps.Begin();
        try
        {
            // A-05: Python CLI 放到后台线程；离开页面时 PageOps 取消 token，CLI 进程被杀，迟到结果不写 UI。
            await PageOps.RunAsync(lease, ct => BackgroundWork.Run(() => svc.Catalog(ct), ct), res =>
            {
                if (!res.Ok) { StatusText.Text = UxText.Get("UxCode_Combo_CatalogLoadFailed") + Err(res); return; }
                _vm.ApplyCatalog(ComboWorkbenchParser.Catalog(res));
                RebuildLists(SearchBox.Text ?? "");
                var cat = _vm.Catalog;
                StatusText.Text = UxText.Get("UxCode_Combo_CatalogLoadedPrefix") + (cat?.PackCount ?? 0) + UxText.Get("UxCode_Combo_SepModules") + (cat?.ModuleCount ?? 0) +
                    UxText.Get("UxCode_Combo_SepAssets") + (cat?.AssetCount ?? 0) + UxText.Get("UxCode_Combo_LocalFilterSuffix");
            });
        }
        catch (Exception ex) { if (PageOps.IsCurrent(lease)) App.ReportUiException(ex, "ComboWorkbenchPage.LoadCatalog"); }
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
                    var label = name + " · " + p.ModuleCount + UxText.Get("UxCode_Combo_ModuleCountMiddle") + p.AssetCount + UxText.Get("UxCode_Combo_AssetCountSuffix");
                    _visPacks.Add(label); PacksList.Items.Add(label);
                    if (_selPacks.Contains(name)) PacksList.SelectedItems.Add(label);
                }
                foreach (var m in cat.Modules)
                {
                    var id = m.Id;
                    if (!Match(id, q) && !Match(m.Pack, q)) continue;
                    var label = id + UxText.Get("UxCode_Combo_LayerPrefix") + m.Layer;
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
            StatusText.Text = UxText.Get("UxCode_Combo_VisibleCandidatesPrefix") + _visPacks.Count + UxText.Get("UxCode_Combo_SepModules") + _visModules.Count + UxText.Get("UxCode_Combo_SepAssets") + _visAssets.Count +
                UxText.Get("UxCode_Combo_SelectedPacksSuffix") + _selPacks.Count + UxText.Get("UxCode_Combo_SepModules") + _selModules.Count + UxText.Get("UxCode_Combo_SepAssets") + _selAssets.Count;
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
        StatusText.Text = UxText.Get("UxCode_Combo_SelectedPrefix") + _selPacks.Count + UxText.Get("UxCode_Combo_SepModules") + _selModules.Count + UxText.Get("UxCode_Combo_SepAssets") + _selAssets.Count + UxText.Get("UxCode_Combo_ReselectSolveSaveSuffix");
    }

    private void OnPackSelectionChanged(object sender, SelectionChangedEventArgs e) => SyncSelection(PacksList, _visPacks, _selPacks, "pack");
    private void OnModuleSelectionChanged(object sender, SelectionChangedEventArgs e) => SyncSelection(ModulesList, _visModules, _selModules, "module");
    private void OnAssetSelectionChanged(object sender, SelectionChangedEventArgs e) => SyncSelection(AssetsList, _visAssets, _selAssets, "asset");

    private void OnSolve(object sender, RoutedEventArgs e)
    {
        var svc = _svc.ComboWorkbenches;
        if (svc is null) { StatusText.Text = UxText.Get("UxCode_Combo_ServiceNotReady"); return; }
        var res = svc.Solve(_selPacks, _selModules, _selAssets);
        if (!res.Ok) { StatusText.Text = UxText.Get("UxCode_Combo_SolveFailed") + Err(res); return; }
        var r = ComboWorkbenchParser.Solve(res);
        RenderResult(r?.Result);
        var evidence = UxText.Get("UxCode_Combo_ReadOnlySolvePrefix") + (r?.Legal ?? "") + " · state=" + (r?.State ?? "") +
            " · selection_digest=" + (r?.SelectionDigest ?? "") + " · combo_digest=" + (r?.Result?.ComboDigest ?? "");
        EvidenceDrawer.Show(evidence);
        StatusText.Text = UxText.Get("UxCode_Combo_ReadOnlySolvePrefix") + (r?.Legal ?? "") + " · state=" + (r?.State ?? "");
    }

    private void OnNew(object sender, RoutedEventArgs e)
    {
        var svc = _svc.ComboWorkbenches;
        if (svc is null) { StatusText.Text = UxText.Get("UxCode_Combo_ServiceNotReady"); return; }
        var name = (NameBox.Text ?? "").Trim();
        if (name.Length == 0) { StatusText.Text = UxText.Get("UxCode_Combo_CreateNameRequired"); return; }
        if (ConfirmEditCheck.IsChecked != true) { StatusText.Text = UxText.Get("UxCode_Combo_CreateConfirmRequired"); return; }
        var res = svc.New(name, _selPacks, _selModules, _selAssets, true);
        if (!res.Ok) { StatusText.Text = UxText.Get("UxCode_Combo_CreateFailed") + Err(res); return; }
        SetDoc(ComboWorkbenchParser.Show(res));
        StatusText.Text = UxText.Get("UxCode_Combo_CreatedRevisionOne") + _vm.Id + UxText.Get("UxCode_Combo_StateParenPrefix") + (_vm.Doc?.State ?? "") + UxText.Get("UxCode_Combo_CloseParen");
        RefreshList();
    }

    private void OnSave(object sender, RoutedEventArgs e)
    {
        var svc = _svc.ComboWorkbenches;
        if (svc is null) { StatusText.Text = UxText.Get("UxCode_Combo_ServiceNotReady"); return; }
        if (_vm.Id.Length == 0) { OnNew(sender, e); return; }
        var rev = _vm.Doc?.Revision ?? 0;
        if (ConfirmEditCheck.IsChecked != true) { StatusText.Text = UxText.Get("UxCode_Combo_SaveRevisionConfirm"); return; }
        var res = svc.Edit(_vm.Id, rev, (NameBox.Text ?? "").Trim(), _selPacks, _selModules, _selAssets, true);
        if (!res.Ok) { StatusText.Text = UxText.Get("UxCode_Combo_SaveFailedExpectedRevision") + rev + UxText.Get("UxCode_Combo_CloseParenColon") + Err(res); return; }
        SetDoc(ComboWorkbenchParser.Show(res));
        StatusText.Text = UxText.Get("UxCode_Combo_SavedNewRevision") + _vm.Id + " → r" + (_vm.Doc?.Revision ?? 0) + UxText.Get("UxCode_Combo_StateParenPrefix") + (_vm.Doc?.State ?? "") + UxText.Get("UxCode_Combo_CloseParen");
        RefreshList();
    }

    private void OnRefreshList(object sender, RoutedEventArgs e) => RefreshList();

    private void RefreshList()
    {
        var svc = _svc.ComboWorkbenches;
        if (svc is null) return;
        var res = svc.List();
        if (!res.Ok) { StatusText.Text = UxText.Get("UxCode_Combo_ListFailed") + Err(res); return; }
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
                    StatusText.Text = UxText.Get("UxCode_Combo_BadFilesPrefix") + list.InvalidCount + UxText.Get("UxCode_Combo_BadFilesSuffix");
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
        if (!res.Ok) { StatusText.Text = UxText.Get("UxCode_Combo_ReopenFailed") + Err(res); return; }
        SetDoc(ComboWorkbenchParser.Show(res));
        StatusText.Text = UxText.Get("UxCode_Combo_ReopenedPrefix") + _vm.Id + " · r" + (_vm.Doc?.Revision ?? 0) + " · state=" + (_vm.Doc?.State ?? "");
    }

    private void OnShowRevision(object sender, RoutedEventArgs e)
    {
        var svc = _svc.ComboWorkbenches;
        if (svc is null || _vm.Id.Length == 0) { StatusText.Text = UxText.Get("UxCode_Combo_ReopenBeforeOldRevision"); return; }
        if (!int.TryParse((RevisionBox.Text ?? "").Trim(), out var rev) || rev < 1) { StatusText.Text = UxText.Get("UxCode_Combo_OldRevisionPositive"); return; }
        var res = svc.Show(_vm.Id, rev);
        if (!res.Ok) { StatusText.Text = UxText.Get("UxCode_Combo_OldRevisionReadFailed") + Err(res); return; }
        SetDoc(ComboWorkbenchParser.Show(res));
        StatusText.Text = UxText.Get("UxCode_Combo_ViewingOldRevision") + _vm.Id + "@r" + (_vm.Doc?.Revision ?? 0) + UxText.Get("UxCode_Combo_CurrentFileUnchangedSuffix");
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
        FreshnessText.Text = fr is null ? UxText.Get("UxCode_Combo_FreshnessReadOnly") :
            UxText.Get("UxCode_Combo_FreshnessFreshPrefix") + fr.Fresh + (fr.FreshIsTrue ? "" : (" · reason=" + fr.Reason +
            UxText.Get("UxCode_Combo_OldComboDigestSuffix") + fr.StoredComboDigest + UxText.Get("UxCode_Combo_CurrentDigestSuffix") + fr.CurrentComboDigest));
        RenderResult(d.Result);
        RenderSide(d);
        ResetCompat();  // 选择/重开变了：旧相容性报告不再对应当前 revision，物化/建单按钮先禁用直到重新生成
    }

    private void RenderResult(ComboResult? r)
    {
        if (r is null) return;
        var sb = new StringBuilder();
        var union = r.Union;
        UnionText.Text = UxText.Get("UxCode_Combo_UnionPrefix") + (union?.ModuleCount ?? 0) + UxText.Get("UxCode_Combo_CountAssetsMiddle") + (union?.AssetCount ?? 0) +
            UxText.Get("UxCode_Combo_UnionSuffix");
        UnionList.Items.Clear();
        if (union is not null) foreach (var m in union.Modules) UnionList.Items.Add(m);
        var dd = r.Dedupe;
        DedupeText.Text = UxText.Get("UxCode_Combo_DedupePrefix") + (dd?.RawModuleMentions ?? 0) + UxText.Get("UxCode_Combo_ArrowUnique") + (dd?.UniqueModules ?? 0) +
            UxText.Get("UxCode_Combo_DuplicatesPrefix") + (dd?.DuplicatesCount?.ToString() ?? "") + UxText.Get("UxCode_Combo_UnknownMentionsPrefix") + (dd?.UnknownModuleMentions ?? 0) + UxText.Get("UxCode_Combo_CloseParenRawAssets") +
            (dd?.RawAssets ?? 0) + UxText.Get("UxCode_Combo_ArrowUnique") + (dd?.UniqueAssets ?? 0) + UxText.Get("UxCode_Combo_UnresolvedPrefix") + (dd?.UnresolvedAssetMentions ?? 0) +
            UxText.Get("UxCode_Combo_CloseParenBorrowedModules") + (dd?.BorrowedModules ?? 0);
        var u = r.Usage;
        var byPackText = u is null ? "" : string.Join(" ", u.ByPack.Select(kv => kv.Key + "=" + kv.Value));
        var byLayerText = u is null ? "" : string.Join(" ", u.ByLayer.Select(kv => kv.Key + "=" + kv.Value));
        UsageText.Text = UxText.Get("UxCode_Combo_UsagePrefix") + (u?.Modules ?? 0) + UxText.Get("UxCode_Combo_SepAssets") + (u?.Assets ?? 0) + " · by_origin " +
            (u?.ByOrigin ?? "") + UxText.Get("UxCode_Combo_UsageBorrowed") + (u?.Borrowed ?? "") + " · references " + (u?.References ?? 0) +
            UxText.Get("UxCode_Combo_ByPackPrefix") + byPackText + UxText.Get("UxCode_Combo_ByLayerPrefix") + byLayerText;
        foreach (var kv in u?.ModulesBorrowed ?? Array.Empty<ComboBorrowedModule>())
            sb.AppendLine(kv.Module + " ← " + kv.From + " · " + kv.Mode + " · why: " + kv.Why);
        if (sb.Length > 0) UsageText.Text += UxText.Get("UxCode_Combo_BorrowedWhyHeading") + sb.ToString();
        GapsSummaryText.Text = UxText.Get("UxCode_Combo_GapsPrefix") + r.GapCount + UxText.Get("UxCode_Combo_GapCountSuffix") + (r.GapCount == 0 ? UxText.Get("UxCode_Combo_GapsNoneSuffix") : UxText.Get("UxCode_Combo_GapsIllegalSuffix"));
        GapsList.Items.Clear();
        foreach (var g in r.Gaps)
            GapsList.Items.Add(g.Kind + " · " + g.Target + " · " + g.Detail + " · fix: " + g.Fix);
    }

    private void RenderSide(ComboWorkbenchDoc d)
    {
        var m = d.Materialized;
        if (m is null)
        {
            MaterializeStatusText.Text = UxText.Get("UxCode_Combo_NotMaterialized");
        }
        else
        {
            EvidenceDrawer.Show(UxText.Get("UxCode_Combo_MaterializedPrefix") + m.Package + " · " + m.Path + " · pipeline " + m.Pipeline +
                " · package_digest=" + m.Digest + " · combo_digest=" + m.ComboDigest);
            MaterializeStatusText.Text = UxText.Get("UxCode_Combo_MaterializedPrefix") + m.Package + " · " + m.Path + " · pipeline " + m.Pipeline;
        }
        var o = d.OrderRef;
        if (o is not null)
        {
            _vm.LastOrderId = o.OrderId;
            OrderStatusText.Text = UxText.Get("UxCode_Combo_CreatedOrderDraft") + _vm.LastOrderId + "@r" + o.Revision + UxText.Get("UxCode_Combo_NotReleasedNotRunSuffix");
            EvidenceDrawer.Show(UxText.Get("UxCode_Combo_OrderAddressPrefix") + o.Address + " · selection_digest=" + o.SelectionDigest +
                " · combo_digest=" + o.ComboDigest);
            OrderLinkText.Text = UxText.Get("UxCode_Combo_OrderAddressPrefix") + o.Address;
            RecipeLinkText.Text = UxText.Get("UxCode_Combo_RecipeCardLinkedHint");
        }
        else
        {
            OrderLinkText.Text = UxText.Get("UxCode_Combo_OrderAddressMissing");
            RecipeLinkText.Text = UxText.Get("UxCode_Combo_RecipeCardHint");
        }
    }

    private void OnPreview(object sender, RoutedEventArgs e)
    {
        var svc = _svc.ComboWorkbenches;
        if (svc is null || _vm.Id.Length == 0) { MaterializeStatusText.Text = UxText.Get("UxCode_Combo_SaveReopenFirst"); return; }
        var res = svc.PreviewMaterialize(_vm.Id, PackageNameBox.Text ?? "");
        if (!res.Ok) { MaterializeStatusText.Text = UxText.Get("UxCode_Combo_PreviewRejected") + Err(res); FilesList.Items.Clear(); return; }
        var p = ComboWorkbenchParser.PreviewMaterialize(res);
        var evidence = UxText.Get("UxCode_Combo_DryRunPreviewPrefix") + (p?.Package ?? "") + " · pipeline=" + (p?.Pipeline ?? "") +
            UxText.Get("UxCode_Combo_DryRunFilesPrefix") + (p?.Files ?? 0) + UxText.Get("UxCode_Combo_FilesToWrite") + (p?.WillWrite ?? 0) + " · references " + (p?.References ?? 0) +
            UxText.Get("UxCode_Combo_DryRunLegalDigestPrefix") + (p?.ComboDigest ?? "") + UxText.Get("UxCode_Combo_CloseParen");
        EvidenceDrawer.Show(evidence);
        MaterializeStatusText.Text = UxText.Get("UxCode_Combo_DryRunPreviewPrefix") + (p?.Package ?? "") + " · pipeline=" + (p?.Pipeline ?? "") +
            UxText.Get("UxCode_Combo_DryRunFilesPrefix") + (p?.Files ?? 0) + UxText.Get("UxCode_Combo_FilesToWrite") + (p?.WillWrite ?? 0) + " · references " + (p?.References ?? 0);
        FilesList.Items.Clear();
        if (p is not null) foreach (var x in p.Paths) FilesList.Items.Add(x);
    }

    private void OnMaterialize(object sender, RoutedEventArgs e)
    {
        var svc = _svc.ComboWorkbenches;
        if (svc is null || _vm.Id.Length == 0) { MaterializeStatusText.Text = UxText.Get("UxCode_Combo_SaveReopenFirst"); return; }
        if (ConfirmWriteCheck.IsChecked != true) { MaterializeStatusText.Text = UxText.Get("UxCode_Combo_MaterializeConfirmRequired"); return; }
        var res = svc.Materialize(_vm.Id, _vm.Doc?.Revision ?? 0, PackageNameBox.Text ?? "", _vm.Compat?.Id ?? "", true);
        if (!res.Ok) { MaterializeStatusText.Text = UxText.Get("UxCode_Combo_MaterializeFailed") + Err(res); return; }
        var p = ComboWorkbenchParser.Materialize(res);
        var evidence = UxText.Get("UxCode_Combo_MaterializedPrefix") + (p?.Package ?? "") + " · " + (p?.Path ?? "") + " · pipeline " + (p?.Pipeline ?? "") +
            UxText.Get("UxCode_Combo_MaterializedWrittenPrefix") + (p?.Written ?? 0) + UxText.Get("UxCode_Combo_WrittenPackageDigest") + (p?.PackageDigest ?? "") + " · registered=" + (p?.Registered ?? "");
        EvidenceDrawer.Show(evidence);
        MaterializeStatusText.Text = UxText.Get("UxCode_Combo_MaterializedPrefix") + (p?.Package ?? "") + " · " + (p?.Path ?? "") + " · pipeline " + (p?.Pipeline ?? "") +
            UxText.Get("UxCode_Combo_MaterializedWrittenPrefix") + (p?.Written ?? 0) + " · registered=" + (p?.Registered ?? "");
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
        if (svc is null || _vm.Id.Length == 0) { OrderStatusText.Text = UxText.Get("UxCode_Combo_SaveReopenValidFirst"); return; }
        if (ConfirmOrderCheck.IsChecked != true) { OrderStatusText.Text = UxText.Get("UxCode_Combo_OrderConfirmRequired"); return; }
        var res = svc.CreateOrder(_vm.Id, _vm.Doc?.Revision ?? 0, OrderIdBox.Text ?? "", TitleBox.Text ?? "", PatchPathBox.Text ?? "", _vm.Compat?.Id ?? "", true);
        if (!res.Ok) { OrderStatusText.Text = UxText.Get("UxCode_Combo_CreateOrderFailed") + Err(res); return; }
        var o = ComboWorkbenchParser.CreateOrder(res);
        _vm.LastOrderId = o?.OrderId ?? "";
        var evidence = UxText.Get("UxCode_Combo_CreatedOrderDraftPoId") + _vm.LastOrderId + " · state=" + (o?.OrderState ?? "") +
            UxText.Get("UxCode_Combo_DraftNotReleasedDigest") + (o?.ComboDigest ?? "");
        EvidenceDrawer.Show(evidence + " · selection_digest=" + (o?.SelectionDigest ?? ""));
        OrderStatusText.Text = UxText.Get("UxCode_Combo_CreatedOrderDraftPoId") + _vm.LastOrderId + " · state=" + (o?.OrderState ?? "");
        OrderLinkText.Text = UxText.Get("UxCode_Combo_OrderAddressPrefix") + (o?.OrderLink ?? "");
        var recipeId = o?.RecipeId ?? "";
        RecipeLinkText.Text = recipeId.Length > 0
            ? UxText.Get("UxCode_Combo_RecipeCardEntryPrefix") + recipeId + UxText.Get("UxCode_Combo_RecipeRootSuffix")
            : UxText.Get("UxCode_Combo_RecipeCardAbsent");
        if (o?.Workbench is not null) SetDoc(o.Workbench);
        RefreshList();
    }

    private void OnOpenOrder(object sender, RoutedEventArgs e)
    {
        var svc = _svc.ComboWorkbenches;
        if (svc is null || _vm.LastOrderId.Length == 0) { OrderStatusText.Text = UxText.Get("UxCode_Combo_NoOrderToOpen"); return; }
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
        CompatSummaryText.Text = UxText.Get("UxCode_Combo_NoCompatReportHint");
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
        CompatSummaryText.Text = UxText.Get("UxCode_Combo_CompatReportTitle") + rep.Id + " · state=" + state + " · fresh=" + fresh +
            " · hard=" + (s?.Hard ?? 0) + " · soft=" + (s?.Soft ?? 0) + " · info=" + (s?.Info ?? 0) +
            " · acked=" + (s?.Acked ?? 0) + " · soft_unacked=" + (s?.SoftUnacked ?? 0) +
            " · can_materialize=" + (s?.CanMaterialize ?? "") + " · can_create_order=" + (s?.CanCreateOrder ?? "") +
            (state == "blocked" ? UxText.Get("UxCode_Combo_CompatBlockedSuffix") :
             state == "warn" ? UxText.Get("UxCode_Combo_CompatWarnSuffix") :
             state == "stale" ? UxText.Get("UxCode_Combo_CompatStaleSuffix") : UxText.Get("UxCode_Combo_CompatPassedSuffix"));
        CompatIdText.Text = "report_digest=" + rep.ReportDigest + UxText.Get("UxCode_Combo_BoundWorkbench") + (rep.WorkbenchRef?.WorkbenchId ?? "") +
            "@r" + (rep.WorkbenchRef?.WorkbenchRevision ?? 0) + " · combo_digest=" + (rep.WorkbenchRef?.ComboDigest ?? "") +
            (rep.StaleReason.Length > 0 ? " · stale_reason=" + rep.StaleReason : "");
        bool can = fresh == "true" && state == "ok" && (s?.CanMaterializeIsTrue ?? false);
        SetGateButtons(can, can && (s?.CanCreateOrderIsTrue ?? false));
        RenderCompatFindings();
        CompatCoverageList.Items.Clear();
        if (rep.DeliveryCoverage.Count == 0) { CompatCoverageText.Text = UxText.Get("UxCode_Combo_CoverageNone"); }
        else
        {
            CompatCoverageText.Text = UxText.Get("UxCode_Combo_CoverageTitle") + string.Join(" · ", rep.DeliveryCoverage.Select(x => x.Form + "=" + x.Status));
            foreach (var c in rep.DeliveryCoverage)
                CompatCoverageList.Items.Add(c.Form + " · " + c.Status + UxText.Get("UxCode_Combo_CoverageSource") + c.SourcesJson +
                    UxText.Get("UxCode_Combo_CoverageGaps") + c.GapsJson);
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
        CompatStatusText.Text = UxText.Get("UxCode_Combo_FindingsShowing") + _vm.CompatFindings.Count + " / " + _vm.Compat.FindingsCount +
            UxText.Get("UxCode_Combo_FindingsCountFilter") + (_vm.CompatFilter.Length == 0 ? UxText.Get("UxCode_Combo_All") : _vm.CompatFilter) + UxText.Get("UxCode_Combo_FindingsFilterSuffix");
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
        CompatFindingDetailText.Text = UxText.Get("UxCode_Combo_BracketOpen") + severity + UxText.Get("UxCode_Combo_BracketClose") + f.Id + " · " + f.Code + " · " + f.Category +
            UxText.Get("UxCode_Combo_FindingPathPrefix") + f.Path + " · target=" + f.Target +
            UxText.Get("UxCode_Combo_FindingReasonPrefix") + f.Message +
            UxText.Get("UxCode_Combo_FindingFixPrefix") + f.Fix +
            UxText.Get("UxCode_Combo_FindingEvidencePrefix") + EvSummary(f) +
            UxText.Get("UxCode_Combo_GapsV614Prefix") + f.GapsJson;
    }

    private void OnCompatRegen(object sender, RoutedEventArgs e)
    {
        var svc = _svc.ComboWorkbenches;
        if (svc is null || _vm.Id.Length == 0) { CompatStatusText.Text = UxText.Get("UxCode_Combo_SaveReopenBeforeCompat"); return; }
        var res = svc.Compat(_vm.Id);
        if (!res.Ok) { CompatStatusText.Text = UxText.Get("UxCode_Combo_GenerateFailed") + Err(res); ResetCompat(); return; }
        RenderCompat(ComboWorkbenchParser.Compat(res));
        CompatStatusText.Text = UxText.Get("UxCode_Combo_CompatGeneratedUnsaved");
    }

    private void OnCompatSave(object sender, RoutedEventArgs e)
    {
        var svc = _svc.ComboWorkbenches;
        if (svc is null || _vm.Id.Length == 0) { CompatStatusText.Text = UxText.Get("UxCode_Combo_SaveReopenBeforeSaveReport"); return; }
        if (ConfirmEditCheck.IsChecked != true) { CompatStatusText.Text = UxText.Get("UxCode_Combo_SaveCompatConfirm"); return; }
        var res = svc.CompatSave(_vm.Id, true);
        if (!res.Ok) { CompatStatusText.Text = UxText.Get("UxCode_Combo_SaveReportFailed") + Err(res); return; }
        RenderCompat(ComboWorkbenchParser.Compat(res));
        CompatStatusText.Text = UxText.Get("UxCode_Combo_ReportSaved") + (_vm.Compat?.Id ?? "") + UxText.Get("UxCode_Combo_ReportSavedSuffix");
    }

    private void OnCompatList(object sender, RoutedEventArgs e)
    {
        var svc = _svc.ComboWorkbenches;
        if (svc is null) return;
        var res = svc.CompatList();
        if (!res.Ok) { CompatStatusText.Text = UxText.Get("UxCode_Combo_ListOldReportsFailed") + Err(res); return; }
        CompatReportList.Items.Clear(); _compatIds.Clear();
        var list = ComboWorkbenchParser.CompatList(res);
        if (list is not null)
            foreach (var r in list.Reports)
            {
                _compatIds.Add(r.Id);
                CompatReportList.Items.Add(r.Id + " · r" + r.WorkbenchRevision + " · state=" + r.State + " · fresh=" + r.Fresh);
            }
        CompatStatusText.Text = UxText.Get("UxCode_Combo_SavedOldReportsPrefix") + _compatIds.Count + UxText.Get("UxCode_Combo_OldReportsCountSuffix");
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
        if (rid.Length == 0) { CompatStatusText.Text = UxText.Get("UxCode_Combo_OldReportIdRequired"); return; }
        var res = svc.CompatShow(rid);
        if (!res.Ok) { CompatStatusText.Text = UxText.Get("UxCode_Combo_ReopenReportFailed") + Err(res); return; }
        RenderCompat(ComboWorkbenchParser.Compat(res));
        CompatStatusText.Text = UxText.Get("UxCode_Combo_ReopenedOldReport") + rid + " · fresh=" + (_vm.Compat?.Fresh ?? "") + " · state=" + (_vm.Compat?.State ?? "") +
            UxText.Get("UxCode_Combo_StaleOldReportSuffix");
    }

    private void OnCompatAck(object sender, RoutedEventArgs e)
    {
        var svc = _svc.ComboWorkbenches;
        if (svc is null || _vm.Compat is null) { CompatStatusText.Text = UxText.Get("UxCode_Combo_RegenOrOpenCompat"); return; }
        var f = SelectedCompatFinding();
        if (f is null) { CompatStatusText.Text = UxText.Get("UxCode_Combo_SelectSoftFindingInList"); return; }
        var severity = f.Severity;
        if (severity != "soft") { CompatStatusText.Text = UxText.Get("UxCode_Combo_OnlySoftAck"); return; }
        if (CompatAckCheck.IsChecked != true) { CompatStatusText.Text = UxText.Get("UxCode_Combo_AckConfirmRequired"); return; }
        var res = svc.CompatAck(_vm.Compat.Id, f.Id, "local-user", true);
        if (!res.Ok) { CompatStatusText.Text = UxText.Get("UxCode_Combo_AckFailed") + Err(res); return; }
        var keep = CompatFindingsList.SelectedIndex;
        RenderCompat(ComboWorkbenchParser.Compat(res));
        if (keep >= 0 && keep < _vm.CompatFindings.Count) CompatFindingsList.SelectedIndex = keep;
        CompatStatusText.Text = UxText.Get("UxCode_Combo_AckRecorded") + f.Id + UxText.Get("UxCode_Combo_AckRecordedSuffix");
    }

    private void OnCompatLocate(object sender, RoutedEventArgs e)
    {
        var f = SelectedCompatFinding();
        if (f is null) { CompatStatusText.Text = UxText.Get("UxCode_Combo_SelectFindingFirst"); return; }
        var path = f.Path;
        CompatStatusText.Text = UxText.Get("UxCode_Combo_LocatePrefix") + path + " · target=" + f.Target + UxText.Get("UxCode_Combo_CompatFixSuffix") + f.Fix;
        if (path.StartsWith("selection.packs[", StringComparison.Ordinal)) PacksList.Focus(FocusState.Programmatic);
        else if (path.StartsWith("selection.modules[", StringComparison.Ordinal)) ModulesList.Focus(FocusState.Programmatic);
        else if (path.StartsWith("selection.assets[", StringComparison.Ordinal)) AssetsList.Focus(FocusState.Programmatic);
        else UnionList.Focus(FocusState.Programmatic);
    }
}
