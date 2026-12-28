using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core.Domain.Iade;

namespace NFStudio.App.Pages;

public sealed partial class IadePage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private readonly IadePageViewModel _vm = new();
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
        DocList.SelectedIndex >= 0 && DocList.SelectedIndex < _vm.Documents.Count
            ? _vm.Documents[DocList.SelectedIndex].Id : null;

    private string? SelectedBlockId =>
        BlockList.SelectedIndex >= 0 && BlockList.SelectedIndex < _vm.Blocks.Count
            ? _vm.Blocks[BlockList.SelectedIndex].Id : null;

    private void SetStatus(string text) => StatusText.Text = text;

    private void OnImport(object sender, RoutedEventArgs e) => _ = ImportAsync();

    private async Task ImportAsync()
    {
        if (!_svc.Ensure()) { SetStatus(_svc.Error ?? UxText.Get("UxCode_Iade_CoreNotLoaded")); return; }
        var picker = new Windows.Storage.Pickers.FileOpenPicker();
        foreach (var ext in new[] { ".md", ".markdown", ".txt", ".json", ".yaml", ".yml", ".csv", ".html", ".htm", ".docx", ".epub", ".pdf", ".png", ".jpg", ".jpeg" })
            picker.FileTypeFilter.Add(ext);
        WindowInterop.InitializePicker(picker, this);
        var file = await picker.PickSingleFileAsync();
        if (file is null) return;
        var response = _svc.IadeWorkspace.Require().ImportFile(file.Path);
        if (!response.Ok) { SetStatus(UxText.ErrorStatus(response.Error?.Code, response.Error?.Message, response.Error?.Fix)); return; }
        Refresh();
        SelectDocById(IadeViewParser.Import(response)?.DocumentId ?? "");
        SetStatus(UxText.Get("UxCode_Iade_ImportedPrefix") + file.Name); // 放在刷新/选中之后：这两步都会覆盖状态栏
    }

    private async void OnImportFolder(object sender, RoutedEventArgs e)
    {
        try
        {
            if (!_svc.Ensure()) { SetStatus(_svc.Error ?? UxText.Get("UxCode_Iade_CoreNotLoaded")); return; }
            var picker = new Windows.Storage.Pickers.FolderPicker();
            picker.FileTypeFilter.Add("*");
            WindowInterop.InitializePicker(picker, this);
            var folder = await picker.PickSingleFolderAsync();
            if (folder is null) return;
            var response = _svc.IadeWorkspace.Require().ImportFolder(folder.Path, RecursiveFolder.IsChecked == true);
            if (!response.Ok) { SetStatus(UxText.ErrorStatus(response.Error?.Code, response.Error?.Message, response.Error?.Fix)); return; }
            var importedView = IadeViewParser.FolderImport(response);
            var imported = importedView?.Imported ?? 0;
            var skipped = importedView?.Skipped ?? 0;
            var errors = importedView?.ErrorCount ?? 0;
            Refresh();
            SetStatus(UxText.Format("UxCode_Iade_FolderImportSummary", imported, skipped, errors));
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnImportFolder"); }
    }

    private void OnSample(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) { SetStatus(_svc.Error ?? UxText.Get("UxCode_Iade_CoreNotLoaded")); return; }
        var text = UxText.Get("UxCode_Iade_SampleDocument");
        var response = _svc.IadeWorkspace.Require().ImportText("iade-sample.md", text);
        if (!response.Ok) { SetStatus(UxText.ErrorStatus(response.Error?.Code, response.Error?.Message, response.Error?.Fix)); return; }
        Refresh();
        SelectDocById(IadeViewParser.Import(response)?.DocumentId ?? "");
        SetStatus(UxText.Get("UxCode_Iade_SampleImportedStatus"));
    }

    private void OnRefresh(object sender, RoutedEventArgs e) => Refresh();

    private void OnRepair(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) { SetStatus(_svc.Error ?? UxText.Get("UxCode_Iade_CoreNotLoaded")); return; }
        var response = _svc.IadeWorkspace.Require().Repair();
        if (!response.Ok) { SetStatus(UxText.ErrorStatus(response.Error?.Code, response.Error?.Message, response.Error?.Fix)); return; }
        var repaired = IadeViewParser.Repair(response);
        var rebuilt = repaired?.RebuiltBlocks ?? 0;
        var missing = repaired?.MissingObjects ?? 0;
        var orphans = repaired?.OrphanAnnotations ?? 0;
        Refresh(); // 先刷新列表：Refresh 会把状态栏改成统计行，修复结果必须写在它后面
        SetStatus(UxText.Format("UxCode_Iade_RepairSummary", rebuilt, missing, orphans));
    }

    private void Refresh()
    {
        if (!_svc.Ensure()) { SetStatus(_svc.Error ?? UxText.Get("UxCode_Iade_CoreNotLoaded")); return; }
        var response = _svc.IadeWorkspace.Require().List();
        if (!response.Ok) { SetStatus(UxText.ErrorStatus(response.Error?.Code, response.Error?.Message, response.Error?.Fix)); return; }
        var listing = IadeViewParser.Documents(response) ?? new IadeDocumentListView();
        _vm.AcceptDocuments(listing.Documents);
        DocList.Items.Clear();
        foreach (var doc in listing.Documents)
            DocList.Items.Add((doc.Name ?? "document") + " · " + (doc.Id ?? ""));
        if (DocList.Items.Count > 0 && DocList.SelectedIndex < 0)
        {
            DocList.SelectedIndex = 0;
        }
        var stats = _svc.IadeWorkspace.Require().Stats();
        if (stats.Ok)
        {
            var st = IadeViewParser.Stats(stats) ?? new IadeStatsView();
            SetStatus(UxText.Format("UxCode_Iade_StatsSummary", st.Documents ?? _vm.Documents.Count, st.Blocks ?? 0, st.Annotations ?? 0, st.Candidates ?? 0, st.Accepted ?? 0, st.Rejected ?? 0));
        }
        else
        {
            SetStatus(UxText.Format("UxCode_Iade_DocumentCountSummary", _vm.Documents.Count));
        }
    }

    private void SelectBlockById(string id)
    {
        var index = _vm.FindBlockIndex(id);
        if (index >= 0) BlockList.SelectedIndex = index;
    }

    private void SelectDocById(string id)
    {
        var index = _vm.FindDocumentIndex(id);
        if (index >= 0) DocList.SelectedIndex = index;
    }

    private void OnDocSelected(object sender, SelectionChangedEventArgs e)
    {
        var id = SelectedDocId;
        if (id is null) return;
        var response = _svc.IadeWorkspace.Require().Open(id);
        if (!response.Ok) { SetStatus(UxText.ErrorStatus(response.Error?.Code, response.Error?.Message, response.Error?.Fix)); return; }
        var open = IadeViewParser.Open(response) ?? new IadeOpenView();
        _vm.AcceptOpen(open);
        BlockList.Items.Clear();
        foreach (var block in open.Blocks)
        {
            var text = block.Text ?? "";
            BlockList.Items.Add("[" + (block.Kind ?? "?") + "] " + (text.Length > 120 ? text[..120] + "…" : text));
        }
        AnnotationList.Items.Clear();
        foreach (var annotation in open.Annotations)
        {
            var status = annotation.ReviewStatus ?? "candidate";
            AnnotationList.Items.Add(status + " · " + (annotation.Text ?? ""));
        }
        DocTitleText.Text = open.DocumentName ?? id;
        if (BlockList.Items.Count > 0) BlockList.SelectedIndex = 0;
        SetStatus(UxText.Format("UxCode_Iade_OpenSummary", _vm.Blocks.Count, _vm.Annotations.Count));
    }

    private void OnBlockSelected(object sender, SelectionChangedEventArgs e)
    {
        if (BlockList.SelectedIndex < 0 || BlockList.SelectedIndex >= _vm.Blocks.Count) return;
        BlockText.Text = _vm.Blocks[BlockList.SelectedIndex].Text ?? "";
        BlockMetaText.Text = SelectedBlockId ?? "";
    }

    private void OnSaveBlock(object sender, RoutedEventArgs e)
    {
        var doc = SelectedDocId;
        var block = SelectedBlockId;
        if (doc is null || block is null) return;
        var response = _svc.IadeWorkspace.Require().UpdateBlock(doc, block, BlockText.Text);
        SetStatus(response.Ok ? UxText.Get("UxCode_Iade_BlockSaved") : (UxText.ErrorStatus(response.Error?.Code, response.Error?.Message, response.Error?.Fix)));
        if (response.Ok) OnDocSelected(this, null!);
    }

    private void OnAnnotate(object sender, RoutedEventArgs e)
    {
        var doc = SelectedDocId;
        var block = SelectedBlockId;
        if (doc is null || block is null || string.IsNullOrWhiteSpace(AnnotationBox.Text)) return;
        var response = _svc.IadeWorkspace.Require().Annotate(doc, block, AnnotationBox.Text.Trim());
        SetStatus(response.Ok ? UxText.Get("UxCode_Iade_AnnotationSaved") : (UxText.ErrorStatus(response.Error?.Code, response.Error?.Message, response.Error?.Fix)));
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
            if (doc is null) { SetStatus(UxText.Get("UxCode_Iade_SelectDocumentFirst")); return; }
            var dialog = new ContentDialog
            {
                Title = UxText.Get("UxCode_Iade_DeleteDocumentTitle"),
                Content = UxText.Get("UxCode_Iade_DeleteDocumentContent"),
                PrimaryButtonText = UxText.Get("UxCode_Iade_DeleteButton"),
                CloseButtonText = UxText.Get("UxCode_Iade_CancelButton"),
                DefaultButton = ContentDialogButton.Close,
                XamlRoot = (App.MainWindow?.Content as FrameworkElement)?.XamlRoot
            };
            if (await dialog.ShowAsync() != ContentDialogResult.Primary) return;
            var response = _svc.IadeWorkspace.Require().DeleteDocument(doc);
            SetStatus(response.Ok ? UxText.Get("UxCode_Iade_DocumentDeleted") : (UxText.ErrorStatus(response.Error?.Code, response.Error?.Message, response.Error?.Fix)));
            if (response.Ok) Refresh();
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnDeleteDocument"); }
    }

    private void OnAnnotationSelected(object sender, SelectionChangedEventArgs e)
    {
        if (AnnotationList.SelectedIndex < 0 || AnnotationList.SelectedIndex >= _vm.Annotations.Count) return;
        AnnotationBox.Text = _vm.Annotations[AnnotationList.SelectedIndex].Text ?? "";
    }

    private void ReviewSelected(string decision)
    {
        if (AnnotationList.SelectedIndex < 0 || AnnotationList.SelectedIndex >= _vm.Annotations.Count) return;
        var id = _vm.Annotations[AnnotationList.SelectedIndex].Id;
        if (id is null) return;
        var response = _svc.IadeWorkspace.Require().ReviewAnnotation(id, decision);
        SetStatus(response.Ok ? (decision == "accept" ? UxText.Get("UxCode_Iade_CandidateAccepted") : UxText.Get("UxCode_Iade_CandidateRejected")) : (UxText.ErrorStatus(response.Error?.Code, response.Error?.Message, response.Error?.Fix)));
        if (response.Ok) OnDocSelected(this, null!);
    }

    private void OnAcceptAnnotation(object sender, RoutedEventArgs e) => ReviewSelected("accept");

    private void OnRejectAnnotation(object sender, RoutedEventArgs e) => ReviewSelected("reject");

    private void OnUpdateAnnotation(object sender, RoutedEventArgs e)
    {
        if (AnnotationList.SelectedIndex < 0 || AnnotationList.SelectedIndex >= _vm.Annotations.Count) return;
        var id = _vm.Annotations[AnnotationList.SelectedIndex].Id;
        if (id is null || string.IsNullOrWhiteSpace(AnnotationBox.Text)) return;
        var response = _svc.IadeWorkspace.Require().UpdateAnnotation(id, AnnotationBox.Text.Trim());
        SetStatus(response.Ok ? UxText.Get("UxCode_Iade_AnnotationUpdated") : (UxText.ErrorStatus(response.Error?.Code, response.Error?.Message, response.Error?.Fix)));
        if (response.Ok) OnDocSelected(this, null!);
    }

    private async void OnDeleteAnnotation(object sender, RoutedEventArgs e)
    {
        try
        {
            if (AnnotationList.SelectedIndex < 0 || AnnotationList.SelectedIndex >= _vm.Annotations.Count) return;
            var selected = _vm.Annotations[AnnotationList.SelectedIndex];
            var id = selected.Id;
            if (id is null) return;
            var preview = (selected.Text ?? "").Trim();
            if (preview.Length > 80) preview = preview[..80] + "…";
            var dialog = new ContentDialog
            {
                Title = UxText.Get("UxCode_Iade_DeleteAnnotationTitle"),
                Content = UxText.Format("UxCode_Iade_DeleteAnnotationContent", preview),
                PrimaryButtonText = UxText.Get("UxCode_Iade_DeleteButton"),
                CloseButtonText = UxText.Get("UxCode_Iade_CancelButton"),
                DefaultButton = ContentDialogButton.Close,
                XamlRoot = (App.MainWindow?.Content as FrameworkElement)?.XamlRoot
            };
            if (await dialog.ShowAsync() != ContentDialogResult.Primary) return;
            var response = _svc.IadeWorkspace.Require().DeleteAnnotation(id);
            SetStatus(response.Ok ? UxText.Get("UxCode_Iade_AnnotationDeleted") : (UxText.ErrorStatus(response.Error?.Code, response.Error?.Message, response.Error?.Fix)));
            if (response.Ok) OnDocSelected(this, null!);
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnDeleteAnnotation"); }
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
        _vm.ClearHits();
        if (!response.Ok) { SetStatus(UxText.ErrorStatus(response.Error?.Code, response.Error?.Message, response.Error?.Fix)); return; }
        var search = IadeViewParser.Search(response);
        var hits = search?.Hits ?? Array.Empty<IadeHitView>();
        _vm.AcceptHits(hits);
        foreach (var hit in hits)
            HitsList.Items.Add((hit.Name ?? "?") + " · " + (hit.Text ?? ""));
        var n = hits.Count;
        _searchTotal = search?.Total ?? n;
        if (_searchTotal == 0) SetStatus(UxText.Get("UxCode_Iade_SearchNoHits"));
        else if (_searchOffset + n < _searchTotal) SetStatus(UxText.Format("UxCode_Iade_SearchRangeMore", _searchOffset + 1, _searchOffset + n, _searchTotal));
        else SetStatus(UxText.Format("UxCode_Iade_SearchRangeLast", _searchOffset + 1, _searchOffset + n, _searchTotal));
    }

    private async void OnBackup(object sender, RoutedEventArgs e)
    {
        try
        {
            if (!_svc.Ensure()) { SetStatus(_svc.Error ?? UxText.Get("UxCode_Iade_CoreNotLoaded")); return; }
            var picker = new Windows.Storage.Pickers.FileSavePicker
            {
                SuggestedFileName = "iade-backup.zip"
            };
            picker.FileTypeChoices.Add(UxText.Get("UxCode_Iade_BackupFileType"), new List<string> { ".zip" });
            WindowInterop.InitializePicker(picker, this);
            var file = await picker.PickSaveFileAsync();
            if (file is null) return;
            var response = _svc.IadeWorkspace.Require().Backup(file.Path);
            SetStatus(response.Ok ? UxText.Get("UxCode_Iade_BackupWrittenPrefix") + file.Path : (UxText.ErrorStatus(response.Error?.Code, response.Error?.Message, response.Error?.Fix)));
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnBackup"); }
    }

    private async void OnRestoreBackup(object sender, RoutedEventArgs e)
    {
        try
        {
            if (!_svc.Ensure()) { SetStatus(_svc.Error ?? UxText.Get("UxCode_Iade_CoreNotLoaded")); return; }
            var picker = new Windows.Storage.Pickers.FileOpenPicker();
            picker.FileTypeFilter.Add(".zip");
            WindowInterop.InitializePicker(picker, this);
            var file = await picker.PickSingleFileAsync();
            if (file is null) return;
            var dialog = new ContentDialog
            {
                Title = UxText.Get("UxCode_Iade_RestoreBackupTitle"),
                Content = UxText.Get("UxCode_Iade_RestoreBackupContent"),
                PrimaryButtonText = UxText.Get("UxCode_Iade_RestoreButton"),
                CloseButtonText = UxText.Get("UxCode_Iade_CancelButton"),
                DefaultButton = ContentDialogButton.Close,
                XamlRoot = (App.MainWindow?.Content as FrameworkElement)?.XamlRoot
            };
            if (await dialog.ShowAsync() != ContentDialogResult.Primary) return;
            var response = _svc.IadeWorkspace.Require().Restore(file.Path, true);
            SetStatus(response.Ok ? UxText.Get("UxCode_Iade_RestoredPrefix") + file.Name : (UxText.ErrorStatus(response.Error?.Code, response.Error?.Message, response.Error?.Fix)));
            if (response.Ok) Refresh();
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnRestoreBackup"); }
    }

    private async void OnImportCcosResult(object sender, RoutedEventArgs e)
    {
        try
        {
            if (!_svc.Ensure()) { SetStatus(_svc.Error ?? UxText.Get("UxCode_Iade_CoreNotLoaded")); return; }
            var picker = new Windows.Storage.Pickers.FileOpenPicker();
            picker.FileTypeFilter.Add(".json");
            WindowInterop.InitializePicker(picker, this);
            var file = await picker.PickSingleFileAsync();
            if (file is null) return;
            var response = _svc.IadeWorkspace.Require().ImportCcosResult(file.Path);
            if (!response.Ok) { SetStatus(UxText.ErrorStatus(response.Error?.Code, response.Error?.Message, response.Error?.Fix)); return; }
            var ccos = IadeViewParser.CcosImport(response);
            var imported = ccos?.Imported ?? 0;
            var candidates = ccos?.Candidates ?? 0;
            var conflicts = ccos?.ConflictCount ?? 0;
            SetStatus(UxText.Format("UxCode_Iade_CcosImportSummary", imported, candidates, conflicts));
            Refresh();
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnImportCcosResult"); }
    }

    private async void OnVerifyCatalog(object sender, RoutedEventArgs e)
    {
        try
        {
            if (!_svc.Ensure()) { SetStatus(_svc.Error ?? UxText.Get("UxCode_Iade_CoreNotLoaded")); return; }
            var picker = new Windows.Storage.Pickers.FileOpenPicker();
            picker.FileTypeFilter.Add(".json");
            WindowInterop.InitializePicker(picker, this);
            var file = await picker.PickSingleFileAsync();
            if (file is null) return;
            var response = _svc.IadeWorkspace.Require().VerifyCatalog(file.Path);
            var catalog = IadeViewParser.CatalogVerify(response);
            SetStatus(response.Ok ? (UxText.Get("UxCode_Iade_CatalogVerifyPassedPrefix") + (catalog?.Assets ?? 0) + UxText.Get("UxCode_Iade_CatalogVerifyAssetsSuffix")) : (UxText.ErrorStatus(response.Error?.Code, response.Error?.Message, response.Error?.Fix)));
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnVerifyCatalog"); }
    }

    private async void OnExportCatalog(object sender, RoutedEventArgs e)
    {
        try
        {
            if (!_svc.Ensure()) { SetStatus(_svc.Error ?? UxText.Get("UxCode_Iade_CoreNotLoaded")); return; }
            var picker = new Windows.Storage.Pickers.FileSavePicker { SuggestedFileName = "catalog.json" };
            picker.FileTypeChoices.Add(UxText.Get("UxCode_Iade_CatalogFileType"), new List<string> { ".json" });
            WindowInterop.InitializePicker(picker, this);
            var file = await picker.PickSaveFileAsync();
            if (file is null) return;
            var response = _svc.IadeWorkspace.Require().ExportCatalog(file.Path);
            SetStatus(response.Ok ? UxText.Get("UxCode_Iade_CatalogExportedPrefix") + file.Path : (UxText.ErrorStatus(response.Error?.Code, response.Error?.Message, response.Error?.Fix)));
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnExportCatalog"); }
    }

    private async void OnCreateCcosTask(object sender, RoutedEventArgs e)
    {
        try
        {
            if (!_svc.Ensure()) { SetStatus(_svc.Error ?? UxText.Get("UxCode_Iade_CoreNotLoaded")); return; }
            var doc = SelectedDocId;
            if (doc is null) { SetStatus(UxText.Get("UxCode_Iade_SelectDocumentFirst")); return; }
            var picker = new Windows.Storage.Pickers.FolderPicker();
            picker.FileTypeFilter.Add("*");
            WindowInterop.InitializePicker(picker, this);
            var folder = await picker.PickSingleFolderAsync();
            if (folder is null) return;
            var block = SelectedBlockId;
            var response = _svc.IadeWorkspace.Require().CreateCcosTask(doc, folder.Path, block is null ? null : new[] { block });
            if (!response.Ok) { SetStatus(UxText.ErrorStatus(response.Error?.Code, response.Error?.Message, response.Error?.Fix)); return; }
            var path = IadeViewParser.Path(response)?.Path ?? "";
            SetStatus(UxText.Get("UxCode_Iade_CcosTaskExportedPrefix") + path);
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnCreateCcosTask"); }
    }

    private async void OnCreateAsset(object sender, RoutedEventArgs e)
    {
        try
        {
            if (!_svc.Ensure()) { SetStatus(_svc.Error ?? UxText.Get("UxCode_Iade_CoreNotLoaded")); return; }
            var doc = SelectedDocId;
            if (doc is null) { SetStatus(UxText.Get("UxCode_Iade_SelectDocumentFirst")); return; }
            var picker = new Windows.Storage.Pickers.FolderPicker();
            picker.FileTypeFilter.Add("*");
            WindowInterop.InitializePicker(picker, this);
            var folder = await picker.PickSingleFolderAsync();
            if (folder is null) return;
            var block = SelectedBlockId;
            var response = _svc.IadeWorkspace.Require().CreateAsset(doc, folder.Path, block is null ? null : new[] { block });
            if (!response.Ok) { SetStatus(UxText.ErrorStatus(response.Error?.Code, response.Error?.Message, response.Error?.Fix)); return; }
            var path = IadeViewParser.Path(response)?.Path ?? "";
            SetStatus(UxText.Get("UxCode_Iade_AssetExportedPrefix") + path);
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnCreateAsset"); }
    }

    private async void OnVerifyAsset(object sender, RoutedEventArgs e)
    {
        try
        {
            if (!_svc.Ensure()) { SetStatus(_svc.Error ?? UxText.Get("UxCode_Iade_CoreNotLoaded")); return; }
            var picker = new Windows.Storage.Pickers.FileOpenPicker();
            picker.FileTypeFilter.Add(".json");
            WindowInterop.InitializePicker(picker, this);
            var file = await picker.PickSingleFileAsync();
            if (file is null) return;
            var response = _svc.IadeWorkspace.Require().VerifyAsset(file.Path);
            SetStatus(response.Ok ? UxText.Get("UxCode_Iade_AssetVerifyPassed") : (UxText.ErrorStatus(response.Error?.Code, response.Error?.Message, response.Error?.Fix)));
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnVerifyAsset"); }
    }

    private async void OnExportAnnotations(object sender, RoutedEventArgs e)
    {
        try
        {
            if (!_svc.Ensure()) { SetStatus(_svc.Error ?? UxText.Get("UxCode_Iade_CoreNotLoaded")); return; }
            var picker = new Windows.Storage.Pickers.FileSavePicker { SuggestedFileName = "iade-annotations.csv" };
            picker.FileTypeChoices.Add(UxText.Get("UxCode_Iade_AnnotationCsvFileType"), new List<string> { ".csv" });
            WindowInterop.InitializePicker(picker, this);
            var file = await picker.PickSaveFileAsync();
            if (file is null) return;
            var response = _svc.IadeWorkspace.Require().ExportAnnotations(file.Path, SelectedDocId);
            SetStatus(response.Ok ? UxText.Get("UxCode_Iade_AnnotationsExportedPrefix") + file.Path : (UxText.ErrorStatus(response.Error?.Code, response.Error?.Message, response.Error?.Fix)));
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnExportAnnotations"); }
    }

    private async void OnExportSync(object sender, RoutedEventArgs e)
    {
        try
        {
            if (!_svc.Ensure()) { SetStatus(_svc.Error ?? UxText.Get("UxCode_Iade_CoreNotLoaded")); return; }
            var picker = new Windows.Storage.Pickers.FileSavePicker { SuggestedFileName = "iade-sync.json" };
            picker.FileTypeChoices.Add(UxText.Get("UxCode_Iade_SyncPackageFileType"), new List<string> { ".json" });
            WindowInterop.InitializePicker(picker, this);
            var file = await picker.PickSaveFileAsync();
            if (file is null) return;
            var response = _svc.IadeWorkspace.Require().ExportSync(file.Path);
            SetStatus(response.Ok ? UxText.Get("UxCode_Iade_SyncPackageWrittenPrefix") + file.Path : (UxText.ErrorStatus(response.Error?.Code, response.Error?.Message, response.Error?.Fix)));
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnExportSync"); }
    }

    private async void OnImportSync(object sender, RoutedEventArgs e)
    {
        try
        {
            if (!_svc.Ensure()) { SetStatus(_svc.Error ?? UxText.Get("UxCode_Iade_CoreNotLoaded")); return; }
            var picker = new Windows.Storage.Pickers.FileOpenPicker();
            picker.FileTypeFilter.Add(".json");
            WindowInterop.InitializePicker(picker, this);
            var file = await picker.PickSingleFileAsync();
            if (file is null) return;
            var response = _svc.IadeWorkspace.Require().ImportSync(file.Path);
            if (!response.Ok) { SetStatus(UxText.ErrorStatus(response.Error?.Code, response.Error?.Message, response.Error?.Fix)); return; }
            var sync = IadeViewParser.SyncImport(response) ?? new IadeSyncView();
            var conflictCount = sync.ConflictCount;
            if (conflictCount > 0)
            {
                var dialog = new ContentDialog
                {
                    Title = UxText.Get("UxCode_Iade_SyncConflictTitle"),
                    Content = UxText.Format("UxCode_Iade_SyncConflictContent", conflictCount),
                    PrimaryButtonText = UxText.Get("UxCode_Iade_OverwriteConflictsButton"),
                    SecondaryButtonText = UxText.Get("UxCode_Iade_KeepLocalButton"),
                    CloseButtonText = UxText.Get("UxCode_Iade_CancelButton"),
                    DefaultButton = ContentDialogButton.Secondary,
                    XamlRoot = (App.MainWindow?.Content as FrameworkElement)?.XamlRoot
                };
                if (await dialog.ShowAsync() == ContentDialogResult.Primary)
                {
                    var overwrite = _svc.IadeWorkspace.Require().ImportSync(file.Path, "overwrite");
                    if (!overwrite.Ok) { SetStatus(UxText.ErrorStatus(overwrite.Error?.Code, overwrite.Error?.Message, overwrite.Error?.Fix)); return; }
                    response = overwrite;
                    sync = IadeViewParser.SyncImport(response) ?? new IadeSyncView();
                }
            }
            var imported = sync.Imported;
            var skipped = sync.Skipped;
            var overwritten = sync.Overwritten;
            SetStatus(UxText.Format("UxCode_Iade_SyncImportSummary", imported, skipped, overwritten, conflictCount));
            Refresh();
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnImportSync"); }
    }

    private void OnHitSelected(object sender, SelectionChangedEventArgs e)
    {
        if (HitsList.SelectedIndex < 0 || HitsList.SelectedIndex >= _vm.Hits.Count) return;
        var hit = _vm.Hits[HitsList.SelectedIndex];
        var docId = hit.DocumentId;
        var blockId = hit.BlockId;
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
                var receipt = IadeReceiptPayload.Parse(await File.ReadAllTextAsync(file.Path));
                if (receipt is null) { ReceiptStatusText.Text = UxText.Get("UxCode_Iade_ReceiptNotJson"); return; }
                var response = _svc.IadeWorkspace.Require().VerifyReceipt(receipt);
                ReceiptStatusText.Text = response.Ok ? UxText.Get("UxCode_Iade_ReceiptVerified") : (UxText.ErrorStatus(response.Error?.Code, response.Error?.Message, response.Error?.Fix));
            }
            catch (Exception ex)
            {
                ReceiptStatusText.Text = UxText.Get("UxCode_Iade_ReadFailedPrefix") + ex.Message;
            }
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnVerify"); }
    }

    private void OnCreate(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) { ReceiptStatusText.Text = _svc.Error; return; }
        var response = _svc.IadeWorkspace.Require().CreateReceipt(SubjectBox.Text.Trim(), OperationBox.Text.Trim(), ActorBox.Text.Trim());
        ReceiptStatusText.Text = response.Ok ? UxText.Get("UxCode_Iade_ReceiptCreated") : (UxText.ErrorStatus(response.Error?.Code, response.Error?.Message, response.Error?.Fix));
    }

    private void OnOpenWorkbench(object sender, RoutedEventArgs e) => Frame?.Navigate(typeof(WorkbenchPage), ServiceGraph.Current);

    private async void OnRenameDocument(object sender, RoutedEventArgs e)
    {
        try
        {
            var id = SelectedDocId;
            if (id is null) { SetStatus(UxText.Get("UxCode_Iade_SelectDocFirst")); return; }
            var current = _vm.FindDocument(id)?.Name ?? "";
            var box = new TextBox { Text = current, PlaceholderText = UxText.Get("UxCode_Iade_DocumentNamePlaceholder") };
            Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(box, box.PlaceholderText);
            var dialog = new ContentDialog { Title = UxText.Get("UxCode_Iade_RenameDocumentTitle"), Content = box, PrimaryButtonText = UxText.Get("UxCode_Iade_SaveButton"), CloseButtonText = UxText.Get("UxCode_Iade_CancelButton"), XamlRoot = XamlRoot };
            if (await dialog.ShowAsync() != ContentDialogResult.Primary) return;
            var name = box.Text.Trim();
            if (name.Length == 0) { SetStatus(UxText.Get("UxCode_Iade_DocumentNameEmpty")); return; }
            var response = _svc.IadeWorkspace.Require().RenameDocument(id, name);
            SetStatus(response.Ok ? UxText.Get("UxCode_Iade_DocumentRenamedPrefix") + name : (UxText.ErrorStatus(response.Error?.Code, response.Error?.Message, response.Error?.Fix)));
            if (response.Ok) Refresh();
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnRenameDocument"); }
    }
}
