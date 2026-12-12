using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using NFStudio.App.Core;
using System.Text;
using System.Text.Json.Nodes;

namespace NFStudio.App.Pages;

public sealed partial class WorkbenchPage : Page
{
    private readonly List<JsonObject> _documents = new();
    private readonly List<JsonObject> _blocks = new();
    private readonly List<JsonObject> _annotations = new();
    private readonly List<JsonObject> _claims = new();
    private readonly WorkbenchLayoutStore _layoutStore = new();
    private WorkbenchLayout _layout = WorkbenchLayoutStore.Default();

    private const string SampleModuleJson = "{\"schema\":\"nf-module/1\",\"id\":\"mod-brief\",\"version\":\"1.0.0\",\"title\":\"简报体\",\"kind\":\"section\",\"accepts\":{\"pipelines\":[\"*\"],\"assets\":[\"report\"]},\"emits\":{\"blocks\":[\"section\",\"paragraph\"]},\"template\":\"# {{SLT-01}} {{SLT-02}}\"}";

    public WorkbenchPage()
    {
        InitializeComponent();
    }

    private void OnLoaded(object sender, RoutedEventArgs e)
    {
        _layout = _layoutStore.Load();
        ApplyLayout();
        if (!AppServices.Ensure())
        {
            SetStatus(AppServices.Error ?? "core 未加载");
            return;
        }
        Refresh();
    }

    private string? SelectedDocId =>
        DocList.SelectedIndex >= 0 && DocList.SelectedIndex < _documents.Count
            ? _documents[DocList.SelectedIndex]["id"]?.GetValue<string>() : null;

    private string? SelectedBlockId =>
        BlockList.SelectedIndex >= 0 && BlockList.SelectedIndex < _blocks.Count
            ? _blocks[BlockList.SelectedIndex]["id"]?.GetValue<string>() : null;

    private void SetStatus(string text)
    {
        LeftStatus.Text = text;
        CenterStatusBottom.Text = text;
        RightStatus.Text = text;
    }

    private void ApplyLayout()
    {
        _layout = WorkbenchLayoutStore.Normalize(_layout);
        LeftColumn.Width = _layout.LeftCollapsed ? new GridLength(0) : new GridLength(_layout.LeftWidth);
        RightColumn.Width = _layout.RightCollapsed ? new GridLength(0) : new GridLength(_layout.RightWidth);
        LeftLane.Visibility = _layout.LeftCollapsed ? Visibility.Collapsed : Visibility.Visible;
        RightLane.Visibility = _layout.RightCollapsed ? Visibility.Collapsed : Visibility.Visible;
        RequestedTheme = _layout.DarkTheme ? ElementTheme.Dark : ElementTheme.Light;
        ThemeButton.Content = _layout.DarkTheme ? "深色" : "浅色";
        WorkspaceTitle.Text = _layout.Preset switch
        {
            WorkbenchPreset.Simple => "IADE · Simple",
            WorkbenchPreset.Ade => "IADE · ADE",
            _ => "IADE · Studio"
        };
    }

    private WorkbenchLayout CurrentLayout()
    {
        _layout.LeftCollapsed = LeftLane.Visibility == Visibility.Collapsed;
        _layout.RightCollapsed = RightLane.Visibility == Visibility.Collapsed;
        _layout.UpdatedAt = DateTimeOffset.UtcNow.ToString("O");
        return WorkbenchLayoutStore.Normalize(_layout);
    }

    private void SaveLayout()
    {
        _layoutStore.Save(CurrentLayout());
    }

    private void OnSimple(object sender, RoutedEventArgs e) => ApplyPreset(WorkbenchPreset.Simple);
    private void OnStudio(object sender, RoutedEventArgs e) => ApplyPreset(WorkbenchPreset.Studio);
    private void OnAde(object sender, RoutedEventArgs e) => ApplyPreset(WorkbenchPreset.Ade);

