using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using System.Text.Json.Nodes;

namespace NFStudio.App.Pages;

public sealed partial class IadePage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private readonly List<JsonObject> _documents = new();
    private readonly List<JsonObject> _blocks = new();
    private readonly List<JsonObject> _annotations = new();
    private readonly List<JsonObject> _hits = new();
    private const int SearchPageSize = 50;
    private string _lastSearch = "";
    private int _searchTotal;
    private int _searchOffset;

    public IadePage()
    {
        InitializeComponent();
        Loaded += (_, _) => Refresh();
    }

    private string? SelectedDocId =>
        DocList.SelectedIndex >= 0 && DocList.SelectedIndex < _documents.Count
            ? _documents[DocList.SelectedIndex]["id"]?.GetValue<string>() : null;

    private string? SelectedBlockId =>
        BlockList.SelectedIndex >= 0 && BlockList.SelectedIndex < _blocks.Count
            ? _blocks[BlockList.SelectedIndex]["id"]?.GetValue<string>() : null;

    private void SetStatus(string text) => StatusText.Text = text;

    private void OnImport(object sender, RoutedEventArgs e) => _ = ImportAsync();

    private async Task ImportAsync()
    {
        if (!_svc.Ensure()) { SetStatus(_svc.Error ?? "core 未加载"); return; }
        var picker = new Windows.Storage.Pickers.FileOpenPicker();
        foreach (var ext in new[] { ".md", ".markdown", ".txt", ".json", ".yaml", ".yml", ".csv", ".html", ".htm", ".docx", ".epub", ".pdf", ".png", ".jpg", ".jpeg" })
            picker.FileTypeFilter.Add(ext);
        WindowInterop.InitializePicker(picker, this);
        var file = await picker.PickSingleFileAsync();
        if (file is null) return;
        var response = _svc.IadeWorkspace.Require().ImportFile(file.Path);
        if (!response.Ok) { SetStatus(response.Error?.Code + ": " + response.Error?.Message); return; }
        Refresh();
        SelectDocById(response.Result?["document"]?["id"]?.GetValue<string>() ?? "");
        SetStatus("已导入：" + file.Name); // 放在刷新/选中之后：这两步都会覆盖状态栏
    }

    private async void OnImportFolder(object sender, RoutedEventArgs e)
    {
        try
        {
            if (!_svc.Ensure()) { SetStatus(_svc.Error ?? "core 未加载"); return; }
            var picker = new Windows.Storage.Pickers.FolderPicker();
            picker.FileTypeFilter.Add("*");
            WindowInterop.InitializePicker(picker, this);
            var folder = await picker.PickSingleFolderAsync();
            if (folder is null) return;
            var response = _svc.IadeWorkspace.Require().ImportFolder(folder.Path, RecursiveFolder.IsChecked == true);
            if (!response.Ok) { SetStatus(response.Error?.Code + ": " + response.Error?.Message); return; }
            var imported = response.Result?["imported"]?.GetValue<int>() ?? 0;
            var skipped = response.Result?["skipped"]?.GetValue<int>() ?? 0;
            var errors = response.Result?["errors"] as JsonArray;
            Refresh();
            SetStatus($"导入文件夹：新增 {imported}，跳过 {skipped}，失败 {errors?.Count ?? 0}");
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnImportFolder"); }
    }

    private void OnSample(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) { SetStatus(_svc.Error ?? "core 未加载"); return; }
        var text = "# IADE 示例\n\nQ3 revenue was 100, growth 10%.\n\nQ1 and Q2 are out of scope.";
        var response = _svc.IadeWorkspace.Require().ImportText("iade-sample.md", text);
        if (!response.Ok) { SetStatus(response.Error?.Code + ": " + response.Error?.Message); return; }
        Refresh();
        SelectDocById(response.Result?["document"]?["id"]?.GetValue<string>() ?? "");
        SetStatus("已导入示例；这是本地 demo，不是真实研究。");
    }

    private void OnRefresh(object sender, RoutedEventArgs e) => Refresh();

    private void OnRepair(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) { SetStatus(_svc.Error ?? "core 未加载"); return; }
        var response = _svc.IadeWorkspace.Require().Repair();
        if (!response.Ok) { SetStatus(response.Error?.Code + ": " + response.Error?.Message); return; }
        var rebuilt = response.Result?["rebuilt_blocks"]?.GetValue<int>() ?? 0;
        var missing = response.Result?["missing_objects"] as JsonArray;
        var orphans = response.Result?["orphan_annotations"] as JsonArray;
        Refresh(); // 先刷新列表：Refresh 会把状态栏改成统计行，修复结果必须写在它后面
        SetStatus($"修复：重建 {rebuilt} 个块缓存，缺失对象 {missing?.Count ?? 0}，孤儿标注 {orphans?.Count ?? 0}");
    }

    private void Refresh()
    {
        if (!_svc.Ensure()) { SetStatus(_svc.Error ?? "core 未加载"); return; }
        var response = _svc.IadeWorkspace.Require().List();
        if (!response.Ok) { SetStatus(response.Error?.Code + ": " + response.Error?.Message); return; }
        _documents.Clear();
        DocList.Items.Clear();
        if (response.Result?["documents"] is JsonArray docs)
        {
            foreach (var node in docs.OfType<JsonObject>())
            {
                _documents.Add(node);
                DocList.Items.Add((node["name"]?.GetValue<string>() ?? "document") + " · " + (node["id"]?.GetValue<string>() ?? ""));
            }
        }
        if (DocList.Items.Count > 0 && DocList.SelectedIndex < 0)
        {
            DocList.SelectedIndex = 0;
        }
        var stats = _svc.IadeWorkspace.Require().Stats();
        if (stats.Ok)
        {
            SetStatus($"文档 {stats.Result?["documents"]?.GetValue<int>() ?? _documents.Count} · 块 {stats.Result?["blocks"]?.GetValue<int>() ?? 0} · 标注 {stats.Result?["annotations"]?.GetValue<int>() ?? 0}（候选 {stats.Result?["candidates"]?.GetValue<int>() ?? 0} / 接受 {stats.Result?["accepted"]?.GetValue<int>() ?? 0} / 拒绝 {stats.Result?["rejected"]?.GetValue<int>() ?? 0}）");
        }
        else
        {
            SetStatus($"文档 {_documents.Count} 篇");
        }
    }

    private void SelectBlockById(string id)
    {
        var index = _blocks.FindIndex(b => b["id"]?.GetValue<string>() == id);
        if (index >= 0) BlockList.SelectedIndex = index;
    }

    private void SelectDocById(string id)
    {
        var index = _documents.FindIndex(d => d["id"]?.GetValue<string>() == id);
        if (index >= 0) DocList.SelectedIndex = index;
    }

    private void OnDocSelected(object sender, SelectionChangedEventArgs e)
    {
        var id = SelectedDocId;
        if (id is null) return;
        var response = _svc.IadeWorkspace.Require().Open(id);
        if (!response.Ok) { SetStatus(response.Error?.Code + ": " + response.Error?.Message); return; }
        _blocks.Clear();
        BlockList.Items.Clear();
        if (response.Result?["blocks"] is JsonArray blocks)
        {
            foreach (var node in blocks.OfType<JsonObject>())
            {
                _blocks.Add(node);
                var text = node["text"]?.GetValue<string>() ?? "";
                BlockList.Items.Add("[" + (node["kind"]?.GetValue<string>() ?? "?") + "] " + (text.Length > 120 ? text[..120] + "…" : text));
            }
        }
        _annotations.Clear();
        AnnotationList.Items.Clear();
        if (response.Result?["annotations"] is JsonArray annotations)
        {
            foreach (var node in annotations.OfType<JsonObject>())
            {
                _annotations.Add(node);
                var status = node["review_status"]?.GetValue<string>() ?? "candidate";
                AnnotationList.Items.Add(status + " · " + (node["text"]?.GetValue<string>() ?? ""));
            }
        }
        DocTitleText.Text = response.Result?["document"]?["name"]?.GetValue<string>() ?? id;
        if (BlockList.Items.Count > 0) BlockList.SelectedIndex = 0;
        SetStatus($"已打开：{_blocks.Count} 块 / {_annotations.Count} 标注");
    }

    private void OnBlockSelected(object sender, SelectionChangedEventArgs e)
    {
        if (BlockList.SelectedIndex < 0 || BlockList.SelectedIndex >= _blocks.Count) return;
        BlockText.Text = _blocks[BlockList.SelectedIndex]["text"]?.GetValue<string>() ?? "";
        BlockMetaText.Text = SelectedBlockId ?? "";
    }

    private void OnSaveBlock(object sender, RoutedEventArgs e)
    {
        var doc = SelectedDocId;
        var block = SelectedBlockId;
        if (doc is null || block is null) return;
        var response = _svc.IadeWorkspace.Require().UpdateBlock(doc, block, BlockText.Text);
        SetStatus(response.Ok ? "块已保存" : (response.Error?.Code + ": " + response.Error?.Message));
        if (response.Ok) OnDocSelected(this, null!);
    }

    private void OnAnnotate(object sender, RoutedEventArgs e)
    {
        var doc = SelectedDocId;
        var block = SelectedBlockId;
        if (doc is null || block is null || string.IsNullOrWhiteSpace(AnnotationBox.Text)) return;
        var response = _svc.IadeWorkspace.Require().Annotate(doc, block, AnnotationBox.Text.Trim());
        SetStatus(response.Ok ? "标注已保存" : (response.Error?.Code + ": " + response.Error?.Message));
        if (response.Ok)
        {
            AnnotationBox.Text = "";
            OnDocSelected(this, null!);
        }
    }

    private async void OnDeleteDocument(object sender, RoutedEventArgs e)
    {
        try
        {
            var doc = SelectedDocId;
            if (doc is null) { SetStatus("先选择文档"); return; }
            var dialog = new ContentDialog
            {
                Title = "删除文档？",
                Content = "文档、语义块、标注和相关审阅状态会被删除；源对象在无其他引用时也会清理。",
                PrimaryButtonText = "删除",
                CloseButtonText = "取消",
                DefaultButton = ContentDialogButton.Close,
                XamlRoot = (App.MainWindow?.Content as FrameworkElement)?.XamlRoot
            };
            if (await dialog.ShowAsync() != ContentDialogResult.Primary) return;
            var response = _svc.IadeWorkspace.Require().DeleteDocument(doc);
            SetStatus(response.Ok ? "文档已删除" : (response.Error?.Code + ": " + response.Error?.Message));
            if (response.Ok) Refresh();
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnDeleteDocument"); }
    }

    private void OnAnnotationSelected(object sender, SelectionChangedEventArgs e)
    {
        if (AnnotationList.SelectedIndex < 0 || AnnotationList.SelectedIndex >= _annotations.Count) return;
        AnnotationBox.Text = _annotations[AnnotationList.SelectedIndex]["text"]?.GetValue<string>() ?? "";
    }

    private void ReviewSelected(string decision)
    {
        if (AnnotationList.SelectedIndex < 0 || AnnotationList.SelectedIndex >= _annotations.Count) return;
        var id = _annotations[AnnotationList.SelectedIndex]["id"]?.GetValue<string>();
        if (id is null) return;
        var response = _svc.IadeWorkspace.Require().ReviewAnnotation(id, decision);
        SetStatus(response.Ok ? (decision == "accept" ? "候选已接受" : "候选已拒绝") : (response.Error?.Code + ": " + response.Error?.Message));
        if (response.Ok) OnDocSelected(this, null!);
    }

    private void OnAcceptAnnotation(object sender, RoutedEventArgs e) => ReviewSelected("accept");

    private void OnRejectAnnotation(object sender, RoutedEventArgs e) => ReviewSelected("reject");

    private void OnUpdateAnnotation(object sender, RoutedEventArgs e)
    {
        if (AnnotationList.SelectedIndex < 0 || AnnotationList.SelectedIndex >= _annotations.Count) return;
        var id = _annotations[AnnotationList.SelectedIndex]["id"]?.GetValue<string>();
        if (id is null || string.IsNullOrWhiteSpace(AnnotationBox.Text)) return;
        var response = _svc.IadeWorkspace.Require().UpdateAnnotation(id, AnnotationBox.Text.Trim());
        SetStatus(response.Ok ? "标注已更新" : (response.Error?.Code + ": " + response.Error?.Message));
        if (response.Ok) OnDocSelected(this, null!);
    }

    private void OnDeleteAnnotation(object sender, RoutedEventArgs e)
    {
        if (AnnotationList.SelectedIndex < 0 || AnnotationList.SelectedIndex >= _annotations.Count) return;
        var id = _annotations[AnnotationList.SelectedIndex]["id"]?.GetValue<string>();
        if (id is null) return;
        var response = _svc.IadeWorkspace.Require().DeleteAnnotation(id);
        SetStatus(response.Ok ? "标注已删除" : (response.Error?.Code + ": " + response.Error?.Message));
        if (response.Ok) OnDocSelected(this, null!);
    }

    private void OnSearch(object sender, RoutedEventArgs e)
    {
        var query = SearchBox.Text.Trim();
        if (query.Length == 0) return;
        _lastSearch = query;
        _searchOffset = 0;
        LoadSearchPage();
    }

    private void OnNextSearchPage(object sender, RoutedEventArgs e)
    {
        if (_lastSearch.Length == 0 || _searchOffset + SearchPageSize >= _searchTotal) return;
        _searchOffset += SearchPageSize;
        LoadSearchPage();
    }

    private void LoadSearchPage()
    {
        var response = _svc.IadeWorkspace.Require().Search(_lastSearch, SearchPageSize, _searchOffset);
        HitsList.Items.Clear();
        _hits.Clear();
        if (!response.Ok) { SetStatus(response.Error?.Code + ": " + response.Error?.Message); return; }
        var n = 0;
        if (response.Result?["hits"] is JsonArray hits)
        {
            foreach (var node in hits.OfType<JsonObject>())
            {
                n++;
                _hits.Add(node);
                HitsList.Items.Add((node["name"]?.GetValue<string>() ?? "?") + " · " + (node["text"]?.GetValue<string>() ?? ""));
            }
        }
        _searchTotal = response.Result?["total"]?.GetValue<int>() ?? n;
        if (_searchTotal == 0) SetStatus("命中 0 个块");
        else if (_searchOffset + n < _searchTotal) SetStatus($"显示 {_searchOffset + 1}-{_searchOffset + n}/{_searchTotal} 个命中（可下一页）");
        else SetStatus($"显示 {_searchOffset + 1}-{_searchOffset + n}/{_searchTotal} 个命中（已到末页）");
    }

    private async void OnBackup(object sender, RoutedEventArgs e)
    {
        try
        {
            if (!_svc.Ensure()) { SetStatus(_svc.Error ?? "core 未加载"); return; }
            var picker = new Windows.Storage.Pickers.FileSavePicker
            {
                SuggestedFileName = "iade-backup.zip"
            };
            picker.FileTypeChoices.Add("IADE 备份", new List<string> { ".zip" });
            WindowInterop.InitializePicker(picker, this);
            var file = await picker.PickSaveFileAsync();
            if (file is null) return;
            var response = _svc.IadeWorkspace.Require().Backup(file.Path);
            SetStatus(response.Ok ? "备份已写入：" + file.Path : (response.Error?.Code + ": " + response.Error?.Message));
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnBackup"); }
    }

    private async void OnRestoreBackup(object sender, RoutedEventArgs e)
    {
        try
        {
            if (!_svc.Ensure()) { SetStatus(_svc.Error ?? "core 未加载"); return; }
            var picker = new Windows.Storage.Pickers.FileOpenPicker();
            picker.FileTypeFilter.Add(".zip");
            WindowInterop.InitializePicker(picker, this);
            var file = await picker.PickSingleFileAsync();
            if (file is null) return;
            var dialog = new ContentDialog
            {
                Title = "恢复 IADE 备份？",
                Content = "当前 IADE 工作区会被备份内容替换。此操作可逆仅在本机旧目录保留时成立。",
                PrimaryButtonText = "恢复",
                CloseButtonText = "取消",
                DefaultButton = ContentDialogButton.Close,
                XamlRoot = (App.MainWindow?.Content as FrameworkElement)?.XamlRoot
            };
            if (await dialog.ShowAsync() != ContentDialogResult.Primary) return;
            var response = _svc.IadeWorkspace.Require().Restore(file.Path, true);
            SetStatus(response.Ok ? "已恢复：" + file.Name : (response.Error?.Code + ": " + response.Error?.Message));
            if (response.Ok) Refresh();
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnRestoreBackup"); }
    }

    private async void OnImportCcosResult(object sender, RoutedEventArgs e)
    {
        try
        {
            if (!_svc.Ensure()) { SetStatus(_svc.Error ?? "core 未加载"); return; }
            var picker = new Windows.Storage.Pickers.FileOpenPicker();
            picker.FileTypeFilter.Add(".json");
            WindowInterop.InitializePicker(picker, this);
            var file = await picker.PickSingleFileAsync();
            if (file is null) return;
            var response = _svc.IadeWorkspace.Require().ImportCcosResult(file.Path);
            if (!response.Ok) { SetStatus(response.Error?.Code + ": " + response.Error?.Message); return; }
            var imported = response.Result?["imported"]?.GetValue<int>() ?? 0;
            var candidates = response.Result?["candidates"]?.GetValue<int>() ?? 0;
            var conflicts = response.Result?["conflicts"] as JsonArray;
            SetStatus($"CCOS 结果：候选 {imported}/{candidates}，冲突 {conflicts?.Count ?? 0}；均需人审");
            Refresh();
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnImportCcosResult"); }
    }

    private async void OnVerifyCatalog(object sender, RoutedEventArgs e)
    {
        try
        {
            if (!_svc.Ensure()) { SetStatus(_svc.Error ?? "core 未加载"); return; }
            var picker = new Windows.Storage.Pickers.FileOpenPicker();
            picker.FileTypeFilter.Add(".json");
            WindowInterop.InitializePicker(picker, this);
            var file = await picker.PickSingleFileAsync();
            if (file is null) return;
            var response = _svc.IadeWorkspace.Require().VerifyCatalog(file.Path);
            SetStatus(response.Ok ? ("资产目录校验通过：" + (response.Result?["assets"]?.GetValue<int>() ?? 0) + " 项") : (response.Error?.Code + ": " + response.Error?.Message));
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnVerifyCatalog"); }
    }

    private async void OnExportCatalog(object sender, RoutedEventArgs e)
    {
        try
        {
            if (!_svc.Ensure()) { SetStatus(_svc.Error ?? "core 未加载"); return; }
            var picker = new Windows.Storage.Pickers.FileSavePicker { SuggestedFileName = "catalog.json" };
            picker.FileTypeChoices.Add("IADE 资产目录", new List<string> { ".json" });
            WindowInterop.InitializePicker(picker, this);
            var file = await picker.PickSaveFileAsync();
            if (file is null) return;
            var response = _svc.IadeWorkspace.Require().ExportCatalog(file.Path);
            SetStatus(response.Ok ? "资产目录已导出：" + file.Path : (response.Error?.Code + ": " + response.Error?.Message));
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnExportCatalog"); }
    }

    private async void OnCreateCcosTask(object sender, RoutedEventArgs e)
    {
        try
        {
            if (!_svc.Ensure()) { SetStatus(_svc.Error ?? "core 未加载"); return; }
            var doc = SelectedDocId;
            if (doc is null) { SetStatus("先选择文档"); return; }
            var picker = new Windows.Storage.Pickers.FolderPicker();
            picker.FileTypeFilter.Add("*");
            WindowInterop.InitializePicker(picker, this);
            var folder = await picker.PickSingleFolderAsync();
            if (folder is null) return;
            var block = SelectedBlockId;
            var response = _svc.IadeWorkspace.Require().CreateCcosTask(doc, folder.Path, block is null ? null : new[] { block });
            if (!response.Ok) { SetStatus(response.Error?.Code + ": " + response.Error?.Message); return; }
            var path = response.Result?["path"]?.GetValue<string>() ?? "";
            SetStatus("CCOS 任务已导出：" + path);
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnCreateCcosTask"); }
    }

    private async void OnCreateAsset(object sender, RoutedEventArgs e)
    {
        try
        {
            if (!_svc.Ensure()) { SetStatus(_svc.Error ?? "core 未加载"); return; }
            var doc = SelectedDocId;
            if (doc is null) { SetStatus("先选择文档"); return; }
            var picker = new Windows.Storage.Pickers.FolderPicker();
            picker.FileTypeFilter.Add("*");
            WindowInterop.InitializePicker(picker, this);
            var folder = await picker.PickSingleFolderAsync();
            if (folder is null) return;
            var block = SelectedBlockId;
            var response = _svc.IadeWorkspace.Require().CreateAsset(doc, folder.Path, block is null ? null : new[] { block });
            if (!response.Ok) { SetStatus(response.Error?.Code + ": " + response.Error?.Message); return; }
            var path = response.Result?["path"]?.GetValue<string>() ?? "";
            SetStatus("资产已导出：" + path);
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnCreateAsset"); }
    }

    private async void OnVerifyAsset(object sender, RoutedEventArgs e)
    {
        try
        {
            if (!_svc.Ensure()) { SetStatus(_svc.Error ?? "core 未加载"); return; }
            var picker = new Windows.Storage.Pickers.FileOpenPicker();
            picker.FileTypeFilter.Add(".json");
            WindowInterop.InitializePicker(picker, this);
            var file = await picker.PickSingleFileAsync();
            if (file is null) return;
            var response = _svc.IadeWorkspace.Require().VerifyAsset(file.Path);
            SetStatus(response.Ok ? "资产校验通过" : (response.Error?.Code + ": " + response.Error?.Message));
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnVerifyAsset"); }
    }

    private async void OnExportAnnotations(object sender, RoutedEventArgs e)
    {
        try
        {
            if (!_svc.Ensure()) { SetStatus(_svc.Error ?? "core 未加载"); return; }
            var picker = new Windows.Storage.Pickers.FileSavePicker { SuggestedFileName = "iade-annotations.csv" };
            picker.FileTypeChoices.Add("标注 CSV", new List<string> { ".csv" });
            WindowInterop.InitializePicker(picker, this);
            var file = await picker.PickSaveFileAsync();
            if (file is null) return;
            var response = _svc.IadeWorkspace.Require().ExportAnnotations(file.Path, SelectedDocId);
            SetStatus(response.Ok ? "标注已导出：" + file.Path : (response.Error?.Code + ": " + response.Error?.Message));
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnExportAnnotations"); }
    }

    private async void OnExportSync(object sender, RoutedEventArgs e)
    {
        try
        {
            if (!_svc.Ensure()) { SetStatus(_svc.Error ?? "core 未加载"); return; }
            var picker = new Windows.Storage.Pickers.FileSavePicker { SuggestedFileName = "iade-sync.json" };
            picker.FileTypeChoices.Add("IADE 同步包", new List<string> { ".json" });
            WindowInterop.InitializePicker(picker, this);
            var file = await picker.PickSaveFileAsync();
            if (file is null) return;
            var response = _svc.IadeWorkspace.Require().ExportSync(file.Path);
            SetStatus(response.Ok ? "同步包已写入：" + file.Path : (response.Error?.Code + ": " + response.Error?.Message));
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnExportSync"); }
    }

    private async void OnImportSync(object sender, RoutedEventArgs e)
    {
        try
        {
            if (!_svc.Ensure()) { SetStatus(_svc.Error ?? "core 未加载"); return; }
            var picker = new Windows.Storage.Pickers.FileOpenPicker();
            picker.FileTypeFilter.Add(".json");
            WindowInterop.InitializePicker(picker, this);
            var file = await picker.PickSingleFileAsync();
            if (file is null) return;
            var response = _svc.IadeWorkspace.Require().ImportSync(file.Path);
            if (!response.Ok) { SetStatus(response.Error?.Code + ": " + response.Error?.Message); return; }
            var conflicts = response.Result?["conflicts"] as JsonArray;
            if (conflicts is { Count: > 0 })
            {
                var dialog = new ContentDialog
                {
                    Title = "同步冲突",
                    Content = $"有 {conflicts.Count} 篇文档正文摘要不同。默认保留本地；是否改为覆盖本地？",
                    PrimaryButtonText = "覆盖冲突",
                    SecondaryButtonText = "保留本地",
                    CloseButtonText = "取消",
                    DefaultButton = ContentDialogButton.Secondary,
                    XamlRoot = (App.MainWindow?.Content as FrameworkElement)?.XamlRoot
                };
                if (await dialog.ShowAsync() == ContentDialogResult.Primary)
                {
                    var overwrite = _svc.IadeWorkspace.Require().ImportSync(file.Path, "overwrite");
                    if (!overwrite.Ok) { SetStatus(overwrite.Error?.Code + ": " + overwrite.Error?.Message); return; }
                    response = overwrite;
                }
            }
            var imported = response.Result?["imported"]?.GetValue<int>() ?? 0;
            var skipped = response.Result?["skipped"]?.GetValue<int>() ?? 0;
            var overwritten = response.Result?["overwritten"]?.GetValue<int>() ?? 0;
            SetStatus($"同步导入：新增 {imported}，跳过 {skipped}，覆盖 {overwritten}，冲突 {conflicts?.Count ?? 0}");
            Refresh();
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnImportSync"); }
    }

    private void OnHitSelected(object sender, SelectionChangedEventArgs e)
    {
        if (HitsList.SelectedIndex < 0 || HitsList.SelectedIndex >= _hits.Count) return;
        var hit = _hits[HitsList.SelectedIndex];
        var docId = hit["document_id"]?.GetValue<string>();
        var blockId = hit["block_id"]?.GetValue<string>();
        if (docId is null) return;
        SelectDocById(docId);
        if (blockId is not null) SelectBlockById(blockId);
    }

    private async void OnVerify(object sender, RoutedEventArgs e)
    {
        try
        {
            if (!_svc.Ensure()) { ReceiptStatusText.Text = _svc.Error; return; }
            var picker = new Windows.Storage.Pickers.FileOpenPicker();
            picker.FileTypeFilter.Add(".json");
            WindowInterop.InitializePicker(picker, this);
            var file = await picker.PickSingleFileAsync();
            if (file is null) return;
            try
            {
                var receipt = JsonNode.Parse(await File.ReadAllTextAsync(file.Path)) as JsonObject;
                if (receipt is null) { ReceiptStatusText.Text = "回执不是 JSON object"; return; }
                var response = _svc.IadeWorkspace.Require().VerifyReceipt(receipt);
                ReceiptStatusText.Text = response.Ok ? "验签通过" : (response.Error?.Code + ": " + response.Error?.Message);
            }
            catch (Exception ex)
            {
                ReceiptStatusText.Text = "读取失败：" + ex.Message;
            }
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnVerify"); }
    }

    private void OnCreate(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) { ReceiptStatusText.Text = _svc.Error; return; }
        var response = _svc.IadeWorkspace.Require().CreateReceipt(SubjectBox.Text.Trim(), OperationBox.Text.Trim(), ActorBox.Text.Trim());
        ReceiptStatusText.Text = response.Ok ? "已生成本机回执" : (response.Error?.Code + ": " + response.Error?.Message);
    }

    private void OnOpenWorkbench(object sender, RoutedEventArgs e) => Frame?.Navigate(typeof(WorkbenchPage), ServiceGraph.Current);

    private async void OnRenameDocument(object sender, RoutedEventArgs e)
    {
        try
        {
            var id = SelectedDocId;
            if (id is null) { SetStatus("先选文档"); return; }
            var current = _documents.FirstOrDefault(d => d["id"]?.GetValue<string>() == id)?["name"]?.GetValue<string>() ?? "";
            var box = new TextBox { Text = current, PlaceholderText = "文档名" };
            var dialog = new ContentDialog { Title = "重命名文档", Content = box, PrimaryButtonText = "保存", CloseButtonText = "取消", XamlRoot = XamlRoot };
            if (await dialog.ShowAsync() != ContentDialogResult.Primary) return;
            var name = box.Text.Trim();
            if (name.Length == 0) { SetStatus("文档名不能为空"); return; }
            var response = _svc.IadeWorkspace.Require().RenameDocument(id, name);
            SetStatus(response.Ok ? "文档已改名：" + name : (response.Error?.Code + ": " + response.Error?.Message));
            if (response.Ok) Refresh();
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnRenameDocument"); }
    }
}
