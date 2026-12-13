using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using NFStudio.App.Core;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json.Nodes;

namespace NFStudio.App.Pages;

public sealed partial class WorkbenchPage : Page
{
    private readonly List<JsonObject> _documents = new();
    private readonly List<JsonObject> _blocks = new();
    private readonly List<JsonObject> _annotations = new();
    private readonly List<JsonObject> _claims = new();
    private readonly List<JsonObject> _hits = new();
    private const int SearchPageSize = 20;
    private string _lastSearch = "";
    private readonly List<string> _searchHistory = new();
    private string? _lastAssetManifest;
    private static string LastAssetPath => Path.Combine(HomePaths.DataHome(), "last-asset.txt");
    private static string SearchHistoryPath => Path.Combine(HomePaths.DataHome(), "search-history.json");
    private int _searchTotal;
    private int _searchOffset;
    private readonly WorkbenchLayoutStore _layoutStore = new();
    private JsonObject _module = new();
    private readonly AgentPolicyStore _policyStore = new();
    private WorkbenchLayout _layout = WorkbenchLayoutStore.Default();
    private AgentPolicy _policy = new();
    private JsonObject? _agentPlan;
    private bool _policyReady;
    private bool _layoutReady;
    private readonly List<AdeNode> _adeNodes = new();
    private readonly List<JsonObject> _artifacts = new();
    private JsonObject? _adeTask;
    private string? _adeGraphDigest;
    private string? _adeTaskGraphDigest;
    private bool _codeMode;
    private bool _syncingCode;
    private readonly List<JsonObject> _agentSteps = new();
    private int _agentCursor;
    private bool _agentCancelled;
    private static string AgentRunPath => Path.Combine(HomePaths.DataHome(), "agent-runs", "last.json");
    private readonly Stack<AdeRollback> _adeHistory = new();
    private readonly List<AdeTaskStep> _adeTaskSteps = new();
    private Window? _floatWindow;
    private Microsoft.UI.Dispatching.DispatcherQueueTimer? _floatTimer;
    private double _floatDockWidth;
    private bool _floatDockedHidden;
    private Window? _floatLeftWindow;
    private double _floatLeftWidth;
    private bool _floatLeftHidden;
    private Window? _floatCenterWindow;
    private Microsoft.UI.Dispatching.DispatcherQueueTimer? _floatCenterTimer;
    private bool _floatCenterHidden;
    private string? _lastRunDir;

    private sealed record AdeNode(string NodeId, string Type, string Label, string Ref, string Digest);
    private sealed record AdeRollback(string Kind, string Before, string? BlockId, string? ClaimId, string? ArtifactPath, string Diff);
    private sealed record AdeTaskStep(string NodeId, string Type, string Ref, string Text, string? DocId);

    private const string SampleModuleJson = "{\"schema\":\"nf-module/1\",\"id\":\"mod-brief\",\"version\":\"1.0.0\",\"title\":\"简报体\",\"kind\":\"section\",\"accepts\":{\"pipelines\":[\"*\"],\"assets\":[\"report\"]},\"emits\":{\"blocks\":[\"section\",\"paragraph\"]},\"template\":\"# {{SLT-01}} {{SLT-02}}\"}";

    public WorkbenchPage()
    {
        InitializeComponent();
    }

    private void OnLoaded(object sender, RoutedEventArgs e)
    {
        LayoutScopeBox.SelectedIndex = 0;
        _layout = _layoutStore.LoadScope("global");
        CardDensityBox.SelectedIndex = _layout.CompactCards ? 1 : 0;
        _policy = _policyStore.Load();
        ApplyLayout();
        _layoutReady = true;
        ApplyPolicy();
        if (!AppServices.Ensure())
        {
            SetStatus(AppServices.Error ?? "core 未加载");
            return;
        }
        LoadSearchHistory();
        try { if (File.Exists(LastAssetPath)) _lastAssetManifest = File.ReadAllText(LastAssetPath).Trim(); } catch { }
        Refresh();
        if (File.Exists(AgentRunPath)) OnAgentLoadRun(this, new RoutedEventArgs());
        if (Environment.GetEnvironmentVariable("NF_WORKBENCH_CODE_SMOKE") == "1")
        {
            BlockText.Text = "{\"a\": 1, \"b\": [true, null, 3.5], \"s\": \"hi\"}";
            SetCodeMode(true, "smoke.json");
        }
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
        CardDensityBox.SelectedIndex = _layout.CompactCards ? 1 : 0;
        ApplyCardDensity();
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
        _layoutStore.SaveScope(LayoutScopeKey(), CurrentLayout());
    }

    private string LayoutScopeKey() => LayoutScopeBox.SelectedIndex switch
    {
        1 => "project-" + (SelectedDocId ?? "none"),
        2 => "task-" + (_adeTask?["id"]?.GetValue<string>() ?? "current"),
        _ => "global"
    };

    private void OnLayoutScopeChanged(object sender, SelectionChangedEventArgs e)
    {
        if (!_layoutReady) return;
        _layout = _layoutStore.LoadScope(LayoutScopeKey());
        ApplyLayout();
        SetStatus("布局作用域：" + ((LayoutScopeBox.SelectedItem as ComboBoxItem)?.Content?.ToString() ?? "全局"));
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

    private void OnCardFormChanged(object sender, SelectionChangedEventArgs e)
    {
        if (FormalModuleBand is null) return;
        FormalModuleBand.Visibility = CardFormBox.SelectedIndex == 0 ? Visibility.Visible : Visibility.Collapsed;
        FormalCardBand.Visibility = CardFormBox.SelectedIndex == 1 ? Visibility.Visible : Visibility.Collapsed;
        FormalBracketBand.Visibility = CardFormBox.SelectedIndex == 2 ? Visibility.Visible : Visibility.Collapsed;
        FormalStackBand.Visibility = CardFormBox.SelectedIndex == 3 ? Visibility.Visible : Visibility.Collapsed;
        switch (CardFormBox.SelectedIndex)
        {
            case 1:
                FormalModuleBand.CornerRadius = new CornerRadius(12);
                FormalModuleBand.BorderThickness = new Thickness(1);
                FormalModuleBand.Padding = new Thickness(16);
                FormalModuleBand.MaxWidth = 320;
                FormalModuleBand.HorizontalAlignment = HorizontalAlignment.Left;
                FormalModuleBand.Margin = new Thickness(0);
                break;
            case 2:
                FormalModuleBand.CornerRadius = new CornerRadius(0);
                FormalModuleBand.BorderThickness = new Thickness(0, 0, 0, 1);
                FormalModuleBand.Padding = new Thickness(8, 4, 8, 4);
                FormalModuleBand.MaxWidth = double.PositiveInfinity;
                FormalModuleBand.HorizontalAlignment = HorizontalAlignment.Stretch;
                FormalModuleBand.Margin = new Thickness(0);
                break;
            case 3:
                FormalModuleBand.CornerRadius = new CornerRadius(0);
                FormalModuleBand.BorderThickness = new Thickness(1);
                FormalModuleBand.Padding = new Thickness(8, 6, 8, 6);
                FormalModuleBand.MaxWidth = double.PositiveInfinity;
                FormalModuleBand.HorizontalAlignment = HorizontalAlignment.Stretch;
                FormalModuleBand.Margin = new Thickness(0, -8, 0, 0);
                break;
            default:
                FormalModuleBand.CornerRadius = new CornerRadius(8);
                FormalModuleBand.BorderThickness = new Thickness(1);
                FormalModuleBand.Padding = new Thickness(12, 10, 12, 10);
                FormalModuleBand.MaxWidth = double.PositiveInfinity;
                FormalModuleBand.HorizontalAlignment = HorizontalAlignment.Stretch;
                FormalModuleBand.Margin = new Thickness(0);
                break;
        }
        ApplyCardDensity();
        SetStatus("模块形态：" + (CardFormBox.SelectedItem as ComboBoxItem)?.Content);
    }

    private void OnCardDensityChanged(object sender, SelectionChangedEventArgs e)
    {
        if (!_layoutReady) return;
        _layout.CompactCards = CardDensityBox.SelectedIndex == 1;
        ApplyCardDensity();
        SaveLayout();
        SetStatus("卡片密度：" + ((CardDensityBox.SelectedItem as ComboBoxItem)?.Content?.ToString() ?? "舒适"));
    }

    private void ApplyCardDensity()
    {
        var compact = _layout.CompactCards;
        FormalModuleBand.Padding = new Thickness(compact ? 8 : 12, compact ? 6 : 10, compact ? 8 : 12, compact ? 6 : 10);
        FormalCardBand.Padding = new Thickness(compact ? 10 : 16);
        FormalBracketBand.Padding = new Thickness(compact ? 8 : 14, compact ? 4 : 8, compact ? 8 : 14, compact ? 4 : 8);
        FormalStackBand.Spacing = compact ? -2 : 0;
        FormalModuleTitle.FontSize = compact ? 12 : 14;
        FormalCardTitle.FontSize = compact ? 14 : 18;
        FormalBracketTitle.FontSize = compact ? 13 : 16;
        FormalStackTitle.FontSize = compact ? 12 : 15;
    }

    private void OnFloatCenter(object sender, RoutedEventArgs e)
    {
        if (_floatCenterWindow is not null) { _floatCenterWindow.Activate(); return; }
        var status = new TextBlock { TextWrapping = TextWrapping.Wrap, FontSize = 12 };
        var editor = new TextBox
        {
            Text = BlockText.Text,
            AcceptsReturn = true,
            TextWrapping = TextWrapping.Wrap,
            MinHeight = 320
        };
        var sync = new Button { Content = "同步回主编辑器" };
        sync.Click += (_, _) =>
        {
            BlockText.Text = editor.Text;
            SetStatus("浮出编辑器已同步回主编辑区；保存仍需主界面“保存块”/apply。");
        };
        var panel = new StackPanel { Spacing = 8, Padding = new Thickness(16) };
        panel.Children.Add(new TextBlock { Text = "IADE · 画布/文档（可编辑浮出）", FontSize = 16, FontWeight = Microsoft.UI.Text.FontWeights.SemiBold });
        panel.Children.Add(status);
        panel.Children.Add(editor);
        panel.Children.Add(sync);
        var window = new Window { Title = "IADE · 画布/文档", Content = new ScrollViewer { Content = panel } };
        var timer = DispatcherQueue.CreateTimer();
        timer.Interval = TimeSpan.FromMilliseconds(700);
        timer.Tick += (_, _) =>
        {
            status.Text = DocTitleText.Text + " · 当前块：" + (SelectedBlockId ?? "未选择")
                + Environment.NewLine + (string.IsNullOrWhiteSpace(ResultBox.Text) ? "尚无装配结果" : "已有装配结果");
        };
        CenterLane.Visibility = Visibility.Collapsed;
        LaneGrid.ColumnDefinitions[2].Width = new GridLength(0);
        _floatCenterHidden = true;
        window.Closed += (_, _) =>
        {
            timer.Stop(); _floatCenterTimer = null; _floatCenterWindow = null;
            if (_floatCenterHidden) { CenterLane.Visibility = Visibility.Visible; LaneGrid.ColumnDefinitions[2].Width = new GridLength(1, GridUnitType.Star); _floatCenterHidden = false; }
        };
        _floatCenterWindow = window; _floatCenterTimer = timer;
        timer.Start(); window.Activate();
        SetStatus("已浮出可编辑画布/文档；同步按钮回写主编辑区，关闭回停靠。");
    }

    private void OnFloatLeft(object sender, RoutedEventArgs e)
    {
        if (_floatLeftWindow is not null) { _floatLeftWindow.Activate(); return; }
        var docs = new ListView { Height = 360 };
        foreach (var doc in _documents)
            docs.Items.Add(doc["name"]?.GetValue<string>() ?? "document");
        docs.SelectedIndex = DocList.SelectedIndex;
        docs.SelectionChanged += (_, _) =>
        {
            if (docs.SelectedIndex >= 0 && docs.SelectedIndex < _documents.Count)
            {
                DocList.SelectedIndex = docs.SelectedIndex;
                SetStatus("浮出工作区已切换文档：" + (_documents[docs.SelectedIndex]["name"]?.GetValue<string>() ?? ""));
            }
        };
        var refresh = new Button { Content = "刷新列表" };
        refresh.Click += (_, _) =>
        {
            docs.Items.Clear();
            foreach (var doc in _documents) docs.Items.Add(doc["name"]?.GetValue<string>() ?? "document");
            docs.SelectedIndex = DocList.SelectedIndex;
        };
        var panel = new StackPanel { Spacing = 8, Padding = new Thickness(16) };
        panel.Children.Add(new TextBlock { Text = "IADE · 工作区（可切换文档）", FontSize = 16, FontWeight = Microsoft.UI.Text.FontWeights.SemiBold });
        panel.Children.Add(refresh);
        panel.Children.Add(docs);
        var window = new Window { Title = "IADE · 工作区", Content = new ScrollViewer { Content = panel } };
        _floatLeftWidth = _layout.LeftWidth;
        _floatLeftHidden = true;
        LeftLane.Visibility = Visibility.Collapsed;
        LeftColumn.Width = new GridLength(0);
        window.Closed += (_, _) =>
        {
            _floatLeftWindow = null;
            if (_floatLeftHidden) { _layout.LeftWidth = _floatLeftWidth; _layout.LeftCollapsed = false; ApplyLayout(); _floatLeftHidden = false; }
        };
        _floatLeftWindow = window;
        window.Activate();
        SetStatus("已浮出工作区；可在浮窗切换文档，关闭回停靠。");
    }

    private void OnFloatRight(object sender, RoutedEventArgs e)
    {
        if (_floatWindow is not null)
        {
            _floatWindow.Activate();
            return;
        }
        var text = new TextBlock { TextWrapping = TextWrapping.Wrap, FontSize = 13 };
        var goal = new TextBox { Text = AgentGoalBox.Text, PlaceholderText = "给 agent 的目标" };
        var planButton = new Button { Content = "生成计划" };
        var reportButton = new Button { Content = "Agent 生成报告" };
        planButton.Click += (_, _) => { AgentGoalBox.Text = goal.Text; OnAgentPlan(this, new RoutedEventArgs()); };
        reportButton.Click += (_, _) => { AgentGoalBox.Text = goal.Text; OnAgentReport(this, new RoutedEventArgs()); };
        var panel = new StackPanel { Spacing = 8, Padding = new Thickness(16) };
        panel.Children.Add(new TextBlock { Text = "IADE · Agent / 检查器（可操作浮出）", FontSize = 16, FontWeight = Microsoft.UI.Text.FontWeights.SemiBold });
        panel.Children.Add(text);
        panel.Children.Add(goal);
        panel.Children.Add(planButton);
        panel.Children.Add(reportButton);
        var window = new Window
        {
            Title = "IADE · 浮出面板",
            Content = new ScrollViewer { Content = panel }
        };
        var timer = DispatcherQueue.CreateTimer();
        timer.Interval = TimeSpan.FromMilliseconds(500);
        timer.Tick += (_, _) =>
        {
            var plan = _agentPlan is null ? "" : Environment.NewLine + "Agent plan: " + _agentPlan.ToJsonString();
            var result = string.IsNullOrWhiteSpace(ResultBox.Text) ? "" : Environment.NewLine + "结果预览：" + Environment.NewLine + ResultBox.Text;
            text.Text = RightStatus.Text + plan + result;
        };
        window.Closed += (_, _) =>
        {
            timer.Stop();
            _floatTimer = null;
            _floatWindow = null;
            if (_floatDockedHidden)
            {
                _layout.RightWidth = _floatDockWidth > 0 ? _floatDockWidth : WorkbenchLayoutStore.Default().RightWidth;
                _layout.RightCollapsed = false;
                ApplyLayout();
                _floatDockedHidden = false;
            }
        };
        _floatDockWidth = _layout.RightWidth;
        _floatDockedHidden = true;
        RightLane.Visibility = Visibility.Collapsed;
        RightColumn.Width = new GridLength(0);
        _floatWindow = window;
        _floatTimer = timer;
        timer.Start();
        window.Activate();
        SetStatus("已浮出 Agent/检查器实时面板；关闭浮窗会停靠回右车道。");
    }

    private void OnModuleDragStarting(UIElement sender, DragStartingEventArgs e)
    {
        e.Data.SetText("mod-brief");
        e.Data.Properties["module_id"] = "mod-brief";
        e.Data.Properties["module_title"] = "简报体";
    }

    private void OnAgentDragOver(object sender, DragEventArgs e)
    {
        e.AcceptedOperation = Windows.ApplicationModel.DataTransfer.DataPackageOperation.Copy;
    }

    private async void OnAgentDrop(object sender, DragEventArgs e)
    {
        string module = "mod-brief";
        try
        {
            if (e.DataView.Contains(Windows.ApplicationModel.DataTransfer.StandardDataFormats.Text))
                module = await e.DataView.GetTextAsync();
        }
        catch { }
        AgentGoalBox.Text = "处理模块 " + module + "：生成/审阅对应报告内容";
        var dialog = new ContentDialog
        {
            Title = "模块交给 Agent？",
            Content = "将使用当前模块生成报告，并按当前权限策略决定是否写盘。",
            PrimaryButtonText = "生成报告",
            CloseButtonText = "取消",
            DefaultButton = ContentDialogButton.Primary,
            XamlRoot = (App.MainWindow?.Content as FrameworkElement)?.XamlRoot
        };
        if (await dialog.ShowAsync() != ContentDialogResult.Primary) return;
        OnAgentReport(this, new RoutedEventArgs());
        SetStatus("已把 " + module + " 放入 Agent 车道并按当前策略生成报告。");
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

    private void OnRepair(object sender, RoutedEventArgs e)
    {
        if (!AppServices.Ensure()) { SetStatus(AppServices.Error ?? "core 未加载"); return; }
        var response = AppServices.IadeWorkspace!.Repair();
        if (!response.Ok) { SetStatus("修复失败：" + response.Error?.Code + " " + response.Error?.Message); return; }
        var rebuilt = response.Result?["rebuilt_blocks"]?.GetValue<int>() ?? 0;
        var missing = response.Result?["missing_objects"] is JsonArray missingArr ? missingArr.Count : 0;
        var orphans = response.Result?["orphan_annotations"] is JsonArray arr ? arr.Count : 0;
        Refresh();
        SetStatus($"修复：重建 {rebuilt} 个块缓存，缺失对象 {missing}，孤儿标注 {orphans}");
    }

    private void OnClearSearch(object sender, RoutedEventArgs e)
    {
        SearchBox.Text = "";
        _lastSearch = "";
        _searchOffset = 0;
        _searchTotal = 0;
        _hits.Clear();
        HitsList.Items.Clear();
        SetStatus("搜索已清空");
    }

    private void OnSearchKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key != Windows.System.VirtualKey.Enter) return;
        e.Handled = true;
        OnSearch(this, new RoutedEventArgs());
    }