    private void ApplyPreset(WorkbenchPreset preset)
    {
        _layout = WorkbenchLayoutStore.Default(preset);
        ApplyLayout();
        SaveLayout();
        SetStatus($"布局：{preset}（已保存）");
    }

    private void OnSaveLayout(object sender, RoutedEventArgs e)
    {
        SaveLayout();
        SetStatus("布局已保存。");
    }

    private void OnResetLayout(object sender, RoutedEventArgs e)
    {
        _layout = WorkbenchLayoutStore.Default();
        ApplyLayout();
        SaveLayout();
        SetStatus("已恢复 Studio 默认布局。");
    }

    private void OnCollapseLeft(object sender, RoutedEventArgs e)
    {
        _layout.LeftCollapsed = !_layout.LeftCollapsed;
        ApplyLayout();
        SaveLayout();
    }

    private void OnCollapseRight(object sender, RoutedEventArgs e)
    {
        _layout.RightCollapsed = !_layout.RightCollapsed;
        ApplyLayout();
        SaveLayout();
    }

    private void OnToggleTheme(object sender, RoutedEventArgs e)
    {
        _layout.DarkTheme = !_layout.DarkTheme;
        ApplyLayout();
        SaveLayout();
    }

    private void OnLeftSplitter(object sender, ManipulationDeltaRoutedEventArgs e)
    {
        if (_layout.LeftCollapsed) return;
        _layout.LeftWidth = Math.Clamp(_layout.LeftWidth + e.Delta.Translation.X, WorkbenchLayoutStore.MinLeft, WorkbenchLayoutStore.MaxLeft);
        ApplyLayout();
    }

    private void OnRightSplitter(object sender, ManipulationDeltaRoutedEventArgs e)
    {
        if (_layout.RightCollapsed) return;
        _layout.RightWidth = Math.Clamp(_layout.RightWidth - e.Delta.Translation.X, WorkbenchLayoutStore.MinRight, WorkbenchLayoutStore.MaxRight);
        ApplyLayout();
    }

    private void OnSplitterCompleted(object sender, ManipulationCompletedRoutedEventArgs e) => SaveLayout();

    private void OnImport(object sender, RoutedEventArgs e) => _ = ImportAsync();

    private async Task ImportAsync()
    {
        if (!AppServices.Ensure()) { SetStatus(AppServices.Error ?? "core 未加载"); return; }
        var picker = new Windows.Storage.Pickers.FileOpenPicker();
        foreach (var ext in new[] { ".md", ".markdown", ".txt", ".json", ".yaml", ".yml", ".csv", ".html", ".htm", ".docx", ".epub", ".pdf" })
            picker.FileTypeFilter.Add(ext);
        if (App.MainWindow is not null)
            WinRT.Interop.InitializeWithWindow.Initialize(picker, WinRT.Interop.WindowNative.GetWindowHandle(App.MainWindow));
        var file = await picker.PickSingleFileAsync();
        if (file is null) return;
        var response = AppServices.IadeWorkspace!.ImportFile(file.Path);
        if (!response.Ok) { SetStatus(response.Error?.Code + ": " + response.Error?.Message); return; }
        Refresh();
        SelectDocById(response.Result?["document"]?["id"]?.GetValue<string>() ?? "");
        SetStatus("已导入：" + file.Name);
    }

