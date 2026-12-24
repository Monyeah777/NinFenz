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
    private ServiceGraph _svc = ServiceGraph.Current;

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
    private readonly WorkbenchSessionStore _sessionStore = new();
    private JsonObject _module = new();
    private readonly AgentPolicyStore _policyStore = new();
    private WorkbenchLayout _layout = WorkbenchLayoutStore.Default();
    private AgentPolicy _policy = new();
    private JsonObject? _agentPlan;
    private bool _policyReady;
    private bool _layoutReady;
    private readonly List<AdeNode> _adeNodes = new();
    private readonly List<AdeNode> _adeView = new();
    private readonly Dictionary<string, List<string>> _adeChildren = new();
    private string? _adeScope;
    private JsonObject _assembleInputs = new();
    private readonly Dictionary<string, string> _assetProvenance = new();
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
    private bool _initialized;

    private sealed record AdeNode(string NodeId, string Type, string Label, string Ref, string Digest, int Depth);
    private sealed record AdeRollback(string Kind, string Before, string? BlockId, string? ClaimId, string? ArtifactPath, string Diff);
    private sealed record AdeTaskStep(string NodeId, string Type, string Ref, string Text, string? DocId);

    private const string SampleModuleJson = "{\"schema\":\"nf-module/1\",\"id\":\"mod-brief\",\"version\":\"1.0.0\",\"title\":\"简报体\",\"kind\":\"section\",\"accepts\":{\"pipelines\":[\"*\"],\"assets\":[\"report\"]},\"emits\":{\"blocks\":[\"section\",\"paragraph\"]},\"template\":\"# {{SLT-01}} {{SLT-02}}\"}";

    public WorkbenchPage()
    {
        InitializeComponent();
    }

    private void OnLoaded(object sender, RoutedEventArgs e)
    {
        if (_initialized)
        {
            Refresh();
            return;
        }
        _initialized = true;
        LayoutScopeBox.SelectedIndex = 0;
        _layout = _layoutStore.LoadScope("global");
        CardDensityBox.SelectedIndex = _layout.CompactCards ? 1 : 0;
        _policy = _policyStore.Load();
        ApplyLayout();
        _layoutReady = true;
        ApplyPolicy();
        if (!_svc.Ensure())
        {
            SetStatus(_svc.Error ?? "core 未加载");
            return;
        }
        LoadSearchHistory();
        try { if (File.Exists(LastAssetPath)) _lastAssetManifest = File.ReadAllText(LastAssetPath).Trim(); } catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
        Refresh();
        RestoreSession();
        if (File.Exists(AgentRunPath)) OnAgentLoadRun(this, new RoutedEventArgs());
        if (Environment.GetEnvironmentVariable("NF_WORKBENCH_CODE_SMOKE") == "1")
        {
            BlockText.Text = "{\"a\": 1, \"b\": [true, null, 3.5], \"s\": \"hi\"}";
            SetCodeMode(true, "smoke.json");
        }
    }

    /// <summary>缓存页再次进入时只刷新数据列表；页内状态（ADE 回滚栈/游标/浮窗）保留。</summary>
    protected override void OnNavigatedTo(Microsoft.UI.Xaml.Navigation.NavigationEventArgs e)
    {
        _svc = e.Parameter as ServiceGraph ?? _svc;
        base.OnNavigatedTo(e);
        if (!_initialized) return; // 首次进入由 OnLoaded 全量初始化
        if (!_svc.Ensure()) { SetStatus(_svc.Error ?? "core 未加载"); return; }
        Refresh();
        try { if (File.Exists(LastAssetPath)) _lastAssetManifest = File.ReadAllText(LastAssetPath).Trim(); } catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
    }

    /// <summary>离开工作台时落会话（选中文档/回滚栈/检查点目录），供下次进程恢复。</summary>
    protected override void OnNavigatedFrom(Microsoft.UI.Xaml.Navigation.NavigationEventArgs e)
    {
        base.OnNavigatedFrom(e);
        if (_initialized) SaveSession();
    }

    /// <summary>保存跨进程会话：选中文档、检查点目录、回滚栈（最多 20 层）。</summary>
    private void SaveSession()
    {
        try
        {
            var session = new WorkbenchSession
            {
                DocumentId = SelectedDocId,
                LastRunDir = _lastRunDir,
                Rollback = _adeHistory
                    .Select(r => new AdeRollbackEntry(r.Kind, r.Before, r.BlockId, r.ClaimId, r.ArtifactPath, r.Diff))
                    .ToList()
            };
            _sessionStore.Save(session);
        }
        catch
        {
            // 会话落盘失败不阻塞编辑；下次进入回退到空会话。
        }
    }

    private void RestoreSession()
    {
        var session = _sessionStore.Load();
        _lastRunDir = session.LastRunDir;
        foreach (var entry in Enumerable.Reverse(session.Rollback))
        {
            _adeHistory.Push(new AdeRollback(entry.Kind, entry.Before, entry.BlockId, entry.ClaimId, entry.ArtifactPath, entry.Diff));
        }
        if (_adeHistory.Count > 0)
            AdeStatus.Text = $"已恢复回滚栈 {_adeHistory.Count} 层（跨进程）";
        if (!string.IsNullOrWhiteSpace(session.DocumentId))
            SelectDocById(session.DocumentId);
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
        var node = (AdeGraphList.SelectedIndex >= 0 && AdeGraphList.SelectedIndex < _adeView.Count) ? _adeView[AdeGraphList.SelectedIndex] : null;
        var moduleId = node is { Type: "module" } && node.Ref.Length > 0 ? node.Ref : (_module["id"]?.GetValue<string>() ?? "mod-brief");
        var moduleTitle = node is { Type: "module" } ? node.Label : (_module["title"]?.GetValue<string>() ?? "简报体");
        e.Data.SetText(moduleId);
        e.Data.Properties["module_id"] = moduleId;
        e.Data.Properties["module_title"] = moduleTitle;
    }

    private void OnOpenIade(object sender, RoutedEventArgs e) => Frame?.Navigate(typeof(IadePage), ServiceGraph.Current);

    private void OnAgentDragOver(object sender, DragEventArgs e)
    {
        e.AcceptedOperation = Windows.ApplicationModel.DataTransfer.DataPackageOperation.Copy;
    }

    private async void OnAgentDrop(object sender, DragEventArgs e)
    {
        try
        {
            string module = "mod-brief";
            try
            {
                if (e.DataView.Contains(Windows.ApplicationModel.DataTransfer.StandardDataFormats.Text))
                    module = await e.DataView.GetTextAsync();
            }
            catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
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
            // W5：模块 → Agent 计划 → 按当前策略执行；执行前抓模块快照供「回滚模块运行」。
            var before = new JsonArray();
            foreach (var b in _blocks)
                before.Add(new JsonObject { ["id"] = b["id"]?.GetValue<string>() ?? "", ["text"] = b["text"]?.GetValue<string>() ?? "" });
            OnAgentPlan(this, new RoutedEventArgs());
            if (_agentPlan is null) { SetStatus("模块 " + module + "：计划未生成"); return; }
            OnAgentExecute(this, new RoutedEventArgs());
            try
            {
                var dir = Path.Combine(HomePaths.DataHome(), "iade", "module-runs");
                Directory.CreateDirectory(dir);
                var safe = new string(module.Where(c => char.IsLetterOrDigit(c) || c is '-' or '_' or '.').ToArray());
                if (safe.Length == 0) safe = "module";
                var snapshot = new JsonObject
                {
                    ["module"] = module, ["document_id"] = SelectedDocId,
                    ["at"] = DateTimeOffset.UtcNow.ToString("O"),
                    ["plan"] = _agentPlan.DeepClone(), ["blocks_before"] = before
                };
                AtomicFile.WriteAllText(Path.Combine(dir, safe + ".json"),
                    snapshot.ToJsonString(new System.Text.Json.JsonSerializerOptions { WriteIndented = true }));
            }
            catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
            SetStatus("已把 " + module + " 放入 Agent 车道：计划已生成并按当前策略执行，可回滚模块运行。");
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnAgentDrop"); }
    }

    private async void OnDocTitleTapped(object sender, TappedRoutedEventArgs e)
    {
        try
        {
            if (SelectedDocId is null) { SetStatus("先选文档"); return; }
            var box = new TextBox { Text = DocTitleText.Text, PlaceholderText = "文档名" };
            var dialog = new ContentDialog
            {
                Title = "重命名文档", Content = box,
                PrimaryButtonText = "保存", CloseButtonText = "取消", XamlRoot = XamlRoot
            };
            if (await dialog.ShowAsync() != ContentDialogResult.Primary) return;
            var name = box.Text.Trim();
            if (name.Length == 0) { SetStatus("文档名不能为空"); return; }
            var response = _svc.IadeWorkspace.Require().RenameDocument(SelectedDocId, name);
            SetStatus(response.Ok ? "文档已改名：" + name : ("改名失败：" + response.Error?.Code + " " + response.Error?.Message));
            if (response.Ok) Refresh();
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnDocTitleTapped"); }
    }

    private void OnAdeEnter(object sender, RoutedEventArgs e)
    {
        if (AdeGraphList.SelectedIndex < 0 || AdeGraphList.SelectedIndex >= _adeView.Count) { AdeStatus.Text = "先选 ADE 节点"; return; }
        var node = _adeView[AdeGraphList.SelectedIndex];
        if (!_adeChildren.ContainsKey(node.NodeId)) { AdeStatus.Text = node.Type + " 节点没有子层级"; return; }
        _adeScope = node.NodeId;
        ApplyAdeFilter(announce: true);
        AdeStatus.Text = "已进入 " + node.Type + " · " + node.Label + "（" + _adeView.Count + " 个后代节点）";
    }

    private void OnAdeBack(object sender, RoutedEventArgs e)
    {
        _adeScope = null;
        ApplyAdeFilter(announce: true);
    }

    private void OnRollbackModuleRun(object sender, RoutedEventArgs e)
    {
        if (SelectedDocId is null) { AdeStatus.Text = "先选文档"; return; }
        var dir = Path.Combine(HomePaths.DataHome(), "iade", "module-runs");
        if (!Directory.Exists(dir)) { AdeStatus.Text = "没有模块运行记录"; return; }
        var file = Directory.EnumerateFiles(dir, "*.json").OrderByDescending(File.GetLastWriteTimeUtc).FirstOrDefault();
        if (file is null) { AdeStatus.Text = "没有模块运行记录"; return; }
        try
        {
            var doc = JsonNode.Parse(File.ReadAllText(file)) as JsonObject;
            if (doc?["blocks_before"] is not JsonArray rows) { AdeStatus.Text = "运行记录缺快照"; return; }
            var n = 0;
            foreach (var row in rows.OfType<JsonObject>())
            {
                var bid = row["id"]?.GetValue<string>() ?? "";
                var text = row["text"]?.GetValue<string>() ?? "";
                if (bid.Length == 0) continue;
                var r = _svc.IadeWorkspace.Require().UpdateBlock(SelectedDocId, bid, text);
                if (r.Ok) n++;
            }
            OnDocSelected(this, null!);
            AdeStatus.Text = "已回滚模块运行快照：" + n + " 块";
        }
        catch (Exception ex) { AdeStatus.Text = "回滚失败：" + ex.Message; }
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
        if (!_svc.Ensure()) { SetStatus(_svc.Error ?? "core 未加载"); return; }
        var picker = new Windows.Storage.Pickers.FileOpenPicker();
        foreach (var ext in new[] { ".md", ".markdown", ".txt", ".json", ".yaml", ".yml", ".csv", ".html", ".htm", ".docx", ".epub", ".pdf" })
            picker.FileTypeFilter.Add(ext);
        WindowInterop.InitializePicker(picker, this);
        var file = await picker.PickSingleFileAsync();
        if (file is null) return;
        var response = _svc.IadeWorkspace.Require().ImportFile(file.Path);
        if (!response.Ok) { SetStatus(response.Error?.Code + ": " + response.Error?.Message); return; }
        Refresh();
        SelectDocById(response.Result?["document"]?["id"]?.GetValue<string>() ?? "");
        SetStatus("已导入：" + file.Name);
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
            var response = _svc.IadeWorkspace.Require().ImportFolder(folder.Path, recursive: false);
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
        var response = _svc.IadeWorkspace.Require().ImportText(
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
        if (!_svc.Ensure()) { SetStatus(_svc.Error ?? "core 未加载"); return; }
        var response = _svc.IadeWorkspace.Require().Repair();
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
        try { if (File.Exists(SearchHistoryPath)) File.Delete(SearchHistoryPath); } catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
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
        catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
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
            AtomicFile.WriteAllText(SearchHistoryPath, new JsonArray(_searchHistory.Select(q => (JsonNode)JsonValue.Create(q)!).ToArray()).ToJsonString());
        }
        catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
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
        if (!_svc.Ensure()) return;
        var field = SearchFilterBox.SelectedIndex switch { 1 => "title", 2 => "text", _ => "all" };
        var sort = SearchSortBox.SelectedIndex == 1 ? "title" : "default";
        var response = _svc.IadeWorkspace.Require().Search(_lastSearch, SearchPageSize, _searchOffset, field, sort);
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
        if (!_svc.Ensure()) { SetStatus(_svc.Error ?? "core 未加载"); return; }
        var sb = new System.Text.StringBuilder();
        sb.AppendLine("# 分页样本");
        sb.AppendLine();
        for (var i = 1; i <= 60; i++)
        {
            sb.AppendLine($"NEEDLE paragraph {i}: 这是第 {i} 段用于验证搜索分页的正文。");
            sb.AppendLine();
        }
        var response = _svc.IadeWorkspace.Require().ImportText("iade-paging-sample.md", sb.ToString());
        if (!response.Ok) { SetStatus(response.Error?.Code + ": " + response.Error?.Message); return; }
        Refresh();
        SelectDocById(response.Result?["document"]?["id"]?.GetValue<string>() ?? "");
        SetStatus("已导入分页样本：60 段 NEEDLE；可搜索并翻页。");
    }

    private void OnExportAssetDefault(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) { SetStatus(_svc.Error ?? "core 未加载"); return; }
        var doc = SelectedDocId;
        if (doc is null) { SetStatus("先选择文档"); return; }
        var outDir = Path.Combine(HomePaths.DataHome(), "assets", DateTime.Now.ToString("yyyyMMdd-HHmmss"));
        Directory.CreateDirectory(outDir);
        var block = SelectedBlockId;
        var response = _svc.IadeWorkspace.Require().CreateAsset(doc, outDir, block is null ? null : new[] { block });
        if (!response.Ok) { SetStatus("资产导出失败：" + response.Error?.Code + " " + response.Error?.Message); return; }
        var manifest = response.Result?["path"]?.GetValue<string>()
            ?? response.Result?["manifest_path"]?.GetValue<string>()
            ?? outDir;
        _lastAssetManifest = manifest;
        try { Directory.CreateDirectory(Path.GetDirectoryName(LastAssetPath)!); AtomicFile.WriteAllText(LastAssetPath, manifest); } catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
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
        var response = _svc.IadeWorkspace.Require().VerifyAsset(_lastAssetManifest);
        SetStatus(response.Ok
            ? "资产验证通过：" + (response.Result?["id"]?.GetValue<string>() ?? _lastAssetManifest)
            : "资产验证失败：" + response.Error?.Code + " " + response.Error?.Message);
    }

    private void OnThreeSourceDemo(object sender, RoutedEventArgs e)
    {
        try
        {
        if (!_svc.Ensure()) { SetStatus(_svc.Error ?? "core 未加载"); return; }
        var dir = Path.Combine(HomePaths.DataHome(), "three-source-demo");
        Directory.CreateDirectory(dir);
        var pdf = Path.Combine(dir, "q3-paper.pdf");
        var md = Path.Combine(dir, "q3-notes.md");
        var html = Path.Combine(dir, "q3-web.html");
        File.WriteAllBytes(pdf, MinimalPdf());
        AtomicFile.WriteAllText(md, "# Q3 notes" + Environment.NewLine + Environment.NewLine + "Revenue 100; growth 10%." + Environment.NewLine, new UTF8Encoding(false));
        AtomicFile.WriteAllText(html, "<h1>Q3 web</h1><p>Revenue 100; growth 10%.</p>", new UTF8Encoding(false));

        var imported = new List<string>();
        string? firstDoc = null;
        foreach (var path in new[] { pdf, md, html })
        {
            var response = _svc.IadeWorkspace.Require().ImportFile(path);
            if (!response.Ok) { SetStatus("三源导入失败：" + response.Error?.Code + " " + response.Error?.Message); return; }
            var docId = response.Result?["document"]?["id"]?.GetValue<string>();
            if (string.IsNullOrWhiteSpace(docId)) continue;
            imported.Add(docId);
            firstDoc ??= docId;
            var opened = _svc.IadeWorkspace.Require().Open(docId);
            var block = opened.Result?["blocks"]?[0]?["id"]?.GetValue<string>();
            if (block is null) continue;
            _svc.IadeWorkspace.Require().Annotate(docId, block, "Q3 revenue evidence");
            _svc.IadeWorkspace.Require().ClaimCreate(docId, block, "Q3 revenue evidence", new[] { block });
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
                SafeLog.Append(Path.Combine(HomePaths.DataHome(), "workbench-error.log"), DateTimeOffset.Now + " " + ex);
            }
            catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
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
        if (DocList.Items.Count > 0 && DocList.SelectedIndex < 0) DocList.SelectedIndex = 0;
        var stats = _svc.IadeWorkspace.Require().Stats();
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
        var response = _svc.IadeWorkspace.Require().Open(id);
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
        var claims = _svc.IadeWorkspace.Require().ClaimList(id);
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
        SaveSession();
    }

    private void RefreshFormalModule()
    {
        if (!_svc.Ensure()) return;
        try
        {
            if (_module.Count == 0)
                _module = JsonNode.Parse(SampleModuleJson).Require().AsObject();
            var module = _module;
            var response = _svc.IadeWorkspace.Require().WorkbenchGraph(new[] { module }, EvidenceToggle.IsOn, _artifacts);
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
        var response = _svc.IadeWorkspace.Require().UpdateBlock(doc, block, BlockText.Text);
        SetStatus(response.Ok ? "块已保存" : (response.Error?.Code + ": " + response.Error?.Message));
        if (response.Ok) OnDocSelected(this, null!);
    }

    private void OnAnnotate(object sender, RoutedEventArgs e)
    {
        var doc = SelectedDocId;
        var block = SelectedBlockId;
        if (doc is null || block is null || string.IsNullOrWhiteSpace(AnnotationBox.Text)) { SetStatus("先选择块并填写标注"); return; }
        var response = _svc.IadeWorkspace.Require().Annotate(doc, block, AnnotationBox.Text.Trim());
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
        try
        {
            var picker = new Windows.Storage.Pickers.FileOpenPicker();
            picker.FileTypeFilter.Add(".json");
            WindowInterop.InitializePicker(picker, this);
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
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnLoadModule"); }
    }

    private async void OnEditFormalModule(object sender, RoutedEventArgs e)
    {
        try
        {
            if (_module.Count == 0) RefreshFormalModule();
            var box = new TextBox
            {
                AcceptsReturn = true, TextWrapping = TextWrapping.Wrap, MinHeight = 260,
                Text = _module.ToJsonString(new System.Text.Json.JsonSerializerOptions { WriteIndented = true })
            };
            var panel = new StackPanel { Spacing = 8 };
            panel.Children.Add(new TextBlock
            {
                Text = "编辑正式模块（nf-module/1）。保存到 <home>/iade/modules/<id>.json；标题/槽位模板即改即生效。",
                TextWrapping = TextWrapping.Wrap
            });
            panel.Children.Add(box);
            var dialog = new ContentDialog
            {
                Title = "编辑正式模块", Content = panel,
                PrimaryButtonText = "保存", CloseButtonText = "取消", XamlRoot = XamlRoot
            };
            if (await dialog.ShowAsync() != ContentDialogResult.Primary) return;
            try
            {
                if (JsonNode.Parse(box.Text) is not JsonObject parsed ||
                    parsed["schema"]?.GetValue<string>() != "nf-module/1")
                { SetStatus("模块必须是 nf-module/1 JSON"); return; }
                var mid = parsed["id"]?.GetValue<string>() ?? "";
                if (mid.Length == 0 || !mid.All(c => char.IsLetterOrDigit(c) || c is '-' or '_' or '.'))
                { SetStatus("模块 id 为空或含非法字符"); return; }
                var dir = Path.Combine(HomePaths.DataHome(), "iade", "modules");
                Directory.CreateDirectory(dir);
                var path = Path.Combine(dir, mid + ".json");
                AtomicFile.WriteAllText(path, parsed.ToJsonString(new System.Text.Json.JsonSerializerOptions { WriteIndented = true }));
                _module = parsed;
                RefreshFormalModule();
                SetStatus("已保存正式模块：" + path);
            }
            catch (Exception ex)
            {
                SetStatus("模块保存失败：" + ex.Message);
            }
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnEditFormalModule"); }
    }

    private void OnDragFormalToAgent(object sender, RoutedEventArgs e)
    {
        RightStatus.Text = "已选择正式模块 简报体；W5 接入计划/执行，当前不伪造运行。";
    }

    private async void OnEditModule(object sender, RoutedEventArgs e)
    {
        try
        {
            var doc = SelectedDocId;
            AdeNode? node = (AdeGraphList.SelectedIndex >= 0 && AdeGraphList.SelectedIndex < _adeView.Count)
                ? _adeView[AdeGraphList.SelectedIndex] : null;
            if (doc is not null && node is { Type: "module" } && node.Ref.Length > 0 &&
                _blocks.Any(b => b["id"]?.GetValue<string>() == node.Ref))
            {
                var block = _blocks.First(b => b["id"]?.GetValue<string>() == node.Ref);
                var box = new TextBox { AcceptsReturn = true, TextWrapping = TextWrapping.Wrap, MinHeight = 120, Text = block["text"]?.GetValue<string>() ?? "" };
                var panel = new StackPanel { Spacing = 8 };
                panel.Children.Add(new TextBlock { Text = "编辑文档结构模块的标题块（【模块A】/ # 标题 会重新识别为模块）；保存即写回块。", TextWrapping = TextWrapping.Wrap });
                panel.Children.Add(box);
                var dialog = new ContentDialog
                {
                    Title = "编辑文档结构模块", Content = panel,
                    PrimaryButtonText = "保存", CloseButtonText = "取消", XamlRoot = XamlRoot
                };
                if (await dialog.ShowAsync() != ContentDialogResult.Primary) return;
                var response = _svc.IadeWorkspace.Require().UpdateBlock(doc, node.Ref, box.Text);
                SetStatus(response.Ok ? "模块标题块已保存" : ("模块保存失败：" + response.Error?.Code + " " + response.Error?.Message));
                if (response.Ok) OnDocSelected(this, null!);
                return;
            }
            BlockText.Focus(FocusState.Programmatic);
            SetStatus("文档结构模块：先在 ADE 图选择一个 module 节点再编辑标题/块。");
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnEditModule"); }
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
        var response = _svc.IadeWorkspace.Require().ClaimCreate(doc, block, text, evidence);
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
        var response = _svc.IadeWorkspace.Require().ClaimUpdate(id, status);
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
        try { if (File.Exists(LastAssetPath)) _lastAssetManifest = File.ReadAllText(LastAssetPath).Trim(); } catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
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
        try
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
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnShortcuts"); }
    }

    private void OnCommand(object sender, RoutedEventArgs e)
    {
        SetStatus("命令面板在 W1 仅保留入口；W2 接入对象命令。");
    }
}