    private void OnSearch(object sender, RoutedEventArgs e)
    {
        var query = SearchBox.Text.Trim();
        if (query.Length == 0) return;
        _lastSearch = query;
        _searchOffset = 0;
        RememberSearch(query);
        LoadSearchPage();
    }

    private void OnPrevHit(object sender, RoutedEventArgs e)
    {
        if (_hits.Count == 0) return;
        if (HitsList.SelectedIndex <= 0 && _searchOffset > 0)
        {
            _searchOffset = Math.Max(0, _searchOffset - SearchPageSize);
            LoadSearchPage();
            if (_hits.Count > 0) HitsList.SelectedIndex = _hits.Count - 1;
            return;
        }
        HitsList.SelectedIndex = (HitsList.SelectedIndex - 1 + _hits.Count) % _hits.Count;
    }

    private void OnNextHit(object sender, RoutedEventArgs e)
    {
        if (_hits.Count == 0) return;
        if (HitsList.SelectedIndex >= _hits.Count - 1 && _searchOffset + SearchPageSize < _searchTotal)
        {
            _searchOffset += SearchPageSize;
            LoadSearchPage();
            if (_hits.Count > 0) HitsList.SelectedIndex = 0;
            return;
        }
        HitsList.SelectedIndex = (HitsList.SelectedIndex + 1) % _hits.Count;
    }

    private void OnDeleteSearchHistory(object sender, RoutedEventArgs e)
    {
        if (SearchHistoryBox.SelectedItem is not string query) { SetStatus("先选择一条搜索历史"); return; }
        _searchHistory.Remove(query);
        RefreshSearchHistory();
        PersistSearchHistory();
        SetStatus("已删除历史：" + query);
    }

    private void OnClearSearchHistory(object sender, RoutedEventArgs e)
    {
        _searchHistory.Clear();
        RefreshSearchHistory();
        try { if (File.Exists(SearchHistoryPath)) File.Delete(SearchHistoryPath); } catch { }
        SetStatus("搜索历史已清空");
    }

    private void OnSearchHistory(object sender, SelectionChangedEventArgs e)
    {
        if (SearchHistoryBox.SelectedItem is not string query) return;
        SearchBox.Text = query;
        OnSearch(this, new RoutedEventArgs());
    }

    private void LoadSearchHistory()
    {
        try
        {
            if (!File.Exists(SearchHistoryPath)) return;
            if (JsonNode.Parse(File.ReadAllText(SearchHistoryPath)) is JsonArray rows)
                foreach (var row in rows)
                    if (row?.GetValue<string>() is string q && q.Length > 0) _searchHistory.Add(q);
            RefreshSearchHistory();
        }
        catch { }
    }

    private void RememberSearch(string query)
    {
        _searchHistory.RemoveAll(q => q == query);
        _searchHistory.Insert(0, query);
        if (_searchHistory.Count > 20) _searchHistory.RemoveRange(20, _searchHistory.Count - 20);
        RefreshSearchHistory();
        PersistSearchHistory();
    }

    private void PersistSearchHistory()
    {
        try
        {
            var dir = Path.GetDirectoryName(SearchHistoryPath)!;
            Directory.CreateDirectory(dir);
            File.WriteAllText(SearchHistoryPath, new JsonArray(_searchHistory.Select(q => (JsonNode)JsonValue.Create(q)!).ToArray()).ToJsonString());
        }
        catch { }
    }

    private void RefreshSearchHistory()
    {
        if (SearchHistoryBox is null) return;
        SearchHistoryBox.Items.Clear();
        foreach (var query in _searchHistory) SearchHistoryBox.Items.Add(query);
    }

    private void OnNextSearchPage(object sender, RoutedEventArgs e)
    {
        if (_lastSearch.Length == 0 || _searchOffset + SearchPageSize >= _searchTotal) return;
        _searchOffset += SearchPageSize;
        LoadSearchPage();
    }