    private async void OnImportFolder(object sender, RoutedEventArgs e)
    {
        if (!AppServices.Ensure()) { SetStatus(AppServices.Error ?? "core 未加载"); return; }
        var picker = new Windows.Storage.Pickers.FolderPicker();
        picker.FileTypeFilter.Add("*");
        if (App.MainWindow is not null)
            WinRT.Interop.InitializeWithWindow.Initialize(picker, WinRT.Interop.WindowNative.GetWindowHandle(App.MainWindow));
        var folder = await picker.PickSingleFolderAsync();
        if (folder is null) return;
        var response = AppServices.IadeWorkspace!.ImportFolder(folder.Path, recursive: false);
        if (!response.Ok) { SetStatus(response.Error?.Code + ": " + response.Error?.Message); return; }
        var imported = response.Result?["imported"]?.GetValue<int>() ?? 0;
        var skipped = response.Result?["skipped"]?.GetValue<int>() ?? 0;
        var errors = response.Result?["errors"] as JsonArray;
        Refresh();
        SetStatus($"导入文件夹：新增 {imported}，跳过 {skipped}，失败 {errors?.Count ?? 0}");
    }

    private void OnSample(object sender, RoutedEventArgs e)
    {
        if (!AppServices.Ensure()) { SetStatus(AppServices.Error ?? "core 未加载"); return; }
        var response = AppServices.IadeWorkspace!.ImportText(
            "iade-workbench-sample.md",
            "# IADE 统一工作台示例\n\nQ3 revenue was 100, growth 10%.\n\nQ1 and Q2 are out of scope.");
        if (!response.Ok) { SetStatus(response.Error?.Code + ": " + response.Error?.Message); return; }
        Refresh();
        SelectDocById(response.Result?["document"]?["id"]?.GetValue<string>() ?? "");
        SetStatus("已导入示例；这是本地 demo，不是真实研究。");
    }

    private void OnRefresh(object sender, RoutedEventArgs e) => Refresh();

    private void OnThreeSourceDemo(object sender, RoutedEventArgs e)
    {
        if (!AppServices.Ensure()) { SetStatus(AppServices.Error ?? "core 未加载"); return; }
        var dir = Path.Combine(HomePaths.DataHome(), "three-source-demo");
        Directory.CreateDirectory(dir);
        var pdf = Path.Combine(dir, "q3-paper.pdf");
        var md = Path.Combine(dir, "q3-notes.md");
        var html = Path.Combine(dir, "q3-web.html");
        File.WriteAllBytes(pdf, MinimalPdf());
        File.WriteAllText(md, "# Q3 notes" + Environment.NewLine + Environment.NewLine + "Revenue 100; growth 10%." + Environment.NewLine, new UTF8Encoding(false));
        File.WriteAllText(html, "<h1>Q3 web</h1><p>Revenue 100; growth 10%.</p>", new UTF8Encoding(false));

        var imported = new List<string>();
        string? firstDoc = null;
        foreach (var path in new[] { pdf, md, html })
        {
            var response = AppServices.IadeWorkspace!.ImportFile(path);
            if (!response.Ok) { SetStatus("三源导入失败：" + response.Error?.Code + " " + response.Error?.Message); return; }
            var docId = response.Result?["document"]?["id"]?.GetValue<string>();
            if (string.IsNullOrWhiteSpace(docId)) continue;
            imported.Add(docId);
            firstDoc ??= docId;
            var opened = AppServices.IadeWorkspace!.Open(docId);
            var block = opened.Result?["blocks"]?[0]?["id"]?.GetValue<string>();
            if (block is null) continue;
            AppServices.IadeWorkspace!.Annotate(docId, block, "Q3 revenue evidence");
            AppServices.IadeWorkspace!.ClaimCreate(docId, block, "Q3 revenue evidence", new[] { block });
        }
        Refresh();
        if (firstDoc is not null) SelectDocById(firstDoc);
        SetStatus($"三源 demo：导入 {imported.Count} 篇，各 1 标注/claim；PDF+MD+HTML");
    }

    private static byte[] MinimalPdf()
    {
        var content = "BT /F1 12 Tf 72 720 Td (Q3 revenue was 100. Growth was 10 percent.) Tj ET";
        var pdf = string.Join(Environment.NewLine, new[]
        {
            "%PDF-1.4",
            "1 0 obj",
            "<< /Length " + content.Length + " >>",
            "stream",
            content,
            "endstream",
            "endobj",
            "trailer",
            "<<>>",
            "%%EOF",
            ""
        });
        return Encoding.ASCII.GetBytes(pdf);
    }

    private void Refresh()
    {
        if (!AppServices.Ensure()) { SetStatus(AppServices.Error ?? "core 未加载"); return; }
        var response = AppServices.IadeWorkspace!.List();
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
        if (DocList.Items.Count > 0 && DocList.SelectedIndex < 0) DocList.SelectedIndex = 0;
        var stats = AppServices.IadeWorkspace!.Stats();
        if (stats.Ok)
            SetStatus($"文档 {stats.Result?["documents"]?.GetValue<int>() ?? _documents.Count} · 块 {stats.Result?["blocks"]?.GetValue<int>() ?? 0} · 标注 {stats.Result?["annotations"]?.GetValue<int>() ?? 0}");
        else
            SetStatus($"文档 {_documents.Count} 篇");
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
        var response = AppServices.IadeWorkspace!.Open(id);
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
        _claims.Clear();
        ClaimList.Items.Clear();
        var claims = AppServices.IadeWorkspace!.ClaimList(id);
        if (claims.Ok && claims.Result?["claims"] is JsonArray claimRows)
        {
            foreach (var node in claimRows.OfType<JsonObject>())
            {
                _claims.Add(node);
                ClaimList.Items.Add((node["status"]?.GetValue<string>() ?? "candidate") + " · " + (node["text"]?.GetValue<string>() ?? ""));
            }
        }
        _annotations.Clear();
        AnnotationList.Items.Clear();
        if (response.Result?["annotations"] is JsonArray annotations)
        {
            foreach (var node in annotations.OfType<JsonObject>())
            {
                _annotations.Add(node);
                AnnotationList.Items.Add((node["review_status"]?.GetValue<string>() ?? "candidate") + " · " + (node["text"]?.GetValue<string>() ?? ""));
            }
        }
        DocTitleText.Text = response.Result?["document"]?["name"]?.GetValue<string>() ?? id;
        ModuleTitle.Text = "文档结构模块";
        ModuleMeta.Text = $"document · {_blocks.Count} 块 · {_annotations.Count} 标注";
        if (BlockList.Items.Count > 0) BlockList.SelectedIndex = 0;
        RefreshFormalModule();
        SetStatus($"已打开：{_blocks.Count} 块 / {_annotations.Count} 标注");
    }

    private void RefreshFormalModule()
    {
        if (!AppServices.Ensure()) return;
        try
        {
            var module = JsonNode.Parse(SampleModuleJson)!.AsObject();
            var response = AppServices.IadeWorkspace!.WorkbenchGraph(new[] { module }, EvidenceToggle.IsOn);
            if (!response.Ok)
            {
                FormalModuleMeta.Text = "formal · mod-brief · 图投影失败：" + (response.Error?.Code ?? "unknown");
                return;
            }
            var nodes = response.Result?["graph"]?["nodes"] as JsonArray;
            var nodeCount = nodes?.Count ?? 0;
            var annotationCount = nodes?.Count(n => n?["type"]?.GetValue<string>() == "annotation") ?? 0;
            var claimCount = nodes?.Count(n => n?["type"]?.GetValue<string>() == "claim") ?? 0;
            FormalModuleMeta.Text = $"formal · mod-brief · {nodeCount} 节点 · {annotationCount} 标注 · {claimCount} claim";
        }
        catch (Exception ex)
        {
            FormalModuleMeta.Text = "formal · mod-brief · 投影异常：" + ex.Message;
        }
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
        if (doc is null || block is null) { SetStatus("先选择文档和块"); return; }
        var response = AppServices.IadeWorkspace!.UpdateBlock(doc, block, BlockText.Text);
        SetStatus(response.Ok ? "块已保存" : (response.Error?.Code + ": " + response.Error?.Message));
        if (response.Ok) OnDocSelected(this, null!);
    }