    private void LoadSearchPage()
    {
        if (!AppServices.Ensure()) return;
        var field = SearchFilterBox.SelectedIndex switch { 1 => "title", 2 => "text", _ => "all" };
        var sort = SearchSortBox.SelectedIndex == 1 ? "title" : "default";
        var response = AppServices.IadeWorkspace!.Search(_lastSearch, SearchPageSize, _searchOffset, field, sort);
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
                HitsList.Items.Add(HitView(node["name"]?.GetValue<string>() ?? "?", node["text"]?.GetValue<string>() ?? "", _lastSearch));
            }
        }
        _searchTotal = response.Result?["total"]?.GetValue<int>() ?? n;
        if (_searchTotal == 0) SetStatus("命中 0 个块");
        else if (_searchOffset + n < _searchTotal) SetStatus($"显示 {_searchOffset + 1}-{_searchOffset + n}/{_searchTotal} 个命中（可下一页）");
        else SetStatus($"显示 {_searchOffset + 1}-{_searchOffset + n}/{_searchTotal} 个命中（已到末页）");
    }

    private static Microsoft.UI.Xaml.Controls.RichTextBlock HitView(string name, string text, string query)
    {
        var block = new Microsoft.UI.Xaml.Controls.RichTextBlock { TextWrapping = TextWrapping.Wrap, FontSize = 12 };
        var para = new Microsoft.UI.Xaml.Documents.Paragraph();
        para.Inlines.Add(new Microsoft.UI.Xaml.Documents.Run { Text = name + " · " });
        if (query.Length == 0)
        {
            para.Inlines.Add(new Microsoft.UI.Xaml.Documents.Run { Text = text });
        }
        else
        {
            var index = 0;
            while (index < text.Length)
            {
                var at = text.IndexOf(query, index, StringComparison.OrdinalIgnoreCase);
                if (at < 0) { para.Inlines.Add(new Microsoft.UI.Xaml.Documents.Run { Text = text[index..] }); break; }
                if (at > index) para.Inlines.Add(new Microsoft.UI.Xaml.Documents.Run { Text = text[index..at] });
                para.Inlines.Add(new Microsoft.UI.Xaml.Documents.Run
                {
                    Text = text.Substring(at, query.Length),
                    FontWeight = Microsoft.UI.Text.FontWeights.Bold,
                    Foreground = new Microsoft.UI.Xaml.Media.SolidColorBrush(Windows.UI.Color.FromArgb(255, 0xE8, 0xB3, 0x39))
                });
                index = at + query.Length;
            }
        }
        block.Blocks.Add(para);
        return block;
    }

    private void OnHitSelected(object sender, SelectionChangedEventArgs e)
    {
        if (HitsList.SelectedIndex < 0 || HitsList.SelectedIndex >= _hits.Count) return;
        var hit = _hits[HitsList.SelectedIndex];
        var doc = hit["document_id"]?.GetValue<string>();
        var block = hit["block_id"]?.GetValue<string>();
        if (doc is not null) SelectDocById(doc);
        if (block is not null) SelectBlockById(block);
        if (_lastSearch.Length > 0)
        {
            var at = BlockText.Text.IndexOf(_lastSearch, StringComparison.OrdinalIgnoreCase);
            if (at >= 0)
            {
                BlockText.Focus(FocusState.Programmatic);
                BlockText.SelectionStart = at;
                BlockText.SelectionLength = _lastSearch.Length;
                SetStatus($"命中 {HitsList.SelectedIndex + 1}/{_hits.Count} · {_lastSearch} @ {at}");
            }
        }
    }

    private void SelectBlockById(string id)
    {
        var index = _blocks.FindIndex(b => b["id"]?.GetValue<string>() == id);
        if (index >= 0) BlockList.SelectedIndex = index;
    }

    private void OnPagingSample(object sender, RoutedEventArgs e)
    {
        if (!AppServices.Ensure()) { SetStatus(AppServices.Error ?? "core 未加载"); return; }
        var sb = new System.Text.StringBuilder();
        sb.AppendLine("# 分页样本");
        sb.AppendLine();
        for (var i = 1; i <= 60; i++)
        {
            sb.AppendLine($"NEEDLE paragraph {i}: 这是第 {i} 段用于验证搜索分页的正文。");
            sb.AppendLine();
        }
        var response = AppServices.IadeWorkspace!.ImportText("iade-paging-sample.md", sb.ToString());
        if (!response.Ok) { SetStatus(response.Error?.Code + ": " + response.Error?.Message); return; }
        Refresh();
        SelectDocById(response.Result?["document"]?["id"]?.GetValue<string>() ?? "");
        SetStatus("已导入分页样本：60 段 NEEDLE；可搜索并翻页。");
    }

    private void OnExportAssetDefault(object sender, RoutedEventArgs e)
    {
        if (!AppServices.Ensure()) { SetStatus(AppServices.Error ?? "core 未加载"); return; }
        var doc = SelectedDocId;
        if (doc is null) { SetStatus("先选择文档"); return; }
        var outDir = Path.Combine(HomePaths.DataHome(), "assets", DateTime.Now.ToString("yyyyMMdd-HHmmss"));
        Directory.CreateDirectory(outDir);
        var block = SelectedBlockId;
        var response = AppServices.IadeWorkspace!.CreateAsset(doc, outDir, block is null ? null : new[] { block });
        if (!response.Ok) { SetStatus("资产导出失败：" + response.Error?.Code + " " + response.Error?.Message); return; }
        var manifest = response.Result?["path"]?.GetValue<string>()
            ?? response.Result?["manifest_path"]?.GetValue<string>()
            ?? outDir;
        _lastAssetManifest = manifest;
        try { Directory.CreateDirectory(Path.GetDirectoryName(LastAssetPath)!); File.WriteAllText(LastAssetPath, manifest); } catch { }
        _artifacts.RemoveAll(a => a["id"]?.GetValue<string>() == "asset-export");
        if (File.Exists(manifest))
        {
            var digest = Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(manifest))).ToLowerInvariant();
            _artifacts.Add(new JsonObject
            {
                ["id"] = "asset-export", ["type"] = "artifact", ["label"] = "asset manifest",
                ["digest"] = digest, ["ref"] = manifest
            });
            RefreshFormalModule();
        }
        SetStatus("资产已导出：" + manifest);
    }

    private void OnVerifyAsset(object sender, RoutedEventArgs e)
    {
        if (string.IsNullOrWhiteSpace(_lastAssetManifest) || !File.Exists(_lastAssetManifest))
        {
            SetStatus("先导出资产，或 manifest 不存在");
            return;
        }
        var response = AppServices.IadeWorkspace!.VerifyAsset(_lastAssetManifest);
        SetStatus(response.Ok
            ? "资产验证通过：" + (response.Result?["id"]?.GetValue<string>() ?? _lastAssetManifest)
            : "资产验证失败：" + response.Error?.Code + " " + response.Error?.Message);
    }

    private void OnThreeSourceDemo(object sender, RoutedEventArgs e)
    {
        try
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
        DispatcherQueue.TryEnqueue(() =>
        {
            Refresh();
            if (firstDoc is not null) SelectDocById(firstDoc);
            SetStatus($"三源 demo：导入 {imported.Count} 篇，各 1 标注/claim；PDF+MD+HTML");
        });
        }
        catch (Exception ex)
        {
            try
            {
                File.AppendAllText(Path.Combine(HomePaths.DataHome(), "workbench-error.log"), DateTimeOffset.Now + " " + ex + Environment.NewLine);
            }
            catch { }
            SetStatus("三源 demo 异常：" + ex.Message);
        }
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
        ClaimEvidenceList.Items.Clear();
        if (response.Result?["blocks"] is JsonArray blocks)
        {
            foreach (var node in blocks.OfType<JsonObject>())
            {
                _blocks.Add(node);
                var text = node["text"]?.GetValue<string>() ?? "";
                BlockList.Items.Add("[" + (node["kind"]?.GetValue<string>() ?? "?") + "] " + (text.Length > 120 ? text[..120] + "…" : text));
                ClaimEvidenceList.Items.Add((node["id"]?.GetValue<string>() ?? "?") + " · " + (text.Length > 60 ? text[..60] + "…" : text));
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
            if (_module.Count == 0) _module = JsonNode.Parse(SampleModuleJson)!.AsObject();
            var module = _module;
            var response = AppServices.IadeWorkspace!.WorkbenchGraph(new[] { module }, EvidenceToggle.IsOn, _artifacts);
            if (!response.Ok)
            {
                FormalModuleMeta.Text = "formal · mod-brief · 图投影失败：" + (response.Error?.Code ?? "unknown");
                return;
            }
            var nodes = response.Result?["graph"]?["nodes"] as JsonArray;
            var nodeCount = nodes?.Count ?? 0;
            var annotationCount = nodes?.Count(n => n?["type"]?.GetValue<string>() == "annotation") ?? 0;
            var claimCount = nodes?.Count(n => n?["type"]?.GetValue<string>() == "claim") ?? 0;
            var moduleId = module["id"]?.GetValue<string>() ?? "mod-brief";
            var moduleTitle = module["title"]?.GetValue<string>() ?? "简报体";
            FormalModuleTitle.Text = moduleTitle;
            FormalCardTitle.Text = FormalBracketTitle.Text = FormalStackTitle.Text = moduleTitle;
            FormalModuleMeta.Text = $"formal · {moduleId} · {nodeCount} 节点 · {annotationCount} 标注 · {claimCount} claim";
            FormalCardMeta.Text = FormalBracketMeta.Text = FormalStackMeta.Text = FormalModuleMeta.Text;
            FormalCardStatus.Text = claimCount > 0 ? "verified · " + claimCount : "candidate";
            FillAdeNodes(response);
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

    private async void OnLoadModule(object sender, RoutedEventArgs e)
    {
        var picker = new Windows.Storage.Pickers.FileOpenPicker();
        picker.FileTypeFilter.Add(".json");
        if (App.MainWindow is not null)
            WinRT.Interop.InitializeWithWindow.Initialize(picker, WinRT.Interop.WindowNative.GetWindowHandle(App.MainWindow));
        var file = await picker.PickSingleFileAsync();
        if (file is null) return;
        try
        {
            var parsed = JsonNode.Parse(File.ReadAllText(file.Path)) as JsonObject;
            if (parsed is null || parsed["schema"]?.GetValue<string>() != "nf-module/1")
            {
                SetStatus("模块文件不是 nf-module/1");
                return;
            }
            _module = parsed;
            RefreshFormalModule();
            SetStatus("已载入模块：" + (parsed["title"]?.GetValue<string>() ?? file.Name));
        }
        catch (Exception ex)
        {
            SetStatus("模块解析失败：" + ex.Message);
        }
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
        if (!on) ClaimPreview.Visibility = Visibility.Collapsed; else RenderClaimPreview();
        RefreshFormalModule();
        SetStatus(on ? "证据层：开（W4 接入 claim 回指）" : "证据层：关");
    }

    private void OnClaimCreate(object sender, RoutedEventArgs e)
    {
        var doc = SelectedDocId;
        var block = SelectedBlockId;
        if (doc is null || block is null) { SetStatus("先选择文档和块"); return; }
        var selected = BlockText.SelectionLength > 0 ? BlockText.SelectedText.Trim() : "";
        var text = !string.IsNullOrWhiteSpace(selected)
            ? selected
            : string.IsNullOrWhiteSpace(AnnotationBox.Text) ? BlockText.Text.Trim() : AnnotationBox.Text.Trim();
        if (string.IsNullOrWhiteSpace(text)) { SetStatus("claim 文本为空"); return; }
        var chosen = ClaimEvidenceList.SelectedItems.OfType<string>()
            .Select(item => item.Split(" · ")[0])
            .Where(id => id.Length > 0)
            .ToArray();
        var refs = ClaimEvidenceBox.Text.Split(new[] { ',', ';', ' ' }, StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries);
        var evidence = chosen.Length > 0 ? chosen : refs.Length > 0 ? refs : new[] { block };
        var response = AppServices.IadeWorkspace!.ClaimCreate(doc, block, text, evidence);
        SetStatus(response.Ok
            ? (selected.Length > 0 ? $"claim 已创建（选中 {selected.Length} 字）" : "claim 已创建")
            : (response.Error?.Code + ": " + response.Error?.Message));
        if (response.Ok) OnDocSelected(this, null!);
    }

    private void OnClaimSelected(object sender, SelectionChangedEventArgs e)
    {
        if (ClaimList.SelectedIndex < 0 || ClaimList.SelectedIndex >= _claims.Count) return;
        AnnotationBox.Text = _claims[ClaimList.SelectedIndex]["text"]?.GetValue<string>() ?? "";
        RenderClaimPreview();
    }

    private void RenderClaimPreview()
    {
        ClaimPreview.Blocks.Clear();
        if (ClaimList.SelectedIndex < 0 || ClaimList.SelectedIndex >= _claims.Count)
        {
            ClaimPreview.Visibility = Visibility.Collapsed;
            return;
        }
        var claim = _claims[ClaimList.SelectedIndex];
        var anchor = claim["span"] as JsonArray ?? claim["sentence_span"] as JsonArray;
        var text = BlockText.Text;
        if (anchor is null || anchor.Count != 2) { ClaimPreview.Visibility = Visibility.Collapsed; return; }
        var start = Math.Clamp(anchor[0]?.GetValue<int>() ?? 0, 0, text.Length);
        var end = Math.Clamp(anchor[1]?.GetValue<int>() ?? start, start, text.Length);
        var p = new Microsoft.UI.Xaml.Documents.Paragraph();
        p.Inlines.Add(new Microsoft.UI.Xaml.Documents.Run { Text = text[..start] });
        p.Inlines.Add(new Microsoft.UI.Xaml.Documents.Run
        {
            Text = text[start..end],
            FontWeight = Microsoft.UI.Text.FontWeights.Bold,
            Foreground = new Microsoft.UI.Xaml.Media.SolidColorBrush(Windows.UI.Color.FromArgb(255, 0xE8, 0xB3, 0x39))
        });
        p.Inlines.Add(new Microsoft.UI.Xaml.Documents.Run { Text = text[end..] });
        ClaimPreview.Blocks.Add(p);
        ClaimPreview.Visibility = Visibility.Visible;
    }

    private void OnSelectClaimText(object sender, RoutedEventArgs e)
    {
        if (ClaimList.SelectedIndex < 0 || ClaimList.SelectedIndex >= _claims.Count) { SetStatus("先选择 claim"); return; }
        var claim = _claims[ClaimList.SelectedIndex];
        var anchor = claim["span"] as JsonArray ?? claim["sentence_span"] as JsonArray;
        if (anchor is null || anchor.Count != 2) { SetStatus("claim 没有可定位的 span"); return; }
        var start = Math.Clamp(anchor[0]?.GetValue<int>() ?? 0, 0, BlockText.Text.Length);
        var end = Math.Clamp(anchor[1]?.GetValue<int>() ?? start, start, BlockText.Text.Length);
        BlockText.Focus(FocusState.Programmatic);
        BlockText.SelectionStart = start;
        BlockText.SelectionLength = end - start;
        SetStatus($"已选中 claim 文本 {end - start} 字；可继续创建子 claim");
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

    private void ApplyPolicy()
    {
        _policyReady = false;
        PolicyProfile.SelectedIndex = _policy.Profile switch
        {
            AgentProfile.Balanced => 1,
            AgentProfile.Power => 2,
            AgentProfile.Custom => 3,
            _ => 0
        };
        DisclaimerCheck.IsChecked = _policy.DisclaimerAccepted;
        AuditModeBox.SelectedIndex = _policy.Audit switch
        {
            AgentAuditMode.Auto => 1,
            AgentAuditMode.On => 2,
            _ => 0
        };
        _policyReady = true;
        var resolved = AgentPolicyStore.Resolve(_policy);
        PolicyChip.Text = resolved.Summary;
        AgentRunButton.IsEnabled = false;
        AgentPlanButton.IsEnabled = true;
        AgentStatus.Text = resolved.NeedsDisclaimer
            ? "Power/Custom 需要免责声明；已回退 Safe。"
            : "权限解析：" + resolved.Summary;
    }

    private void OnPolicyChanged(object sender, SelectionChangedEventArgs e)
    {
        if (!_policyReady) return;
        _policy.Profile = PolicyProfile.SelectedIndex switch
        {
            1 => AgentProfile.Balanced,
            2 => AgentProfile.Power,
            3 => AgentProfile.Custom,
            _ => AgentProfile.Safe
        };
        _policy.Audit = AuditModeBox.SelectedIndex switch
        {
            1 => AgentAuditMode.Auto,
            2 => AgentAuditMode.On,
            _ => AgentAuditMode.Off
        };
        _policyStore.Save(_policy);
        ApplyPolicy();
    }

    private void OnDisclaimerChanged(object sender, RoutedEventArgs e)
    {
        if (!_policyReady) return;
        _policy.DisclaimerAccepted = DisclaimerCheck.IsChecked == true;
        _policy.DisclaimerAcceptedAt = _policy.DisclaimerAccepted ? DateTimeOffset.UtcNow.ToString("O") : null;
        _policyStore.Save(_policy);
        ApplyPolicy();
    }

    private void OnAgentPlan(object sender, RoutedEventArgs e)
    {
        if (!AppServices.Ensure()) { AgentStatus.Text = AppServices.Error ?? "core 未加载"; return; }
        var goal = AgentGoalBox.Text.Trim();
        if (goal.Length == 0) { AgentStatus.Text = "先写目标"; return; }
        var text = string.Join(Environment.NewLine + Environment.NewLine, _blocks.Select(b => b["text"]?.GetValue<string>() ?? "").Where(t => !string.IsNullOrWhiteSpace(t)));
        if (text.Length == 0) text = BlockText.Text;
        var profile = AgentPolicyStore.Resolve(_policy).EffectiveProfile;
        var mode = profile == AgentProfile.Safe ? "suggest" : "co_pilot";
        if (_agentSteps.Count > 0)
        {
            var steps = new JsonArray();
            foreach (var step in _agentSteps) steps.Add(step.DeepClone());
            var custom = new JsonObject
            {
                ["schema"] = "nf-agent-plan/1",
                ["id"] = "ap_" + DateTime.UtcNow.ToString("yyyyMMddHHmmss"),
                ["goal"] = goal,
                ["mode"] = mode,
                ["context"] = new JsonObject { ["selection"] = SelectedDocId ?? "" },
                ["steps"] = steps,
                ["budget"] = new JsonObject { ["max_steps"] = Math.Max(1, _agentSteps.Count), ["max_tokens"] = 4000, ["max_seconds"] = 120 },
                ["permissions"] = new JsonObject { ["profile"] = mode, ["scopes"] = new JsonArray { "draft", "project" } },
                ["status"] = "planned"
            };
            var customCheck = AppServices.Agent!.CheckPlanObject(custom);
            if (!customCheck.Ok) { AgentStatus.Text = "计划校验失败：" + customCheck.Error?.Code + " " + customCheck.Error?.Message; return; }
            _agentPlan = custom;
            AgentPlanList.Items.Clear();
            foreach (var step in _agentSteps)
                AgentPlanList.Items.Add((step["id"]?.GetValue<string>() ?? "?") + " · " + (step["tool"]?.GetValue<string>() ?? "?") + " · " + (step["risk"]?.GetValue<string>() ?? "?"));
            AgentRunButton.IsEnabled = true;
            AgentStepButton.IsEnabled = true;
            AgentCancelButton.IsEnabled = true;
            AgentResumeButton.IsEnabled = false;
            AgentRetryButton.IsEnabled = true;
            _agentCursor = 0;
            _agentCancelled = false;
            SaveAgentRun();
            AgentStatus.Text = $"计划已校验：{_agentSteps.Count} 步；写工具需要当前 grant。";
            return;
        }
        var plan = new JsonObject
        {
            ["schema"] = "nf-agent-plan/1",
            ["id"] = "ap_" + DateTime.UtcNow.ToString("yyyyMMddHHmmss"),
            ["goal"] = goal,
            ["mode"] = mode,
            ["context"] = new JsonObject { ["selection"] = SelectedDocId ?? "" },
            ["steps"] = new JsonArray
            {
                new JsonObject
                {
                    ["id"] = "s001",
                    ["tool"] = "fulltext-search",
                    ["args"] = new JsonObject
                    {
                        ["documents"] = new JsonArray
                        {
                            new JsonObject { ["id"] = SelectedDocId ?? "workbench", ["title"] = DocTitleText.Text, ["text"] = text }
                        },
                        ["query"] = goal,
                        ["limit"] = 5
                    },
                    ["effect"] = "read",
                    ["risk"] = "R0",
                    ["reversible"] = true,
                    ["status"] = "pending"
                }
            },
            ["budget"] = new JsonObject { ["max_steps"] = 3, ["max_tokens"] = 2000, ["max_seconds"] = 30 },
            ["permissions"] = new JsonObject
            {
                ["profile"] = mode,
                ["scopes"] = new JsonArray { "draft", "project" }
            },
            ["status"] = "planned"
        };
        var check = AppServices.Agent!.CheckPlanObject(plan);
        if (!check.Ok)
        {
            AgentStatus.Text = "计划校验失败：" + check.Error?.Code + " " + check.Error?.Message;
            return;
        }
        _agentPlan = plan;
        AgentPlanList.Items.Clear();
        AgentPlanList.Items.Add("s001 · fulltext-search · R0 · read");
        AgentRunButton.IsEnabled = true;
        AgentStepButton.IsEnabled = true;
        AgentCancelButton.IsEnabled = true;
        AgentResumeButton.IsEnabled = false;
        AgentRetryButton.IsEnabled = true;
        _agentCursor = 0;
        _agentCancelled = false;
        SaveAgentRun();
        AgentStatus.Text = "计划已校验；可执行只读工具。";
    }

    private void OnAgentExport(object sender, RoutedEventArgs e)
    {
        if (!AppServices.Ensure()) { AgentStatus.Text = AppServices.Error ?? "core 未加载"; return; }
        if (string.IsNullOrWhiteSpace(ResultBox.Text)) { AgentStatus.Text = "先生成/装配结果"; return; }
        var outDir = Path.Combine(HomePaths.DataHome(), "agent-exports", DateTime.Now.ToString("yyyyMMdd-HHmmss"));
        Directory.CreateDirectory(outDir);
        var plan = new JsonObject
        {
            ["schema"] = "nf-agent-plan/1",
            ["id"] = "ap_" + DateTime.UtcNow.ToString("yyyyMMddHHmmss"),
            ["goal"] = "导出当前工作台结果",
            ["mode"] = "co_pilot",
            ["steps"] = new JsonArray
            {
                new JsonObject
                {
                    ["id"] = "s001", ["tool"] = "export",
                    ["args"] = new JsonObject
                    {
                        ["format"] = "md", ["markdown"] = ResultBox.Text,
                        ["title"] = "Workbench result", ["out_dir"] = outDir
                    },
                    ["effect"] = "write", ["risk"] = "R1", ["reversible"] = true
                }
            },
            ["budget"] = new JsonObject { ["max_steps"] = 1, ["max_tokens"] = 1000, ["max_seconds"] = 30 },
            ["permissions"] = new JsonObject { ["profile"] = "co_pilot", ["scopes"] = new JsonArray { "draft", "project" } },
            ["status"] = "planned"
        };
        var response = AppServices.Agent!.ExecutePlanObject(plan, AgentPolicyStore.ToGrant(_policy));
        AgentStatus.Text = response.Ok
            ? "Agent 导出：" + (response.Result?["verdict"]?.GetValue<string>() ?? "?") + " · " + outDir
            : "Agent 导出失败：" + response.Error?.Code + " " + response.Error?.Message;
    }

    private void OnAgentReport(object sender, RoutedEventArgs e)
    {
        if (!AppServices.Ensure()) { AgentStatus.Text = AppServices.Error ?? "core 未加载"; return; }
        var text = string.Join(Environment.NewLine + Environment.NewLine, _blocks.Select(b => b["text"]?.GetValue<string>() ?? "").Where(t => !string.IsNullOrWhiteSpace(t)));
        if (string.IsNullOrWhiteSpace(text)) text = BlockText.Text;
        if (string.IsNullOrWhiteSpace(text)) { AgentStatus.Text = "没有可生成正文"; return; }
        var resolved = AgentPolicyStore.Resolve(_policy);
        var outDir = resolved.ReadOnly ? null : Path.Combine(HomePaths.DataHome(), "agent-reports", DateTime.Now.ToString("yyyyMMdd-HHmmss"));
        var title = string.IsNullOrWhiteSpace(DocTitleText.Text) || DocTitleText.Text == "未选择文档" ? "Agent report" : DocTitleText.Text;
        var response = AppServices.Production!.AgentReport(title, text, AgentPolicyStore.ToJson(_policy), _module, outDir);
        if (!response.Ok)
        {
            AgentStatus.Text = "Agent 报告失败：" + response.Error?.Code + " " + response.Error?.Message;
            return;
        }
        ResultBox.Text = response.Result?["markdown"]?.GetValue<string>() ?? "";
        PlanList.Items.Clear();
        if (response.Result?["plan"]?["steps"] is JsonArray steps)
            foreach (var step in steps.OfType<JsonObject>())
                PlanList.Items.Add((step["id"]?.GetValue<string>() ?? "?") + " · " + (step["executor"]?.GetValue<string>() ?? "?"));
        AgentStatus.Text = outDir is null
            ? "Agent 生成报告（Safe 只读，未导出）"
            : "Agent 生成报告并导出：" + outDir;
    }

    private void OnAgentAutoPlan(object sender, RoutedEventArgs e)
    {
        var goal = AgentGoalBox.Text.Trim();
        if (goal.Length == 0) { AgentStatus.Text = "先写目标"; return; }
        var text = string.Join(Environment.NewLine + Environment.NewLine, _blocks.Select(b => b["text"]?.GetValue<string>() ?? "").Where(t => !string.IsNullOrWhiteSpace(t)));
        if (string.IsNullOrWhiteSpace(text)) text = BlockText.Text;
        OnAgentClearSteps(this, new RoutedEventArgs());
        var docs = new JsonArray { new JsonObject { ["id"] = SelectedDocId ?? "workbench", ["title"] = DocTitleText.Text, ["text"] = text } };
        _agentSteps.Add(new JsonObject
        {
            ["id"] = "s001", ["tool"] = "fulltext-search",
            ["args"] = new JsonObject { ["documents"] = docs, ["query"] = goal, ["limit"] = 5 },
            ["effect"] = "read", ["risk"] = "R0", ["reversible"] = true, ["status"] = "pending"
        });
        if (goal.Contains("质量") || goal.Contains("检查") || goal.Contains("review", StringComparison.OrdinalIgnoreCase))
        {
            _agentSteps.Add(new JsonObject
            {
                ["id"] = "s002", ["tool"] = "quality-lite",
                ["args"] = new JsonObject { ["text"] = text },
                ["effect"] = "read", ["risk"] = "R0", ["reversible"] = true, ["status"] = "pending"
            });
        }
        AgentStepList.Items.Clear();
        foreach (var step in _agentSteps)
            AgentStepList.Items.Add(step["id"]?.GetValue<string>() + " · " + step["tool"]?.GetValue<string>());
        OnAgentPlan(this, new RoutedEventArgs());
        AgentStatus.Text = $"自动编排：{_agentSteps.Count} 步；" + AgentStatus.Text;
    }

    private void OnAgentAddStep(object sender, RoutedEventArgs e)
    {
        var tool = (AgentToolBox.SelectedItem as ComboBoxItem)?.Content?.ToString() ?? "fulltext-search";
        JsonObject args;
        var raw = AgentArgsBox.Text.Trim();
        if (raw.Length == 0) args = new JsonObject();
        else
        {
            try { args = JsonNode.Parse(raw) as JsonObject ?? new JsonObject { ["value"] = raw }; }
            catch (Exception ex) { AgentStatus.Text = "参数不是 JSON：" + ex.Message; return; }
        }
        var write = tool is "assemble" or "export";
        var step = new JsonObject
        {
            ["id"] = "s" + (_agentSteps.Count + 1).ToString("000"),
            ["tool"] = tool,
            ["args"] = args,
            ["effect"] = write ? "write" : "read",
            ["risk"] = write ? "R1" : "R0",
            ["reversible"] = true,
            ["status"] = "pending"
        };
        _agentSteps.Add(step);
        AgentStepList.Items.Add(step["id"]?.GetValue<string>() + " · " + tool + " · " + (write ? "write" : "read") + " · " + (write ? "R1" : "R0"));
        AgentStatus.Text = "已加步骤 " + tool + "；点“生成计划”校验。";
    }

    private void OnAgentRemoveStep(object sender, RoutedEventArgs e)
    {
        if (_agentSteps.Count == 0) { AgentStatus.Text = "没有步骤"; return; }
        _agentSteps.RemoveAt(_agentSteps.Count - 1);
        AgentStepList.Items.RemoveAt(AgentStepList.Items.Count - 1);
        AgentStatus.Text = "已移除最后一步；剩余 " + _agentSteps.Count;
    }

    private void OnAgentClearSteps(object sender, RoutedEventArgs e)
    {
        _agentSteps.Clear();
        AgentStepList.Items.Clear();
        AgentStatus.Text = "步骤已清空。";
    }

    private void OnAgentStep(object sender, RoutedEventArgs e)
    {
        if (_agentPlan is null) { AgentStatus.Text = "先生成计划"; return; }
        if (_agentCancelled) { AgentStatus.Text = "已取消；请重新生成计划"; return; }
        if (_agentPlan["steps"] is not JsonArray steps || _agentCursor >= steps.Count)
        {
            AgentStatus.Text = "所有步骤已执行";
            AgentStepButton.IsEnabled = false;
            return;
        }
        var step = steps[_agentCursor] as JsonObject;
        if (step is null) { AgentStatus.Text = "步骤格式错误"; return; }
        var one = _agentPlan.DeepClone().AsObject();
        one["steps"] = new JsonArray { step.DeepClone() };
        if (one["budget"] is JsonObject budget) budget["max_steps"] = 1;
        var response = AppServices.Agent!.ExecutePlanObject(one, AgentPolicyStore.ToGrant(_policy));
        var verdict = response.Ok ? (response.Result?["verdict"]?.GetValue<string>() ?? "?") : "error";
        AgentStatus.Text = $"步骤 {_agentCursor + 1}/{steps.Count} · {step["tool"]?.GetValue<string>()} · {verdict}";
        _agentCursor++;
        SaveAgentRun();
        if (_agentCursor >= steps.Count) AgentStepButton.IsEnabled = false;
    }

    private void OnAgentCancel(object sender, RoutedEventArgs e)
    {
        _agentCancelled = true;
        AgentStepButton.IsEnabled = false;
        AgentRunButton.IsEnabled = false;
        AgentCancelButton.IsEnabled = false;
        AgentResumeButton.IsEnabled = _agentPlan is not null;
        SaveAgentRun();
        AgentStatus.Text = "Agent 已取消；已完成的步骤保留";
    }

    private void OnAgentLoadRun(object sender, RoutedEventArgs e)
    {
        try
        {
            if (!File.Exists(AgentRunPath)) { AgentStatus.Text = "没有已保存的 Agent 运行"; return; }
            var node = JsonNode.Parse(File.ReadAllText(AgentRunPath)) as JsonObject;
            if (node?["plan"] is not JsonObject plan) { AgentStatus.Text = "Agent 运行文件损坏"; return; }
            _agentPlan = plan;
            _agentCursor = node["cursor"]?.GetValue<int>() ?? 0;
            _agentCancelled = node["cancelled"]?.GetValue<bool>() ?? false;
            AgentPlanList.Items.Clear();
            if (plan["steps"] is JsonArray steps)
                foreach (var step in steps.OfType<JsonObject>())
                    AgentPlanList.Items.Add((step["id"]?.GetValue<string>() ?? "?") + " · " + (step["tool"]?.GetValue<string>() ?? "?"));
            AgentRunButton.IsEnabled = true;
            AgentStepButton.IsEnabled = !_agentCancelled && _agentCursor < (plan["steps"] as JsonArray)?.Count;
            AgentCancelButton.IsEnabled = !_agentCancelled;
            AgentResumeButton.IsEnabled = _agentCancelled;
            AgentStatus.Text = $"已恢复：游标 {_agentCursor} · {(_agentCancelled ? "已取消" : "可继续")}";
        }
        catch (Exception ex) { AgentStatus.Text = "恢复失败：" + ex.Message; }
    }

    private void SaveAgentRun()
    {
        if (_agentPlan is null) return;
        try
        {
            var dir = Path.GetDirectoryName(AgentRunPath)!;
            Directory.CreateDirectory(dir);
            var payload = new JsonObject
            {
                ["plan"] = _agentPlan.DeepClone(),
                ["cursor"] = _agentCursor,
                ["cancelled"] = _agentCancelled,
                ["saved_at"] = DateTimeOffset.UtcNow.ToString("O")
            };
            File.WriteAllText(AgentRunPath, payload.ToJsonString(new System.Text.Json.JsonSerializerOptions { WriteIndented = true }));
        }
        catch { }
    }

    private void OnAgentResume(object sender, RoutedEventArgs e)
    {
        if (_agentPlan is null) { AgentStatus.Text = "先生成计划"; return; }
        _agentCancelled = false;
        AgentStepButton.IsEnabled = _agentPlan["steps"] is JsonArray steps && _agentCursor < steps.Count;
        AgentRunButton.IsEnabled = true;
        AgentCancelButton.IsEnabled = true;
        AgentResumeButton.IsEnabled = false;
        SaveAgentRun();
        AgentStatus.Text = $"已继续；下一步 {_agentCursor + 1}";
    }

    private void OnAgentExecute(object sender, RoutedEventArgs e)
    {
        _agentCancelled = false;
        if (_agentPlan is null) { AgentStatus.Text = "先生成计划"; return; }
        var response = AppServices.Agent!.ExecutePlanObject(_agentPlan, AgentPolicyStore.ToGrant(_policy));
        if (!response.Ok)
        {
            AgentStatus.Text = "执行失败：" + response.Error?.Code + " " + response.Error?.Message;
            return;
        }
        var verdict = response.Result?["verdict"]?.GetValue<string>() ?? "?";
        var events = response.Result?["events"] as JsonArray;
        _agentCursor = (_agentPlan["steps"] as JsonArray)?.Count ?? _agentCursor;
        SaveAgentRun();
        AgentStatus.Text = $"执行 {verdict}，事件 {events?.Count ?? 0}；可重试。";
        AgentPlanList.Items.Clear();
        if (events is not null)
            foreach (var ev in events.OfType<JsonObject>())
                AgentPlanList.Items.Add((ev["step_id"]?.GetValue<string>() ?? "?") + " · " + (ev["status"]?.GetValue<string>() ?? "?") + " · " + (ev["tool"]?.GetValue<string>() ?? "?"));
    }

    private void FillAdeNodes(NFStudio.CoreClient.CoreResponse response)
    {
        _adeNodes.Clear();
        AdeGraphList.Items.Clear();
        _adeGraphDigest = response.Result?["graph"]?["digest"]?.GetValue<string>();
        if (response.Result?["graph"]?["nodes"] is not JsonArray nodes) return;
        foreach (var node in nodes.OfType<JsonObject>())
        {
            var id = node["id"]?.GetValue<string>() ?? "";
            var type = node["type"]?.GetValue<string>() ?? "?";
            var label = node["label"]?.GetValue<string>() ?? "";
            var @ref = node["ref"]?.GetValue<string>() ?? "";
            var digest = node["digest"]?.GetValue<string>() ?? "";
            if (id.Length == 0) continue;
            _adeNodes.Add(new AdeNode(id, type, label, @ref, digest));
            AdeGraphList.Items.Add(type + " · " + label);
        }
        var firstBlock = _adeNodes.FindIndex(n => n.Type == "block");
        if (firstBlock >= 0) AdeGraphList.SelectedIndex = firstBlock;
    }

    private async void OnAttachArtifact(object sender, RoutedEventArgs e)
    {
        var picker = new Windows.Storage.Pickers.FileOpenPicker();
        foreach (var ext in new[] { ".txt", ".md", ".json", ".csv", ".yaml", ".yml", ".py", ".js", ".ts", ".cs", ".rs", ".html" })
            picker.FileTypeFilter.Add(ext);
        if (App.MainWindow is not null)
            WinRT.Interop.InitializeWithWindow.Initialize(picker, WinRT.Interop.WindowNative.GetWindowHandle(App.MainWindow));
        var file = await picker.PickSingleFileAsync();
        if (file is null) return;
        var dir = Path.Combine(HomePaths.DataHome(), "artifacts");
        Directory.CreateDirectory(dir);
        var target = Path.Combine(dir, Path.GetFileName(file.Path));
        File.Copy(file.Path, target, overwrite: true);
        var extArtifact = Path.GetExtension(target).ToLowerInvariant();
        var type = extArtifact is ".py" or ".js" or ".ts" or ".cs" or ".rs" ? "code"
            : extArtifact is ".csv" or ".json" ? "dataset" : "artifact";
        var digest = Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(target))).ToLowerInvariant();
        var id = "file-" + digest[..12];
        _artifacts.RemoveAll(a => a["id"]?.GetValue<string>() == id);
        _artifacts.Add(new JsonObject
        {
            ["id"] = id, ["type"] = type, ["label"] = Path.GetFileName(target),
            ["digest"] = digest, ["ref"] = target
        });
        RefreshFormalModule();
        AdeStatus.Text = "已挂 " + type + " artifact：" + target;
    }

    private void OnCcosTask(object sender, RoutedEventArgs e)
    {
        if (!AppServices.Ensure()) { AgentStatus.Text = AppServices.Error ?? "core 未加载"; return; }
        var doc = SelectedDocId;
        if (doc is null) { AgentStatus.Text = "先选择文档"; return; }
        var outDir = Path.Combine(HomePaths.DataHome(), "ccos", DateTime.Now.ToString("yyyyMMdd-HHmmss"));
        Directory.CreateDirectory(outDir);
        var block = SelectedBlockId;
        var response = AppServices.IadeWorkspace!.CreateCcosTask(doc, outDir, block is null ? null : new[] { block });
        AgentStatus.Text = response.Ok
            ? "CCOS 任务：" + (response.Result?["path"]?.GetValue<string>() ?? outDir)
            : "CCOS 派单失败：" + response.Error?.Code + " " + response.Error?.Message;
    }

    private async void OnCcosImport(object sender, RoutedEventArgs e)
    {
        var picker = new Windows.Storage.Pickers.FileOpenPicker();
        picker.FileTypeFilter.Add(".json");
        if (App.MainWindow is not null)
            WinRT.Interop.InitializeWithWindow.Initialize(picker, WinRT.Interop.WindowNative.GetWindowHandle(App.MainWindow));
        var file = await picker.PickSingleFileAsync();
        if (file is null) return;
        var response = AppServices.IadeWorkspace!.ImportCcosResult(file.Path);
        AgentStatus.Text = response.Ok
            ? "CCOS 结果已导入：" + (response.Result?["imported"]?.GetValue<int>() ?? 0) + " 条"
            : "CCOS 导入失败：" + response.Error?.Code + " " + response.Error?.Message;
        if (response.Ok) OnDocSelected(this, null!);
    }

    private void OnAdeNodeSelected(object sender, SelectionChangedEventArgs e)
    {
        if (AdeGraphList.SelectedIndex < 0 || AdeGraphList.SelectedIndex >= _adeNodes.Count) return;
        var node = _adeNodes[AdeGraphList.SelectedIndex];
        AdeStatus.Text = node.Type + " · " + node.Ref + " · " + node.Digest[..Math.Min(12, node.Digest.Length)];
        if (node.Type is "artifact" or "code" or "dataset" or "table")
        {
            try
            {
                var path = Path.GetFullPath(node.Ref);
                var root = Path.GetFullPath(HomePaths.DataHome());
                if (path.StartsWith(root, StringComparison.OrdinalIgnoreCase) && File.Exists(path))
                {
                    BlockText.Text = File.ReadAllText(path);
                    BlockMetaText.Text = node.Type + ": " + path;
                    SetCodeMode(node.Type == "code" || node.Ref.EndsWith(".json", StringComparison.OrdinalIgnoreCase) || node.Ref.EndsWith(".py", StringComparison.OrdinalIgnoreCase) || node.Ref.EndsWith(".cs", StringComparison.OrdinalIgnoreCase), node.Ref);
                    AdeStatus.Text += " · 已载入编辑器";
                }
            }
            catch (Exception ex)
            {
                AdeStatus.Text += " · 载入失败：" + ex.Message;
            }
        }
        else
        {
            SetCodeMode(false, "");
        }
    }

    private void SetCodeMode(bool on, string path)
    {
        _codeMode = on;
        CodeLineScroll.Visibility = on ? Visibility.Visible : Visibility.Collapsed;
        FormatCodeButton.Visibility = on ? Visibility.Visible : Visibility.Collapsed;
        CheckCodeButton.Visibility = on ? Visibility.Visible : Visibility.Collapsed;
        CodeLanguageText.Visibility = on ? Visibility.Visible : Visibility.Collapsed;
        BlockText.FontFamily = new Microsoft.UI.Xaml.Media.FontFamily(on ? "Cascadia Mono, Consolas" : "Segoe UI");
        BlockText.FontSize = on ? 13 : 16;
        if (on)
        {
            _syncingCode = true;
            CodeRich.Document.SetText(Microsoft.UI.Text.TextSetOptions.None, BlockText.Text);
            _syncingCode = false;
            CodeRich.Visibility = Visibility.Visible;
            BlockText.Visibility = Visibility.Collapsed;
            DispatcherQueue.TryEnqueue(HookCodeScroll);
        }
        else
        {
            if (CodeRich.Visibility == Visibility.Visible)
            {
                CodeRich.Document.GetText(Microsoft.UI.Text.TextGetOptions.None, out var text);
                BlockText.Text = text.TrimEnd((char)13);
            }
            CodeRich.Visibility = Visibility.Collapsed;
            BlockText.Visibility = Visibility.Visible;
        }
        if (on)
        {
            var ext = Path.GetExtension(path).ToLowerInvariant();
            CodeLanguageText.Text = ext switch { ".json" => "JSON", ".py" => "Python", ".cs" => "C#", ".kt" => "Kotlin", ".rs" => "Rust", ".md" => "Markdown", _ => "text" };
        }
        UpdateLineNumbers();
        ApplyCodeHighlight();
        UpdateCodePreview();
    }

    private Microsoft.UI.Xaml.Controls.ScrollViewer? _codeScroll;

    private void HookCodeScroll()
    {
        if (_codeScroll is not null) return;
        _codeScroll = FindDescendant<Microsoft.UI.Xaml.Controls.ScrollViewer>(CodeRich);
        if (_codeScroll is not null)
            _codeScroll.ViewChanged += (_, _) => CodeLineScroll.ChangeView(null, _codeScroll.VerticalOffset, null, true);
    }

    private static T? FindDescendant<T>(Microsoft.UI.Xaml.DependencyObject root) where T : Microsoft.UI.Xaml.DependencyObject
    {
        var count = Microsoft.UI.Xaml.Media.VisualTreeHelper.GetChildrenCount(root);
        for (var i = 0; i < count; i++)
        {
            var child = Microsoft.UI.Xaml.Media.VisualTreeHelper.GetChild(root, i);
            if (child is T hit) return hit;
            var nested = FindDescendant<T>(child);
            if (nested is not null) return nested;
        }
        return null;
    }

    private void OnCodeRichChanged(object sender, RoutedEventArgs e)
    {
        if (_syncingCode || !_codeMode) return;
        CodeRich.Document.GetText(Microsoft.UI.Text.TextGetOptions.None, out var text);
        _syncingCode = true;
        BlockText.Text = text.TrimEnd((char)13);
        _syncingCode = false;
        UpdateLineNumbers();
        ApplyCodeHighlight();
    }

    private void ApplyCodeHighlight()
    {
        if (!_codeMode || CodeRich.Visibility != Visibility.Visible) return;
        CodeRich.Document.GetText(Microsoft.UI.Text.TextGetOptions.None, out var text);
        text = text.TrimEnd((char)13);
        var baseColor = CodeRich.Foreground is Microsoft.UI.Xaml.Media.SolidColorBrush sb ? sb.Color : Windows.UI.Color.FromArgb(255, 220, 220, 220);
        CodeRich.Document.GetRange(0, text.Length).CharacterFormat.ForegroundColor = baseColor;
        var keyword = new HashSet<string>(StringComparer.Ordinal) { "true", "false", "null", "if", "else", "for", "while", "return", "func", "def", "class", "import", "from", "const", "let", "var", "new", "public", "private", "static", "async", "await", "try", "catch", "throw", "in", "of", "and", "or", "not" };
        var i = 0;
        while (i < text.Length)
        {
            var c = text[i];
            if (c == '"' || c == (char)39)
            {
                var j = i + 1;
                while (j < text.Length && text[j] != c) { if (text[j] == (char)92) j++; j++; }
                if (j < text.Length) j++;
                ColorRange(i, j - i, "#CE9178");
                i = j;
            }
            else if (c == '/' && i + 1 < text.Length && text[i + 1] == '/')
            {
                var j = text.IndexOf((char)10, i);
                if (j < 0) j = text.Length;
                ColorRange(i, j - i, "#6A9955");
                i = j;
            }
            else if (c == '#')
            {
                var j = text.IndexOf((char)10, i);
                if (j < 0) j = text.Length;
                ColorRange(i, j - i, "#6A9955");
                i = j;
            }
            else if (char.IsDigit(c))
            {
                var j = i;
                while (j < text.Length && (char.IsDigit(text[j]) || text[j] == '.')) j++;
                ColorRange(i, j - i, "#B5CEA8");
                i = j;
            }
            else if (char.IsLetter(c) || c == '_')
            {
                var j = i;
                while (j < text.Length && (char.IsLetterOrDigit(text[j]) || text[j] == '_')) j++;
                if (keyword.Contains(text[i..j])) ColorRange(i, j - i, "#569CD6");
                i = j;
            }
            else i++;
        }
    }

    private void ColorRange(int start, int length, string hex)
    {
        if (length <= 0) return;
        var color = Windows.UI.Color.FromArgb(255, Convert.ToByte(hex[1..3], 16), Convert.ToByte(hex[3..5], 16), Convert.ToByte(hex[5..7], 16));
        CodeRich.Document.GetRange(start, start + length).CharacterFormat.ForegroundColor = color;
    }

    private void OnBlockTextChanged(object sender, TextChangedEventArgs e) { UpdateLineNumbers(); UpdateCodePreview(); }

    private void UpdateLineNumbers()
    {
        if (!_codeMode) return;
        var lines = Math.Max(1, BlockText.Text.Count(c => c == (char)10) + 1);
        var sb = new System.Text.StringBuilder();
        for (var i = 1; i <= lines; i++) sb.AppendLine(i.ToString());
        CodeLineNumbers.Text = sb.ToString();
    }

    private void UpdateCodePreview()
    {
        if (!_codeMode || CodePreview is null) return;
        CodePreview.Blocks.Clear();
        var paragraph = new Microsoft.UI.Xaml.Documents.Paragraph();
        var text = BlockText.Text;
        var keyword = new HashSet<string>(StringComparer.Ordinal) { "true", "false", "null", "if", "else", "for", "while", "return", "func", "def", "class", "import", "from", "const", "let", "var", "new", "public", "private", "static", "async", "await", "try", "catch", "throw", "in", "of", "and", "or", "not" };
        var i = 0;
        while (i < text.Length)
        {
            var c = text[i];
            if (c == '"' || c == (char)39)
            {
                var j = i + 1;
                while (j < text.Length && text[j] != c) { if (text[j] == (char)92) j++; j++; }
                if (j < text.Length) j++;
                AddRun(paragraph, text[i..Math.Min(j, text.Length)], "#CE9178");
                i = j;
            }
            else if (c == '/' && i + 1 < text.Length && text[i + 1] == '/')
            {
                var j = text.IndexOf((char)10, i);
                if (j < 0) j = text.Length;
                AddRun(paragraph, text[i..j], "#6A9955");
                i = j;
            }
            else if (c == '#')
            {
                var j = text.IndexOf((char)10, i);
                if (j < 0) j = text.Length;
                AddRun(paragraph, text[i..j], "#6A9955");
                i = j;
            }
            else if (char.IsDigit(c))
            {
                var j = i;
                while (j < text.Length && (char.IsDigit(text[j]) || text[j] == '.')) j++;
                AddRun(paragraph, text[i..j], "#B5CEA8");
                i = j;
            }
            else if (char.IsLetter(c) || c == '_')
            {
                var j = i;
                while (j < text.Length && (char.IsLetterOrDigit(text[j]) || text[j] == '_')) j++;
                var word = text[i..j];
                AddRun(paragraph, word, keyword.Contains(word) ? "#569CD6" : null);
                i = j;
            }
            else
            {
                AddRun(paragraph, c.ToString(), null);
                i++;
            }
        }
        CodePreview.Blocks.Add(paragraph);
    }

    private static void AddRun(Microsoft.UI.Xaml.Documents.Paragraph paragraph, string text, string? color)
    {
        var run = new Microsoft.UI.Xaml.Documents.Run { Text = text };
        if (color is not null) run.Foreground = new Microsoft.UI.Xaml.Media.SolidColorBrush(Windows.UI.Color.FromArgb(255, Convert.ToByte(color[1..3], 16), Convert.ToByte(color[3..5], 16), Convert.ToByte(color[5..7], 16)));
        paragraph.Inlines.Add(run);
    }

    private void OnCheckCode(object sender, RoutedEventArgs e)
    {
        if (!_codeMode) return;
        var lang = CodeLanguageText.Text;
        var check = NFStudio.App.Core.WorkbenchCodeOps.Check(lang, BlockText.Text);
        SetStatus("代码检查：" + check.Message);
    }

    private void OnFormatCode(object sender, RoutedEventArgs e)
    {
        if (!_codeMode) return;
        try
        {
            if (CodeRich.Visibility == Visibility.Visible)
            {
                CodeRich.Document.GetText(Microsoft.UI.Text.TextGetOptions.None, out var richText);
                BlockText.Text = richText.TrimEnd((char)13);
            }
            var parsed = JsonNode.Parse(BlockText.Text);
            if (parsed is not null)
            {
                BlockText.Text = parsed.ToJsonString(new System.Text.Json.JsonSerializerOptions { WriteIndented = true });
                SetStatus("代码已格式化（JSON）");
            }
        }
        catch (Exception ex)
        {
            SetStatus("格式化失败：" + ex.Message);
        }
    }

    private static string SaveAdeTrace(string kind, string id, JsonObject payload)
    {
        var dir = Path.Combine(HomePaths.DataHome(), "ade", kind);
        Directory.CreateDirectory(dir);
        var path = Path.Combine(dir, id + ".json");
        File.WriteAllText(path, payload.ToJsonString(new System.Text.Json.JsonSerializerOptions { WriteIndented = true }));
        return path;
    }

    private void OnAdeTask(object sender, RoutedEventArgs e)
    {
        if (AdeGraphList.SelectedIndex < 0 && _adeNodes.Count > 0) AdeGraphList.SelectedIndex = 0;
        if (AdeGraphList.SelectedIndex < 0 || AdeGraphList.SelectedIndex >= _adeNodes.Count) { AdeStatus.Text = "先选 ADE 节点"; return; }
        var node = _adeNodes[AdeGraphList.SelectedIndex];
        var taskId = "at_" + DateTime.UtcNow.Ticks.ToString("x")[..16];
        var task = new JsonObject
        {
            ["schema"] = "nf-artifact-task/1",
            ["id"] = taskId,
            ["graph_id"] = "ag_workbench",
            ["revision"] = 0,
            ["goal"] = "编辑所选对象",
            ["mode"] = "co_pilot",
            ["granularity"] = "block",
            ["selection"] = new JsonArray { new JsonObject { ["node_id"] = node.NodeId, ["type"] = node.Type } },
            ["annotations"] = new JsonArray(),
            ["constraints"] = new JsonArray(),
            ["plan"] = new JsonArray
            {
                new JsonObject
                {
                    ["id"] = "s01", ["op"] = "patch", ["node_ids"] = new JsonArray { node.NodeId },
                    ["effect"] = "write", ["risk"] = "R1", ["reversible"] = true, ["expected"] = "块正文被替换"
                }
            },
            ["expected"] = "块正文被替换",
            ["status"] = "planned"
        };
        _adeTask = task;
        _adeTaskSteps.Clear();
        AdeTaskList.Items.Clear();
        _adeTaskGraphDigest = _adeGraphDigest;
        var taskPath = SaveAdeTrace("tasks", taskId, task);
        AdeStatus.Text = "ADE 任务 " + taskId + " · " + node.Type + " · 待应用 · " + taskPath;
    }

    private void OnAdeAddTaskStep(object sender, RoutedEventArgs e)
    {
        if (_adeTask is null) { AdeStatus.Text = "先生成 ADE 任务"; return; }
        if (AdeGraphList.SelectedIndex < 0 || AdeGraphList.SelectedIndex >= _adeNodes.Count) { AdeStatus.Text = "先选 ADE 节点"; return; }
        var node = _adeNodes[AdeGraphList.SelectedIndex];
        var step = new AdeTaskStep(node.NodeId, node.Type, node.Ref, BlockText.Text, SelectedDocId);
        _adeTaskSteps.Add(step);
        AdeTaskList.Items.Add($"{_adeTaskSteps.Count}. {node.Type} · {node.Ref}");
        if (_adeTask["plan"] is JsonArray plan)
        {
            plan.Add(new JsonObject
            {
                ["id"] = "s" + (_adeTaskSteps.Count + 1).ToString("00"),
                ["op"] = "patch", ["node_ids"] = new JsonArray { node.NodeId },
                ["effect"] = "write", ["risk"] = "R1", ["reversible"] = true
            });
        }
        AdeStatus.Text = $"已加入任务步骤 {_adeTaskSteps.Count}；应用任务将按顺序执行";
    }

    private void OnAdeApply(object sender, RoutedEventArgs e)
    {
        if (_adeTask is null) { AdeStatus.Text = "先生成 ADE 任务"; return; }
        if (_adeTaskGraphDigest is not null && _adeTaskGraphDigest != _adeGraphDigest)
        {
            AdeStatus.Text = "ADE 任务已 stale（图 revision 变化）；请重新生成任务";
            _adeTask = null;
            _adeTaskGraphDigest = null;
            return;
        }
        if (_adeTaskSteps.Count > 0)
        {
            var diffs = new System.Text.StringBuilder();
            var applied = 0;
            foreach (var step in _adeTaskSteps)
            {
                if (step.Type == "artifact")
                {
                    var path = Path.GetFullPath(step.Ref);
                    var root = Path.GetFullPath(HomePaths.DataHome());
                    if (!path.StartsWith(root, StringComparison.OrdinalIgnoreCase) || !File.Exists(path)) continue;
                    var before = File.ReadAllText(path);
                    File.WriteAllText(path, step.Text);
                    var diff = NFStudio.App.Core.WorkbenchCodeOps.DiffLines(before, step.Text);
                    _adeHistory.Push(new AdeRollback("artifact", before, null, null, path, diff));
                    diffs.AppendLine(diff);
                    applied++;
                }
                else if (step.Type == "claim")
                {
                    var claims = AppServices.IadeWorkspace!.ClaimList().Result?["claims"] as JsonArray;
                    var target = claims?.OfType<JsonObject>().FirstOrDefault(c => c["id"]?.GetValue<string>() == step.Ref);
                    var old = target?["text"]?.GetValue<string>();
                    if (old is null) continue;
                    if (!AppServices.IadeWorkspace!.ClaimUpdate(step.Ref, text: step.Text).Ok) continue;
                    var diff = NFStudio.App.Core.WorkbenchCodeOps.DiffLines(old, step.Text);
                    _adeHistory.Push(new AdeRollback("claim", old, null, step.Ref, null, diff));
                    diffs.AppendLine(diff);
                    applied++;
                }
                else if (step.Type == "block" && step.DocId is not null)
                {
                    var current = _blocks.FirstOrDefault(b => b["id"]?.GetValue<string>() == step.Ref)?["text"]?.GetValue<string>();
                    if (current is null) continue;
                    if (!AppServices.IadeWorkspace!.UpdateBlock(step.DocId, step.Ref, step.Text).Ok) continue;
                    var diff = NFStudio.App.Core.WorkbenchCodeOps.DiffLines(current, step.Text);
                    _adeHistory.Push(new AdeRollback("block", current, step.Ref, null, null, diff));
                    diffs.AppendLine(diff);
                    applied++;
                }
            }
            AdeDiffText.Text = diffs.ToString();
            AdeStatus.Text = $"多步任务已应用 {applied}/{_adeTaskSteps.Count} · 回滚栈 {_adeHistory.Count}";
            _adeTaskSteps.Clear();
            AdeTaskList.Items.Clear();
            OnDocSelected(this, null!);
            return;
        }
        if (AdeGraphList.SelectedIndex < 0 && _adeNodes.Count > 0) AdeGraphList.SelectedIndex = 0;
        if (AdeGraphList.SelectedIndex < 0 || AdeGraphList.SelectedIndex >= _adeNodes.Count) { AdeStatus.Text = "先选 ADE 节点"; return; }
        var node = _adeNodes[AdeGraphList.SelectedIndex];
        if (node.Type == "artifact")
        {
            var path = Path.GetFullPath(node.Ref);
            var root = Path.GetFullPath(HomePaths.DataHome());
            if (!path.StartsWith(root, StringComparison.OrdinalIgnoreCase) || !File.Exists(path))
            {
                AdeStatus.Text = "artifact 路径不在 NFStudio 数据目录或文件不存在";
                return;
            }
            var beforeArtifact = File.ReadAllText(path);
            File.WriteAllText(path, BlockText.Text);
            var artifactDiff = NFStudio.App.Core.WorkbenchCodeOps.DiffLines(beforeArtifact, BlockText.Text);
            _adeHistory.Push(new AdeRollback("artifact", beforeArtifact, null, null, path, artifactDiff));
            AdeDiffText.Text = artifactDiff;
            AdeStatus.Text = $"artifact patch 已应用：{path} · 可回滚（{_adeHistory.Count}）";
            return;
        }
        if (node.Type == "claim")
        {
            var claim = AppServices.IadeWorkspace!.ClaimList().Result?["claims"] as JsonArray;
            var target = claim?.OfType<JsonObject>().FirstOrDefault(c => c["id"]?.GetValue<string>() == node.Ref);
            var oldText = target?["text"]?.GetValue<string>();
            if (oldText is null) { AdeStatus.Text = "找不到 claim"; return; }
            var claimResponse = AppServices.IadeWorkspace!.ClaimUpdate(node.Ref, text: BlockText.Text);
            if (!claimResponse.Ok) { AdeStatus.Text = "claim apply 失败：" + claimResponse.Error?.Code + " " + claimResponse.Error?.Message; return; }
            var claimDiff = NFStudio.App.Core.WorkbenchCodeOps.DiffLines(oldText, BlockText.Text);
            _adeHistory.Push(new AdeRollback("claim", oldText, null, node.Ref, null, claimDiff));
            AdeDiffText.Text = claimDiff;
            AdeStatus.Text = $"claim patch 已应用：{node.Ref} · 可回滚（{_adeHistory.Count}）";
            OnDocSelected(this, null!);
            return;
        }
        if (node.Type != "block") { AdeStatus.Text = "当前 W6 只对 block/claim 应用 patch"; return; }
        var doc = SelectedDocId;
        if (doc is null) { AdeStatus.Text = "先选文档"; return; }
        var beforeText = _blocks.FirstOrDefault(b => b["id"]?.GetValue<string>() == node.Ref)?["text"]?.GetValue<string>();
        if (beforeText is null) { AdeStatus.Text = "找不到块正文"; return; }
        var afterText = BlockText.Text;
        var patch = new JsonObject
        {
            ["schema"] = "nf-artifact-patch/1",
            ["id"] = "pt_" + DateTime.UtcNow.Ticks.ToString("x")[..16],
            ["task_id"] = _adeTask["id"]!.GetValue<string>(),
            ["base_revision"] = 0,
            ["base_graph_digest"] = _adeGraphDigest ?? new string('0', 64),
            ["ops"] = new JsonArray
            {
                new JsonObject
                {
                    ["op"] = "replace-block", ["node_id"] = node.NodeId, ["text"] = afterText,
                    ["before_digest"] = node.Digest
                }
            }
        };
        var digest = Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(patch.ToJsonString()))).ToLowerInvariant();
        patch["digest"] = digest;
        var patchPath = SaveAdeTrace("patches", patch["id"]!.GetValue<string>(), patch);
        var response = AppServices.IadeWorkspace!.UpdateBlock(doc, node.Ref, afterText);
        if (!response.Ok) { AdeStatus.Text = "apply 失败：" + response.Error?.Code + " " + response.Error?.Message; return; }
        var blockDiff = NFStudio.App.Core.WorkbenchCodeOps.DiffLines(beforeText, afterText);
        _adeHistory.Push(new AdeRollback("block", beforeText, node.Ref, null, null, blockDiff));
        AdeDiffText.Text = blockDiff;
        AdeStatus.Text = $"patch 已应用：{node.Ref} · 可回滚（{_adeHistory.Count}） · {patchPath}";
        OnDocSelected(this, null!);
    }

    private void OnAdeRollback(object sender, RoutedEventArgs e)
    {
        if (_adeHistory.Count == 0) { AdeStatus.Text = "没有可回滚的 patch"; return; }
        var item = _adeHistory.Pop();
        if (item.Kind == "artifact" && item.ArtifactPath is not null)
        {
            File.WriteAllText(item.ArtifactPath, item.Before);
            AdeStatus.Text = $"已回滚 artifact：{item.ArtifactPath} · 剩余 {_adeHistory.Count}";
            AdeDiffText.Text = item.Diff;
            return;
        }
        if (item.Kind == "claim" && item.ClaimId is not null)
        {
            var claimResponse = AppServices.IadeWorkspace!.ClaimUpdate(item.ClaimId, text: item.Before);
            AdeStatus.Text = claimResponse.Ok
                ? $"已回滚 {item.ClaimId} · 剩余 {_adeHistory.Count}"
                : "回滚失败：" + claimResponse.Error?.Code;
            if (claimResponse.Ok) { AdeDiffText.Text = item.Diff; OnDocSelected(this, null!); }
            return;
        }
        var doc = SelectedDocId;
        if (doc is null || item.BlockId is null) { AdeStatus.Text = "没有可回滚的 patch"; return; }
        var response = AppServices.IadeWorkspace!.UpdateBlock(doc, item.BlockId, item.Before);
        AdeStatus.Text = response.Ok
            ? $"已回滚 {item.BlockId} · 剩余 {_adeHistory.Count}"
            : "回滚失败：" + response.Error?.Code;
        if (response.Ok) { AdeDiffText.Text = item.Diff; OnDocSelected(this, null!); }
    }

    private void OnAssemble(object sender, RoutedEventArgs e) => RunAssemble(false);
    private void OnAssembleAll(object sender, RoutedEventArgs e) => RunAssemble(true);

    private void RunAssemble(bool allSources)
    {
        if (!AppServices.Ensure()) { SetStatus(AppServices.Error ?? "core 未加载"); return; }
        var citationMap = new Dictionary<string, string>();
        var sourceTexts = new List<string>();
        var claims = new List<JsonObject>();
        if (EvidenceToggle.IsOn)
        {
            var claimResponse = AppServices.IadeWorkspace!.ClaimList();
            if (claimResponse.Ok && claimResponse.Result?["claims"] is JsonArray rows)
                claims.AddRange(rows.OfType<JsonObject>());
        }
        void AddBlock(JsonObject block)
        {
            var text = block["text"]?.GetValue<string>() ?? "";
            var blockId = block["id"]?.GetValue<string>() ?? "";
            if (string.IsNullOrWhiteSpace(text)) return;
            foreach (var claim in claims.Where(c => c["block_id"]?.GetValue<string>() == blockId))
            {
                var cid = claim["id"]?.GetValue<string>() ?? "";
                var ctext = claim["text"]?.GetValue<string>() ?? "";
                if (cid.Length == 0 || ctext.Length == 0) continue;
                citationMap[cid] = ctext;
                var inserted = false;
                var anchor = claim["span"] as JsonArray ?? claim["sentence_span"] as JsonArray;
                if (anchor is not null && anchor.Count == 2)
                {
                    var start = anchor[0]?.GetValue<int>() ?? -1;
                    var end = anchor[1]?.GetValue<int>() ?? -1;
                    if (start >= 0 && end >= start && end <= text.Length)
                    {
                        text = text[..end] + " [^" + cid + "]" + text[end..];
                        inserted = true;
                    }
                }
                if (!inserted && text.Contains(ctext, StringComparison.Ordinal))
                {
                    var at = text.IndexOf(ctext, StringComparison.Ordinal);
                    text = text[..(at + ctext.Length)] + " [^" + cid + "]" + text[(at + ctext.Length)..];
                }
                else if (!inserted)
                {
                    text += " [^" + cid + "]";
                }
            }
            sourceTexts.Add(text);
        }
        if (allSources)
        {
            foreach (var doc in _documents)
            {
                var id = doc["id"]?.GetValue<string>();
                if (string.IsNullOrWhiteSpace(id)) continue;
                var opened = AppServices.IadeWorkspace!.Open(id);
                if (opened.Result?["blocks"] is JsonArray blocks)
                    foreach (var block in blocks.OfType<JsonObject>()) AddBlock(block);
            }
        }
        else
        {
            foreach (var block in _blocks) AddBlock(block);
        }
        var text = string.Join(Environment.NewLine + Environment.NewLine, sourceTexts);
        if (string.IsNullOrWhiteSpace(text)) text = BlockText.Text;
        if (citationMap.Count > 0)
        {
            var lines = new List<string> { "# 证据引用" };
            foreach (var pair in citationMap)
                lines.Add("[^" + pair.Key + "]: " + pair.Value);
            text += Environment.NewLine + Environment.NewLine + string.Join(Environment.NewLine, lines);
        }
        if (string.IsNullOrWhiteSpace(text)) { AssembleStatus.Text = "没有可装配正文"; return; }
        var title = allSources ? "三源合并报告"
            : (string.IsNullOrWhiteSpace(DocTitleText.Text) || DocTitleText.Text == "未选择文档" ? "Workbench 报告" : DocTitleText.Text);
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
                var moduleCount = workbench.LastPlan?["modules"]?.AsArray().Count ?? 0;
                var slotCount = workbench.LastPlan?["slots"]?.AsArray().Count ?? 0;
                PlanStatus.Text = $"plan {planSchema} · {PlanList.Items.Count} 步 · {moduleCount} 模块 · {slotCount} 槽位 · L0 通过 · md {metaDigest[..Math.Min(12, metaDigest.Length)]}";
            }
            else
                PlanStatus.Text = $"plan {planSchema} · L0 失败：{validation.Error?.Code} {validation.Error?.Message}";
        }
        else
        {
            PlanStatus.Text = $"plan {planSchema} · 未返回 spec/plan";
        }
        AssembleStatus.Text = $"装配 {workbench.Markdown.Length} 字符；未导出";
    }

    private void OnRunCheckpoint(object sender, RoutedEventArgs e)
    {
        if (!AppServices.Ensure()) { AssembleStatus.Text = AppServices.Error ?? "core 未加载"; return; }
        var plan = AppServices.Workbench?.LastPlan;
        if (plan is null) { AssembleStatus.Text = "先装配生成 plan/2"; return; }
        if (plan["schema"]?.GetValue<string>() != "nf-assembly-plan/2") { AssembleStatus.Text = "当前不是 plan/2"; return; }
        var runDir = Path.Combine(HomePaths.DataHome(), "runs", DateTime.Now.ToString("yyyyMMdd-HHmmss"));
        var response = AppServices.Production!.RunAssemble(plan, runDir);
        if (!response.Ok) { AssembleStatus.Text = "检查点失败：" + response.Error?.Code + " " + response.Error?.Message; return; }
        _lastRunDir = runDir;
        var status = response.Result?["status"]?.GetValue<string>() ?? "?";
        var next = response.Result?["next"]?.GetValue<string>() ?? "";
        AssembleStatus.Text = $"检查点 {status} · {runDir}" + (string.IsNullOrEmpty(next) ? "" : " · next " + next);
    }

    private void OnResumeCheckpoint(object sender, RoutedEventArgs e)
    {
        if (_lastRunDir is null) { AssembleStatus.Text = "先运行检查点"; return; }
        var response = AppServices.Production!.ResumeAssemble(_lastRunDir);
        AssembleStatus.Text = response.Ok
            ? "检查点恢复：" + (response.Result?["status"]?.GetValue<string>() ?? "?") + " · " + _lastRunDir
            : "恢复失败：" + response.Error?.Code + " " + response.Error?.Message;
    }

    private void OnRollbackCheckpoint(object sender, RoutedEventArgs e)
    {
        if (_lastRunDir is null) { AssembleStatus.Text = "先运行检查点"; return; }
        var response = AppServices.Production!.RollbackAssemble(_lastRunDir);
        AssembleStatus.Text = response.Ok
            ? "检查点回滚：" + (response.Result?["status"]?.GetValue<string>() ?? "?") + " · " + _lastRunDir
            : "回滚失败：" + response.Error?.Code + " " + response.Error?.Message;
    }

    private void OnExportResult(object sender, RoutedEventArgs e)
    {
        if (!AppServices.Ensure()) { SetStatus(AppServices.Error ?? "core 未加载"); return; }
        var workbench = AppServices.Workbench!;
        if (string.IsNullOrWhiteSpace(workbench.Markdown)) { AssembleStatus.Text = "先装配"; return; }
        var format = (ExportFormatBox.SelectedItem as ComboBoxItem)?.Content?.ToString() ?? "md";
        var stamp = DateTime.Now.ToString("yyyyMMdd-HHmmss");
        var outDir = Path.Combine(HomePaths.DataHome(), "exports", stamp);
        Directory.CreateDirectory(outDir);
        if (!workbench.Export(outDir, format))
        {
            AssembleStatus.Text = workbench.Error ?? "导出失败";
            return;
        }
        AssembleStatus.Text = $"已导出 {format}：" + outDir;
        _artifacts.RemoveAll(a => a["id"]?.GetValue<string>() == "result-export");
        var resultPath = Directory.EnumerateFiles(outDir, "*", SearchOption.TopDirectoryOnly).FirstOrDefault();
        if (resultPath is not null)
        {
            var digest = Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(resultPath))).ToLowerInvariant();
            _artifacts.Add(new JsonObject
            {
                ["id"] = "result-export", ["type"] = "artifact", ["label"] = Path.GetFileName(resultPath),
                ["digest"] = digest, ["ref"] = resultPath
            });
            RefreshFormalModule();
        }
    }

    private void OnFocusSearchAccel(KeyboardAccelerator sender, KeyboardAcceleratorInvokedEventArgs args)
    {
        args.Handled = true;
        SearchBox.Focus(FocusState.Programmatic);
    }

    private void OnNextHitAccel(KeyboardAccelerator sender, KeyboardAcceleratorInvokedEventArgs args)
    {
        args.Handled = true;
        OnNextHit(this, new RoutedEventArgs());
    }

    private void OnPrevHitAccel(KeyboardAccelerator sender, KeyboardAcceleratorInvokedEventArgs args)
    {
        args.Handled = true;
        OnPrevHit(this, new RoutedEventArgs());
    }

    private void OnAdeTaskAccel(KeyboardAccelerator sender, KeyboardAcceleratorInvokedEventArgs args)
    {
        args.Handled = true;
        OnAdeTask(this, new RoutedEventArgs());
    }

    private void OnAdeApplyAccel(KeyboardAccelerator sender, KeyboardAcceleratorInvokedEventArgs args)
    {
        args.Handled = true;
        OnAdeApply(this, new RoutedEventArgs());
    }

    private void OnAdeRollbackAccel(KeyboardAccelerator sender, KeyboardAcceleratorInvokedEventArgs args)
    {
        args.Handled = true;
        OnAdeRollback(this, new RoutedEventArgs());
    }

    private void OnEscapeAccel(KeyboardAccelerator sender, KeyboardAcceleratorInvokedEventArgs args)
    {
        args.Handled = true;
        _floatWindow?.Close();
        _floatLeftWindow?.Close();
        _floatCenterWindow?.Close();
        SetStatus("已关闭浮出面板");
    }

    private void OnSaveAccel(KeyboardAccelerator sender, KeyboardAcceleratorInvokedEventArgs args)
    {
        args.Handled = true;
        OnSaveBlock(this, new RoutedEventArgs());
    }

    private void OnAssembleAccel(KeyboardAccelerator sender, KeyboardAcceleratorInvokedEventArgs args)
    {
        args.Handled = true;
        OnAssemble(this, new RoutedEventArgs());
    }

    private void OnExportAccel(KeyboardAccelerator sender, KeyboardAcceleratorInvokedEventArgs args)
    {
        args.Handled = true;
        OnExportResult(this, new RoutedEventArgs());
    }

    private void OnRefreshAccel(KeyboardAccelerator sender, KeyboardAcceleratorInvokedEventArgs args)
    {
        args.Handled = true;
        LoadSearchHistory();
        try { if (File.Exists(LastAssetPath)) _lastAssetManifest = File.ReadAllText(LastAssetPath).Trim(); } catch { }
        Refresh();
        if (File.Exists(AgentRunPath)) OnAgentLoadRun(this, new RoutedEventArgs());
        if (Environment.GetEnvironmentVariable("NF_WORKBENCH_CODE_SMOKE") == "1")
        {
            BlockText.Text = "{\"a\": 1, \"b\": [true, null, 3.5], \"s\": \"hi\"}";
            SetCodeMode(true, "smoke.json");
        }
    }

    private async void OnShortcuts(object sender, RoutedEventArgs e)
    {
        var dialog = new ContentDialog
        {
            Title = "工作台快捷键",
            Content = string.Join(Environment.NewLine, new[]
            {
                "Ctrl+S 保存块", "Ctrl+Enter 装配", "Ctrl+E 导出", "Ctrl+F 搜索",
                "F3 下一个命中 / Shift+F3 上一个", "F5 刷新", "Esc 关闭浮出面板",
                "Ctrl+Shift+T ADE 任务", "Ctrl+Shift+A ADE 应用", "Ctrl+Shift+Z ADE 回滚"
            }),
            CloseButtonText = "关闭",
            XamlRoot = (App.MainWindow?.Content as FrameworkElement)?.XamlRoot
        };
        await dialog.ShowAsync();
    }

    private void OnCommand(object sender, RoutedEventArgs e)
    {
        SetStatus("命令面板在 W1 仅保留入口；W2 接入对象命令。");
    }
}