    private void OnAnnotate(object sender, RoutedEventArgs e)
    {
        var doc = SelectedDocId;
        var block = SelectedBlockId;
        if (doc is null || block is null || string.IsNullOrWhiteSpace(AnnotationBox.Text)) { SetStatus("先选择块并填写标注"); return; }
        var response = AppServices.IadeWorkspace!.Annotate(doc, block, AnnotationBox.Text.Trim());
        SetStatus(response.Ok ? "标注已保存" : (response.Error?.Code + ": " + response.Error?.Message));
        if (response.Ok)
        {
            AnnotationBox.Text = "";
            OnDocSelected(this, null!);
        }
    }

    private void OnAnnotationSelected(object sender, SelectionChangedEventArgs e)
    {
        if (AnnotationList.SelectedIndex < 0 || AnnotationList.SelectedIndex >= _annotations.Count) return;
        AnnotationBox.Text = _annotations[AnnotationList.SelectedIndex]["text"]?.GetValue<string>() ?? "";
    }

    private void OnEditFormalModule(object sender, RoutedEventArgs e)
    {
        SetStatus("正式模块 简报体：W3 接入 plan/2 后编辑槽位/资产；当前不伪造保存。");
    }

    private void OnDragFormalToAgent(object sender, RoutedEventArgs e)
    {
        RightStatus.Text = "已选择正式模块 简报体；W5 接入计划/执行，当前不伪造运行。";
    }

    private void OnEditModule(object sender, RoutedEventArgs e)
    {
        BlockText.Focus(FocusState.Programmatic);
        SetStatus("文档结构模块：先编辑块；正式 nf-module 卡片在 W2 接入。");
    }

    private void OnDragToAgent(object sender, RoutedEventArgs e)
    {
        RightStatus.Text = "已选择文档结构模块；W5 接入计划/执行，当前不伪造运行。";
    }

    private void OnEvidenceToggled(object sender, RoutedEventArgs e)
    {
        var on = EvidenceToggle.IsOn;
        RefreshFormalModule();
        SetStatus(on ? "证据层：开（W4 接入 claim 回指）" : "证据层：关");
    }

    private void OnClaimCreate(object sender, RoutedEventArgs e)
    {
        var doc = SelectedDocId;
        var block = SelectedBlockId;
        if (doc is null || block is null) { SetStatus("先选择文档和块"); return; }
        var text = string.IsNullOrWhiteSpace(AnnotationBox.Text) ? BlockText.Text.Trim() : AnnotationBox.Text.Trim();
        if (string.IsNullOrWhiteSpace(text)) { SetStatus("claim 文本为空"); return; }
        var response = AppServices.IadeWorkspace!.ClaimCreate(doc, block, text, new[] { block });
        SetStatus(response.Ok ? "claim 已创建" : (response.Error?.Code + ": " + response.Error?.Message));
        if (response.Ok) OnDocSelected(this, null!);
    }

    private void OnClaimSelected(object sender, SelectionChangedEventArgs e)
    {
        if (ClaimList.SelectedIndex < 0 || ClaimList.SelectedIndex >= _claims.Count) return;
        AnnotationBox.Text = _claims[ClaimList.SelectedIndex]["text"]?.GetValue<string>() ?? "";
    }

    private void OnClaimAccept(object sender, RoutedEventArgs e) => ReviewClaim("supported");
    private void OnClaimReject(object sender, RoutedEventArgs e) => ReviewClaim("rejected");

    private void ReviewClaim(string status)
    {
        if (ClaimList.SelectedIndex < 0 || ClaimList.SelectedIndex >= _claims.Count) { SetStatus("先选择 claim"); return; }
        var id = _claims[ClaimList.SelectedIndex]["id"]?.GetValue<string>();
        if (id is null) return;
        var response = AppServices.IadeWorkspace!.ClaimUpdate(id, status);
        SetStatus(response.Ok ? "claim 已更新：" + status : (response.Error?.Code + ": " + response.Error?.Message));
        if (response.Ok) OnDocSelected(this, null!);
    }

    private void OnAssemble(object sender, RoutedEventArgs e)
    {
        if (!AppServices.Ensure()) { SetStatus(AppServices.Error ?? "core 未加载"); return; }
        var text = string.Join(Environment.NewLine + Environment.NewLine, _blocks.Select(b => b["text"]?.GetValue<string>() ?? "").Where(t => !string.IsNullOrWhiteSpace(t)));
        if (string.IsNullOrWhiteSpace(text)) text = BlockText.Text;
        if (string.IsNullOrWhiteSpace(text)) { AssembleStatus.Text = "没有可装配正文"; return; }
        var title = string.IsNullOrWhiteSpace(DocTitleText.Text) || DocTitleText.Text == "未选择文档"
            ? "Workbench 报告" : DocTitleText.Text;
        var workbench = AppServices.Workbench!;
        workbench.Title = title;
        workbench.SetText(text);
        if (!workbench.Build())
        {
            AssembleStatus.Text = workbench.Error ?? "装配失败";
            return;
        }
        ResultBox.Text = workbench.Markdown;
        PlanList.Items.Clear();
        if (workbench.LastPlan?["steps"] is JsonArray steps)
        {
            foreach (var step in steps.OfType<JsonObject>())
            {
                var id = step["id"]?.GetValue<string>() ?? "?";
                var stage = step["stage"]?.GetValue<string>() ?? "";
                var executor = step["executor"]?.GetValue<string>() ?? "";
                var module = step["module"]?.GetValue<string>() ?? "";
                PlanList.Items.Add($"{id} · {stage} · {executor}" + (string.IsNullOrEmpty(module) ? "" : $" · {module}"));
            }
        }
        var planSchema = workbench.LastPlan?["schema"]?.GetValue<string>() ?? "?";
        var metaDigest = workbench.LastMeta?["markdown_digest"]?.GetValue<string>() ?? "";
        if (workbench.LastPlan is not null && workbench.LastSpec is not null)
        {
            var validation = AppServices.Production!.Validate(workbench.Markdown, workbench.LastSpec, workbench.LastPlan, "L0");
            if (validation.Ok)
            {
                PlanStatus.Text = $"plan {planSchema} · {PlanList.Items.Count} 步 · L0 通过 · md {metaDigest[..Math.Min(12, metaDigest.Length)]}";
            }
            else
            {
                PlanStatus.Text = $"plan {planSchema} · L0 失败：{validation.Error?.Code} {validation.Error?.Message}";
            }
        }
        else
        {
            PlanStatus.Text = $"plan {planSchema} · 未返回 spec/plan";
        }
        AssembleStatus.Text = $"装配 {workbench.Markdown.Length} 字符；未导出";
    }

    private void OnExportResult(object sender, RoutedEventArgs e)
    {
        if (!AppServices.Ensure()) { SetStatus(AppServices.Error ?? "core 未加载"); return; }
        var workbench = AppServices.Workbench!;
        if (string.IsNullOrWhiteSpace(workbench.Markdown)) { AssembleStatus.Text = "先装配"; return; }
        var stamp = DateTime.Now.ToString("yyyyMMdd-HHmmss");
        var outDir = Path.Combine(HomePaths.DataHome(), "exports", stamp);
        Directory.CreateDirectory(outDir);
        if (workbench.Export(outDir, "md"))
            AssembleStatus.Text = "已导出 md：" + Path.Combine(outDir, "result.md");
        else
            AssembleStatus.Text = workbench.Error ?? "导出失败";
    }

    private void OnCommand(object sender, RoutedEventArgs e)
    {
        SetStatus("命令面板在 W1 仅保留入口；W2 接入对象命令。");
    }
}
