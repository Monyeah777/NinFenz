using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.Workbench;
using System.Security.Cryptography;
using System.Text;

namespace NFStudio.App.Pages;

public sealed partial class WorkbenchPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;

    private readonly List<WorkbenchDocumentView> _documents = new();
    private readonly List<WorkbenchBlockView> _blocks = new();
    private readonly List<WorkbenchAnnotationView> _annotations = new();
    private readonly List<WorkbenchClaimView> _claims = new();
    private readonly List<WorkbenchSearchHitView> _hits = new();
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
    private WorkbenchSessionConflictFlow? _sessionFlow;
    private bool _sessionConflictPrompting;
    private WorkbenchSessionConflictFlow SessionFlow => _sessionFlow ??= new WorkbenchSessionConflictFlow(_sessionStore);
    private WorkbenchModule _module = WorkbenchModule.Empty;
    private readonly AgentPolicyStore _policyStore = new();
    private WorkbenchLayout _layout = WorkbenchLayoutStore.Default();
    private AgentPolicy _policy = new();
    private WorkbenchAgentPlan? _agentPlan;
    private bool _policyReady;
    private bool _layoutReady;
    private readonly List<AdeGraphNode> _adeNodes = new();
    private readonly List<AdeGraphNode> _adeView = new();
    private readonly Dictionary<string, List<string>> _adeChildren = new();
    private string? _adeScope;
    private WorkbenchAssembleInputs _assembleInputs = new();
    private readonly Dictionary<string, string> _assetProvenance = new();
    private readonly List<WorkbenchArtifact> _artifacts = new();
    private WorkbenchAdeTask? _adeTask;
    private string? _adeGraphDigest;
    private string? _adeTaskGraphDigest;
    private bool _codeMode;
    private bool _syncingCode;
    private readonly List<WorkbenchAgentStep> _agentSteps = new();
    private int _agentCursor;
    private bool _agentCancelled;
    private static string AgentRunFolder => Path.Combine(HomePaths.DataHome(), "agent-runs");
    private readonly Stack<AdeRollbackEntry> _adeHistory = new();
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

    private sealed record AdeTaskStep(string NodeId, string Type, string Ref, string Text, string? DocId);

    private static readonly string SampleModuleJson = "{\"schema\":\"nf-module/1\",\"id\":\"mod-brief\",\"version\":\"1.0.0\",\"title\":\"" + UxText.Get("UxCode_Workbench_BriefTitle") + "\",\"kind\":\"section\",\"accepts\":{\"pipelines\":[\"*\"],\"assets\":[\"report\"]},\"emits\":{\"blocks\":[\"section\",\"paragraph\"]},\"template\":\"# {{SLT-01}} {{SLT-02}}\"}";

    public WorkbenchPage()
    {
        InitializeComponent();
        var undoMoveText = UxText.Get("UxCode_Workbench_AdeUndoMove");
        AdeUndoMoveButton.Content = undoMoveText;
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(AdeUndoMoveButton, undoMoveText);
        var undoMoveHelp = UxText.Get("UxCode_Workbench_AdeUndoMoveHelp");
        ToolTipService.SetToolTip(AdeUndoMoveButton, undoMoveHelp);
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetHelpText(AdeUndoMoveButton, undoMoveHelp);
        var redoMoveText = UxText.Get("UxCode_Workbench_AdeRedoMove");
        AdeRedoMoveButton.Content = redoMoveText;
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(AdeRedoMoveButton, redoMoveText);
        var redoMoveHelp = UxText.Get("UxCode_Workbench_AdeRedoMoveHelp");
        ToolTipService.SetToolTip(AdeRedoMoveButton, redoMoveHelp);
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetHelpText(AdeRedoMoveButton, redoMoveHelp);
    }

    private void OnLoaded(object sender, RoutedEventArgs e)
    {
        if (_initialized)
        {
            Refresh();
            return;
        }
        _initialized = true;
        _adeSnapEnabled = AppSettings.WorkbenchSnapGuides;
        AdeSnapToggle.IsChecked = _adeSnapEnabled;
        GranularityBox.SelectedIndex = Math.Clamp(AppSettings.WorkbenchAdeGranularity, 0, GranularityBox.Items.Count - 1);
        LayoutScopeBox.SelectedIndex = 0;
        _layout = _layoutStore.LoadScope("global");
        CardDensityBox.SelectedIndex = _layout.CompactCards ? 1 : 0;
        _policy = _policyStore.Load();
        ApplyLayout();
        _layoutReady = true;
        ApplyPolicy();
        if (!_svc.Ensure())
        {
            SetStatus(_svc.Error ?? UxText.Get("UxCode_Workbench_CoreNotLoaded"));
            return;
        }
        LoadSearchHistory();
        try { if (File.Exists(LastAssetPath)) _lastAssetManifest = File.ReadAllText(LastAssetPath).Trim(); } catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
        Refresh();
        RestoreSession();
        AgentHistory.Header = UxText.Get("UxCode_Studio_History");
        AgentHistory.SelectionChanged += HistorySelected;
        RefreshHistory();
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
        if (!_svc.Ensure()) { SetStatus(_svc.Error ?? UxText.Get("UxCode_Workbench_CoreNotLoaded")); return; }
        Refresh();
        if (SessionFlow.HasConflict) _ = ShowSessionConflictAsync();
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
                Rollback = _adeHistory.ToList()
            };
            if (!SessionFlow.TrySave(session))
            {
                SetStatus(UxText.Get("UxCode_Workbench_SessionConflictPending"));
                _ = ShowSessionConflictAsync();
            }
        }
        catch
        {
            // 会话落盘失败不阻塞编辑；下次进入回退到空会话。
        }
    }

    private string? SelectedDocId =>
        DocList.SelectedIndex >= 0 && DocList.SelectedIndex < _documents.Count
            ? _documents[DocList.SelectedIndex].Id : null;

    private string? SelectedBlockId =>
        BlockList.SelectedIndex >= 0 && BlockList.SelectedIndex < _blocks.Count
            ? _blocks[BlockList.SelectedIndex].Id : null;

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
        RenderAdeEdgeLines();
        ThemeButton.Content = _layout.DarkTheme ? UxText.Get("UxCode_Workbench_ThemeDark") : UxText.Get("UxCode_Workbench_ThemeLight");
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(ThemeButton, UxText.Format("UxCode_Workbench_ThemeToggleName", _layout.DarkTheme ? UxText.Get("UxCode_Workbench_ThemeDark") : UxText.Get("UxCode_Workbench_ThemeLight")));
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
        2 => "task-" + (_adeTask?.Id ?? "current"),
        _ => "global"
    };

    private void OnLayoutScopeChanged(object sender, SelectionChangedEventArgs e)
    {
        if (!_layoutReady) return;
        _layout = _layoutStore.LoadScope(LayoutScopeKey());
        ApplyLayout();
        SetStatus(UxText.Get("UxCode_Workbench_LayoutScopePrefix") + ((LayoutScopeBox.SelectedItem as ComboBoxItem)?.Content?.ToString() ?? UxText.Get("UxCode_Workbench_Global")));
    }

    private void OnSimple(object sender, RoutedEventArgs e) => ApplyPreset(WorkbenchPreset.Simple);
    private void OnStudio(object sender, RoutedEventArgs e) => ApplyPreset(WorkbenchPreset.Studio);
    private void OnAde(object sender, RoutedEventArgs e) => ApplyPreset(WorkbenchPreset.Ade);

    private void ApplyPreset(WorkbenchPreset preset)
    {
        _layout = WorkbenchLayoutStore.Default(preset);
        ApplyLayout();
        SaveLayout();
        SetStatus(UxText.Format("UxCode_Workbench_LayoutPresetSaved", preset));
    }

    private void OnSaveLayout(object sender, RoutedEventArgs e)
    {
        SaveLayout();
        SetStatus(UxText.Get("UxCode_Workbench_LayoutSaved"));
    }

    private void OnResetLayout(object sender, RoutedEventArgs e)
    {
        _layout = WorkbenchLayoutStore.Default();
        ApplyLayout();
        SaveLayout();
        ResetAdeCanvasLayout();
        SetStatus(UxText.Get("UxCode_Workbench_StudioLayoutRestored"));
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
        SetStatus(UxText.Get("UxCode_Workbench_ModuleFormPrefix") + (CardFormBox.SelectedItem as ComboBoxItem)?.Content);
    }

    private void OnCardDensityChanged(object sender, SelectionChangedEventArgs e)
    {
        if (!_layoutReady) return;
        _layout.CompactCards = CardDensityBox.SelectedIndex == 1;
        ApplyCardDensity();
        SaveLayout();
        SetStatus(UxText.Get("UxCode_Workbench_CardDensityPrefix") + ((CardDensityBox.SelectedItem as ComboBoxItem)?.Content?.ToString() ?? UxText.Get("UxCode_Workbench_DensityComfortable")));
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
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(editor, UxText.Get("UxCode_Workbench_FloatCanvasTitle"));
        var sync = new Button { Content = UxText.Get("UxCode_Workbench_SyncBackToEditor") };
        sync.Click += (_, _) =>
        {
            BlockText.Text = editor.Text;
            SetStatus(UxText.Get("UxCode_Workbench_FloatEditorSynced"));
        };
        var panel = new StackPanel { Spacing = 8, Padding = new Thickness(16) };
        panel.Children.Add(new TextBlock { Text = UxText.Get("UxCode_Workbench_FloatCanvasTitle"), FontSize = 16, FontWeight = Microsoft.UI.Text.FontWeights.SemiBold });
        panel.Children.Add(status);
        panel.Children.Add(editor);
        panel.Children.Add(sync);
        var window = new Window { Title = UxText.Get("UxCode_Workbench_FloatCanvasWindowTitle"), Content = new ScrollViewer { Content = panel } };
        var timer = DispatcherQueue.CreateTimer();
        timer.Interval = TimeSpan.FromMilliseconds(700);
        timer.Tick += (_, _) =>
        {
            status.Text = DocTitleText.Text + UxText.Get("UxCode_Workbench_CanvasCurrentBlock") + (SelectedBlockId ?? UxText.Get("UxCode_Workbench_NotSelected"))
                + Environment.NewLine + (string.IsNullOrWhiteSpace(ResultBox.Text) ? UxText.Get("UxCode_Workbench_NoAssemblyResult") : UxText.Get("UxCode_Workbench_HasAssemblyResult"));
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
        SetStatus(UxText.Get("UxCode_Workbench_FloatCanvasStatus"));
    }

    private void OnFloatLeft(object sender, RoutedEventArgs e)
    {
        if (_floatLeftWindow is not null) { _floatLeftWindow.Activate(); return; }
        var docs = new ListView { Height = 360 };
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(docs, UxText.Get("UxCode_Workbench_FloatWorkspaceTitle"));
        foreach (var doc in _documents)
            docs.Items.Add(doc.Name ?? "document");
        docs.SelectedIndex = DocList.SelectedIndex;
        docs.SelectionChanged += (_, _) =>
        {
            if (docs.SelectedIndex >= 0 && docs.SelectedIndex < _documents.Count)
            {
                DocList.SelectedIndex = docs.SelectedIndex;
                SetStatus(UxText.Get("UxCode_Workbench_FloatWorkspaceSwitched") + (_documents[docs.SelectedIndex].Name ?? ""));
            }
        };
        var refresh = new Button { Content = UxText.Get("UxCode_Workbench_RefreshList") };
        refresh.Click += (_, _) =>
        {
            docs.Items.Clear();
            foreach (var doc in _documents) docs.Items.Add(doc.Name ?? "document");
            docs.SelectedIndex = DocList.SelectedIndex;
        };
        var panel = new StackPanel { Spacing = 8, Padding = new Thickness(16) };
        panel.Children.Add(new TextBlock { Text = UxText.Get("UxCode_Workbench_FloatWorkspaceTitle"), FontSize = 16, FontWeight = Microsoft.UI.Text.FontWeights.SemiBold });
        panel.Children.Add(refresh);
        panel.Children.Add(docs);
        var window = new Window { Title = UxText.Get("UxCode_Workbench_FloatWorkspaceWindowTitle"), Content = new ScrollViewer { Content = panel } };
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
        SetStatus(UxText.Get("UxCode_Workbench_FloatWorkspaceStatus"));
    }

    private void OnFloatRight(object sender, RoutedEventArgs e)
    {
        if (_floatWindow is not null)
        {
            _floatWindow.Activate();
            return;
        }
        var text = new TextBlock { TextWrapping = TextWrapping.Wrap, FontSize = 13 };
        var goal = new TextBox { Text = AgentGoalBox.Text, PlaceholderText = UxText.Get("UxCode_Workbench_AgentGoalPlaceholder") };
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(goal, UxText.Get("UxCode_Workbench_AgentGoalPlaceholder"));
        var planButton = new Button { Content = UxText.Get("UxCode_Workbench_GeneratePlan") };
        var reportButton = new Button { Content = UxText.Get("UxCode_Workbench_AgentGenerateReport") };
        planButton.Click += (_, _) => { AgentGoalBox.Text = goal.Text; OnAgentPlan(this, new RoutedEventArgs()); };
        reportButton.Click += (_, _) => { AgentGoalBox.Text = goal.Text; OnAgentReport(this, new RoutedEventArgs()); };
        var panel = new StackPanel { Spacing = 8, Padding = new Thickness(16) };
        panel.Children.Add(new TextBlock { Text = UxText.Get("UxCode_Workbench_FloatAgentTitle"), FontSize = 16, FontWeight = Microsoft.UI.Text.FontWeights.SemiBold });
        panel.Children.Add(text);
        panel.Children.Add(goal);
        panel.Children.Add(planButton);
        panel.Children.Add(reportButton);
        var window = new Window
        {
            Title = UxText.Get("UxCode_Workbench_FloatPanelWindowTitle"),
            Content = new ScrollViewer { Content = panel }
        };
        var timer = DispatcherQueue.CreateTimer();
        timer.Interval = TimeSpan.FromMilliseconds(500);
        timer.Tick += (_, _) =>
        {
            var plan = _agentPlan is null ? "" : Environment.NewLine + "Agent plan: " + _agentPlan.RawJson;
            var result = string.IsNullOrWhiteSpace(ResultBox.Text) ? "" : Environment.NewLine + UxText.Get("UxCode_Workbench_ResultPreview") + Environment.NewLine + ResultBox.Text;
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
        SetStatus(UxText.Get("UxCode_Workbench_FloatAgentStatus"));
    }

    private void OnModuleDragStarting(UIElement sender, DragStartingEventArgs e)
    {
        var node = (AdeGraphList.SelectedIndex >= 0 && AdeGraphList.SelectedIndex < _adeView.Count) ? _adeView[AdeGraphList.SelectedIndex] : null;
        var moduleId = node is { Type: "module" } && node.Ref.Length > 0 ? node.Ref : (_module.Id ?? "mod-brief");
        var moduleTitle = node is { Type: "module" } ? node.Label : (_module.Title ?? UxText.Get("UxCode_Workbench_BriefTitle"));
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
            await HandModuleToAgentAsync(module);
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnAgentDrop"); }
    }

    /// <summary>A3: whichever module the graph selection means, click and drag use the same handoff.</summary>
    private string CurrentAgentModuleId()
    {
        var node = (AdeGraphList.SelectedIndex >= 0 && AdeGraphList.SelectedIndex < _adeView.Count) ? _adeView[AdeGraphList.SelectedIndex] : null;
        return node is { Type: "module" } && node.Ref.Length > 0 ? node.Ref : (_module.Id ?? "mod-brief");
    }

    /// <summary>A3: non-drag path sharing the drag outcome—confirmation, plan, execution and snapshot.</summary>
    private async Task HandModuleToAgentAsync(string module)
    {
        AgentGoalBox.Text = UxText.Get("UxCode_Workbench_HandleModulePrefix") + module + UxText.Get("UxCode_Workbench_AgentGoalSuffix");
        var dialog = new ContentDialog
        {
            Title = UxText.Get("UxCode_Workbench_HandModuleToAgent"),
            Content = UxText.Get("UxCode_Workbench_AgentDialogBody"),
            PrimaryButtonText = UxText.Get("UxCode_Workbench_GenerateReport"),
            CloseButtonText = UxText.Get("UxCode_Workbench_Cancel"),
            DefaultButton = ContentDialogButton.Close, // pressing Enter must not start the agent automatically
            XamlRoot = (App.MainWindow?.Content as FrameworkElement)?.XamlRoot
        };
        if (await dialog.ShowAsync() != ContentDialogResult.Primary) return;
        // W5：模块 → Agent 计划 → 按当前策略执行；执行前抓模块快照供「回滚模块运行」。
        var before = _blocks.ToList();
        OnAgentPlan(this, new RoutedEventArgs());
        var plan = _agentPlan;
        if (plan is null) { SetStatus(UxText.Get("UxCode_Workbench_ModulePrefix") + module + UxText.Get("UxCode_Workbench_PlanNotGeneratedSuffix")); return; }
        OnAgentExecute(this, new RoutedEventArgs());
        if (_agentPlan != plan || _agentCancelled || _agentCursor != plan.StepCount) { SetStatus(AgentStatus.Text); return; }
        if (!WorkbenchPersistence.TrySaveModuleRun(HomePaths.DataHome(), module, SelectedDocId, DateTimeOffset.UtcNow.ToString("O"), plan, before, out var snapshotError))
        {
            SetStatus(UxText.Get("UxCode_Workbench_ModuleSaveFailed") + snapshotError);
            return;
        }
        SetStatus(UxText.Get("UxCode_Workbench_PlacedPrefix") + module + UxText.Get("UxCode_Workbench_AgentLaneSuffix"));
    }


    private async void OnDocTitleTapped(object sender, TappedRoutedEventArgs e)
    {
        try { await RenameSelectedDocumentAsync(); }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnDocTitleTapped"); }
    }

    private void OnRenameAccel(KeyboardAccelerator sender, KeyboardAcceleratorInvokedEventArgs args)
    {
        args.Handled = true;
        _ = RenameSelectedDocumentAsync();
    }

    private async Task RenameSelectedDocumentAsync()
    {
        try
        {
            if (SelectedDocId is null) { SetStatus(UxText.Get("UxCode_Workbench_SelectDocFirst")); return; }
            var box = new TextBox { Text = DocTitleText.Text, PlaceholderText = UxText.Get("UxCode_Workbench_DocumentNamePlaceholder") };
            Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(box, UxText.Get("UxCode_Workbench_RenameDocument"));
            var dialog = new ContentDialog
            {
                Title = UxText.Get("UxCode_Workbench_RenameDocument"), Content = box,
                PrimaryButtonText = UxText.Get("UxCode_Workbench_Save"), CloseButtonText = UxText.Get("UxCode_Workbench_Cancel"), XamlRoot = XamlRoot
            };
            if (await dialog.ShowAsync() != ContentDialogResult.Primary) return;
            var name = box.Text.Trim();
            if (name.Length == 0) { SetStatus(UxText.Get("UxCode_Workbench_DocumentNameRequired")); return; }
            var response = _svc.IadeWorkspace.Require().RenameDocument(SelectedDocId, name);
            SetStatus(response.Ok ? UxText.Get("UxCode_Workbench_DocumentRenamed") + name : (UxText.Get("UxCode_Workbench_RenameFailed") + UxText.ErrorStatus(response.Error?.Code, response.Error?.Message, response.Error?.Fix)));
            if (response.Ok) Refresh();
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnDocTitleTapped"); }
    }

    private void OnAdeEnter(object sender, RoutedEventArgs e)
    {
        if (AdeGraphList.SelectedIndex < 0 || AdeGraphList.SelectedIndex >= _adeView.Count) { AdeStatus.Text = UxText.Get("UxCode_Workbench_SelectAdeNodeFirst"); return; }
        var node = _adeView[AdeGraphList.SelectedIndex];
        if (!_adeChildren.ContainsKey(node.NodeId)) { AdeStatus.Text = node.Type + UxText.Get("UxCode_Workbench_NodeNoChildren"); return; }
        _adeScope = node.NodeId;
        ApplyAdeFilter(announce: true);
        AdeStatus.Text = UxText.Format("UxCode_Workbench_AdeEntered", node.Type, node.Label, _adeView.Count);
    }

    private void OnAdeBack(object sender, RoutedEventArgs e)
    {
        _adeScope = null;
        ApplyAdeFilter(announce: true);
    }

    private void OnRollbackModuleRun(object sender, RoutedEventArgs e)
    {
        if (SelectedDocId is null) { AdeStatus.Text = UxText.Get("UxCode_Workbench_SelectDocFirst"); return; }
        var dir = Path.Combine(HomePaths.DataHome(), "iade", "module-runs");
        if (!Directory.Exists(dir)) { AdeStatus.Text = UxText.Get("UxCode_Workbench_NoModuleRun"); return; }
        var file = Directory.EnumerateFiles(dir, "*.json").OrderByDescending(File.GetLastWriteTimeUtc).FirstOrDefault();
        if (file is null) { AdeStatus.Text = UxText.Get("UxCode_Workbench_NoModuleRun"); return; }
        try
        {
            var rows = WorkbenchJsonBoundary.ParseModuleRunBlocksBefore(File.ReadAllText(file));
            if (rows is null) { AdeStatus.Text = UxText.Get("UxCode_Workbench_RunRecordNoSnapshot"); return; }
            var n = 0;
            foreach (var row in rows)
            {
                var bid = row.Id ?? "";
                var text = row.Text ?? "";
                if (bid.Length == 0) continue;
                var r = _svc.IadeWorkspace.Require().UpdateBlock(SelectedDocId, bid, text);
                if (r.Ok) n++;
            }
            OnDocSelected(this, null!);
            AdeStatus.Text = UxText.Get("UxCode_Workbench_ModuleRunRolledBack") + n + UxText.Get("UxCode_Workbench_BlocksSuffix");
        }
        catch (Exception ex) { AdeStatus.Text = UxText.Get("UxCode_Workbench_RollbackFailed") + ex.Message; }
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
        if (!_svc.Ensure()) { SetStatus(_svc.Error ?? UxText.Get("UxCode_Workbench_CoreNotLoaded")); return; }
        var picker = new Windows.Storage.Pickers.FileOpenPicker();
        foreach (var ext in new[] { ".md", ".markdown", ".txt", ".json", ".yaml", ".yml", ".csv", ".html", ".htm", ".docx", ".epub", ".pdf" })
            picker.FileTypeFilter.Add(ext);
        WindowInterop.InitializePicker(picker, this);
        var file = await picker.PickSingleFileAsync();
        if (file is null) return;
        var response = _svc.IadeWorkspace.Require().ImportFile(file.Path);
        if (!response.Ok) { SetStatus(UxText.ErrorStatus(response.Error?.Code, response.Error?.Message, response.Error?.Fix)); return; }
        Refresh();
        SelectDocById(WorkbenchViewParser.DocumentId(response) ?? "");
        SetStatus(UxText.Get("UxCode_Workbench_Imported") + file.Name);
    }

    private async void OnImportFolder(object sender, RoutedEventArgs e)
    {
        try
        {
            if (!_svc.Ensure()) { SetStatus(_svc.Error ?? UxText.Get("UxCode_Workbench_CoreNotLoaded")); return; }
            var picker = new Windows.Storage.Pickers.FolderPicker();
            picker.FileTypeFilter.Add("*");
            WindowInterop.InitializePicker(picker, this);
            var folder = await picker.PickSingleFolderAsync();
            if (folder is null) return;
            var response = _svc.IadeWorkspace.Require().ImportFolder(folder.Path, recursive: false);
            if (!response.Ok) { SetStatus(UxText.ErrorStatus(response.Error?.Code, response.Error?.Message, response.Error?.Fix)); return; }
            var folderResult = WorkbenchViewParser.ImportFolder(response);
            Refresh();
            SetStatus(UxText.Format("UxCode_Workbench_ImportFolderSummary", folderResult.Imported, folderResult.Skipped, folderResult.ErrorCount));
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnImportFolder"); }
    }

    private void OnSample(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) { SetStatus(_svc.Error ?? UxText.Get("UxCode_Workbench_CoreNotLoaded")); return; }
        var response = _svc.IadeWorkspace.Require().ImportText(
            "iade-workbench-sample.md",
            UxText.Get("UxCode_Workbench_SampleDocument"));
        if (!response.Ok) { SetStatus(UxText.ErrorStatus(response.Error?.Code, response.Error?.Message, response.Error?.Fix)); return; }
        Refresh();
        SelectDocById(WorkbenchViewParser.DocumentId(response) ?? "");
        SetStatus(UxText.Get("UxCode_Workbench_SampleImported"));
    }

    private void OnRefresh(object sender, RoutedEventArgs e) => Refresh();

    private void OnRepair(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) { SetStatus(_svc.Error ?? UxText.Get("UxCode_Workbench_CoreNotLoaded")); return; }
        var response = _svc.IadeWorkspace.Require().Repair();
        if (!response.Ok) { SetStatus(UxText.Get("UxCode_Workbench_RepairFailed") + UxText.ErrorStatus(response.Error?.Code, response.Error?.Message, response.Error?.Fix)); return; }
        var repair = WorkbenchViewParser.Repair(response);
        Refresh();
        SetStatus(UxText.Format("UxCode_Workbench_RepairSummary", repair.RebuiltBlocks, repair.MissingObjects, repair.OrphanAnnotations));
    }

    private void OnClearSearch(object sender, RoutedEventArgs e)
    {
        SearchBox.Text = "";
        _lastSearch = "";
        _searchOffset = 0;
        _searchTotal = 0;
        _hits.Clear();
        HitsList.Items.Clear();
        SetStatus(UxText.Get("UxCode_Workbench_SearchCleared"));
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
        if (!RememberSearch(query)) return;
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
        if (SearchHistoryBox.SelectedItem is not string query) { SetStatus(UxText.Get("UxCode_Workbench_SelectSearchHistory")); return; }
        _searchHistory.Remove(query);
        RefreshSearchHistory();
        if (!PersistSearchHistory()) return;
        SetStatus(UxText.Get("UxCode_Workbench_HistoryDeleted") + query);
    }

    private void OnClearSearchHistory(object sender, RoutedEventArgs e)
    {
        _searchHistory.Clear();
        RefreshSearchHistory();
        if (!WorkbenchPersistence.TryDeleteSearchHistory(HomePaths.DataHome(), out var clearError))
        {
            SetStatus(UxText.Format("UxCode_ReferenceImpact_SaveFailedFormat", clearError));
            return;
        }
        SetStatus(UxText.Get("UxCode_Workbench_SearchHistoryCleared"));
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
            _searchHistory.AddRange(WorkbenchJsonBoundary.ParseSearchHistory(File.ReadAllText(SearchHistoryPath)));
            RefreshSearchHistory();
        }
        catch (Exception ex)
        {
            StartupDiag.WriteCrash(ex, "workbench_search_history_load");
            SetStatus(UxText.Format("UxCode_ReferenceImpact_SaveFailedFormat", ex.Message));
        }
    }

    private bool RememberSearch(string query)
    {
        _searchHistory.RemoveAll(q => q == query);
        _searchHistory.Insert(0, query);
        if (_searchHistory.Count > 20) _searchHistory.RemoveRange(20, _searchHistory.Count - 20);
        RefreshSearchHistory();
        return PersistSearchHistory();
    }

    private bool PersistSearchHistory()
    {
        if (WorkbenchPersistence.TryWriteSearchHistory(HomePaths.DataHome(), _searchHistory, out var error)) return true;
        SetStatus(UxText.Format("UxCode_ReferenceImpact_SaveFailedFormat", error));
        return false;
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
        if (!response.Ok) { SetStatus(UxText.ErrorStatus(response.Error?.Code, response.Error?.Message, response.Error?.Fix)); return; }
        var n = 0;
        var page = WorkbenchViewParser.Search(response);
        foreach (var hit in page.Hits)
        {
            n++;
            _hits.Add(hit);
            HitsList.Items.Add(HitView(hit.Name ?? "?", hit.Text ?? "", _lastSearch));
        }
        _searchTotal = page.Total ?? n;
        if (_searchTotal == 0) SetStatus(UxText.Get("UxCode_Workbench_NoHits"));
        else if (_searchOffset + n < _searchTotal) SetStatus(UxText.Format("UxCode_Workbench_HitsRangeMore", _searchOffset + 1, _searchOffset + n, _searchTotal));
        else SetStatus(UxText.Format("UxCode_Workbench_HitsRangeLast", _searchOffset + 1, _searchOffset + n, _searchTotal));
    }

    private Microsoft.UI.Xaml.Controls.RichTextBlock HitView(string name, string text, string query)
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
                    Foreground = new Microsoft.UI.Xaml.Media.SolidColorBrush(ToColor(AccessibleCodePalette.Highlight(_layout.DarkTheme)))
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
        var doc = hit.DocumentId;
        var block = hit.BlockId;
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
                SetStatus(UxText.Format("UxCode_Workbench_HitPosition", HitsList.SelectedIndex + 1, _hits.Count, _lastSearch, at));
            }
        }
    }

    private void SelectBlockById(string id)
    {
        var index = _blocks.FindIndex(b => b.Id == id);
        if (index >= 0) BlockList.SelectedIndex = index;
    }

    private void OnPagingSample(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) { SetStatus(_svc.Error ?? UxText.Get("UxCode_Workbench_CoreNotLoaded")); return; }
        var sb = new System.Text.StringBuilder();
        sb.AppendLine(UxText.Get("UxCode_Workbench_PagingSampleHeading"));
        sb.AppendLine();
        for (var i = 1; i <= 60; i++)
        {
            sb.AppendLine(UxText.Format("UxCode_Workbench_PagingSampleBody", i));
            sb.AppendLine();
        }
        var response = _svc.IadeWorkspace.Require().ImportText("iade-paging-sample.md", sb.ToString());
        if (!response.Ok) { SetStatus(UxText.ErrorStatus(response.Error?.Code, response.Error?.Message, response.Error?.Fix)); return; }
        Refresh();
        SelectDocById(WorkbenchViewParser.DocumentId(response) ?? "");
        SetStatus(UxText.Get("UxCode_Workbench_PagingSampleImported"));
    }

    private void OnExportAssetDefault(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) { SetStatus(_svc.Error ?? UxText.Get("UxCode_Workbench_CoreNotLoaded")); return; }
        var doc = SelectedDocId;
        if (doc is null) { SetStatus(UxText.Get("UxCode_Workbench_SelectDocumentFirst")); return; }
        var outDir = Path.Combine(HomePaths.DataHome(), "assets", DateTime.Now.ToString("yyyyMMdd-HHmmss"));
        Directory.CreateDirectory(outDir);
        var block = SelectedBlockId;
        var response = _svc.IadeWorkspace.Require().CreateAsset(doc, outDir, block is null ? null : new[] { block });
        if (!response.Ok) { SetStatus(UxText.Get("UxCode_Workbench_AssetExportFailed") + UxText.ErrorStatus(response.Error?.Code, response.Error?.Message, response.Error?.Fix)); return; }
        var asset = WorkbenchViewParser.Asset(response);
        var manifest = asset.Path ?? asset.ManifestPath ?? outDir;
        _lastAssetManifest = manifest;
        if (!WorkbenchPersistence.TryWriteLastAsset(HomePaths.DataHome(), manifest, out var lastAssetError))
        {
            SetStatus(UxText.Get("UxCode_Workbench_AssetExportFailed") + lastAssetError);
            return;
        }
        _artifacts.RemoveAll(a => a.Id == "asset-export");
        if (File.Exists(manifest))
        {
            var digest = Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(manifest))).ToLowerInvariant();
            _artifacts.Add(new WorkbenchArtifact("asset-export", "artifact", "asset manifest", digest, manifest));
            RefreshFormalModule();
        }
        SetStatus(UxText.Get("UxCode_Workbench_AssetExported") + manifest);
    }

    private void OnVerifyAsset(object sender, RoutedEventArgs e)
    {
        if (string.IsNullOrWhiteSpace(_lastAssetManifest) || !File.Exists(_lastAssetManifest))
        {
            SetStatus(UxText.Get("UxCode_Workbench_AssetExportFirst"));
            return;
        }
        var response = _svc.IadeWorkspace.Require().VerifyAsset(_lastAssetManifest);
        SetStatus(response.Ok
            ? UxText.Get("UxCode_Workbench_AssetVerified") + (WorkbenchViewParser.Asset(response).Id ?? _lastAssetManifest)
            : UxText.Get("UxCode_Workbench_AssetVerifyFailed") + UxText.ErrorStatus(response.Error?.Code, response.Error?.Message, response.Error?.Fix));
    }

    private void OnThreeSourceDemo(object sender, RoutedEventArgs e)
    {
        try
        {
        if (!_svc.Ensure()) { SetStatus(_svc.Error ?? UxText.Get("UxCode_Workbench_CoreNotLoaded")); return; }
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
            if (!response.Ok) { SetStatus(UxText.Get("UxCode_Workbench_ThreeSourceImportFailed") + UxText.ErrorStatus(response.Error?.Code, response.Error?.Message, response.Error?.Fix)); return; }
            var docId = WorkbenchViewParser.DocumentId(response);
            if (string.IsNullOrWhiteSpace(docId)) continue;
            imported.Add(docId);
            firstDoc ??= docId;
            var opened = _svc.IadeWorkspace.Require().Open(docId);
            var block = WorkbenchViewParser.FirstBlockId(opened);
            if (block is null) continue;
            _svc.IadeWorkspace.Require().Annotate(docId, block, "Q3 revenue evidence");
            _svc.IadeWorkspace.Require().ClaimCreate(docId, block, "Q3 revenue evidence", new[] { block });
        }
        DispatcherQueue.TryEnqueue(() =>
        {
            Refresh();
            if (firstDoc is not null) SelectDocById(firstDoc);
            SetStatus(UxText.Format("UxCode_Workbench_ThreeSourceSummary", imported.Count));
        });
        }
        catch (Exception ex)
        {
            try
            {
                SafeLog.Append(Path.Combine(HomePaths.DataHome(), "workbench-error.log"), DateTimeOffset.Now + " " + ex);
            }
            catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
            SetStatus(UxText.Get("UxCode_Workbench_ThreeSourceDemoError") + ex.Message);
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
        if (!_svc.Ensure()) { SetStatus(_svc.Error ?? UxText.Get("UxCode_Workbench_CoreNotLoaded")); return; }
        var response = _svc.IadeWorkspace.Require().List();
        if (!response.Ok) { SetStatus(UxText.ErrorStatus(response.Error?.Code, response.Error?.Message, response.Error?.Fix)); return; }
        _documents.Clear();
        DocList.Items.Clear();
        foreach (var doc in WorkbenchViewParser.Documents(response))
        {
            _documents.Add(doc);
            DocList.Items.Add((doc.Name ?? "document") + " · " + (doc.Id ?? ""));
        }
        if (DocList.Items.Count > 0 && DocList.SelectedIndex < 0) DocList.SelectedIndex = 0;
        var stats = _svc.IadeWorkspace.Require().Stats();
        if (stats.Ok)
        {
            var statsView = WorkbenchViewParser.Stats(stats);
            SetStatus(UxText.Format("UxCode_Workbench_Status_DocumentStats", statsView.Documents ?? _documents.Count, statsView.Blocks ?? 0, statsView.Annotations ?? 0));
        }
        else
            SetStatus(UxText.Format("UxCode_Workbench_Status_DocumentCount", _documents.Count));
    }

    private void SelectDocById(string id)
    {
        var index = _documents.FindIndex(d => d.Id == id);
        if (index >= 0) DocList.SelectedIndex = index;
    }

    private void OnDocSelected(object sender, SelectionChangedEventArgs e)
    {
        var id = SelectedDocId;
        if (id is null) return;
        var response = _svc.IadeWorkspace.Require().Open(id);
        if (!response.Ok) { SetStatus(UxText.ErrorStatus(response.Error?.Code, response.Error?.Message, response.Error?.Fix)); return; }
        var opened = WorkbenchViewParser.Open(response) ?? WorkbenchDocumentOpenView.Empty;
        _openedDocumentRevision = AgentProgress.DocumentRevision(opened);
        _blocks.Clear();
        BlockList.Items.Clear();
        ClaimEvidenceList.Items.Clear();
        foreach (var block in opened.Blocks)
        {
            _blocks.Add(block);
            var text = block.Text ?? "";
            BlockList.Items.Add("[" + (block.Kind ?? "?") + "] " + (text.Length > 120 ? text[..120] + "…" : text));
            ClaimEvidenceList.Items.Add((block.Id ?? "?") + " · " + (text.Length > 60 ? text[..60] + "…" : text));
        }
        _claims.Clear();
        ClaimList.Items.Clear();
        var claims = _svc.IadeWorkspace.Require().ClaimList(id);
        if (claims.Ok)
        {
            foreach (var claim in WorkbenchViewParser.Claims(claims))
            {
                _claims.Add(claim);
                ClaimList.Items.Add((claim.Status ?? "candidate") + " · " + (claim.Text ?? ""));
            }
        }
        _annotations.Clear();
        AnnotationList.Items.Clear();
        foreach (var annotation in opened.Annotations)
        {
            _annotations.Add(annotation);
            AnnotationList.Items.Add((annotation.ReviewStatus ?? "candidate") + " · " + (annotation.Text ?? ""));
        }
        DocTitleText.Text = opened.DocumentName ?? id;
        ModuleTitle.Text = UxText.Get("UxCode_Workbench_StructureModuleTitle");
        ModuleMeta.Text = UxText.Format("UxCode_Workbench_ModuleMeta", _blocks.Count, _annotations.Count);
        if (BlockList.Items.Count > 0) BlockList.SelectedIndex = 0;
        RefreshFormalModule();
        SetStatus(UxText.Format("UxCode_Workbench_DocumentOpened", _blocks.Count, _annotations.Count));
        SaveSession();
    }

    private void RefreshFormalModule()
    {
        if (!_svc.Ensure()) return;
        try
        {
            if (_module.IsEmpty)
                _module = WorkbenchJsonBoundary.ParseModule(SampleModuleJson) ?? WorkbenchModule.Empty;
            var response = _svc.IadeWorkspace.Require().WorkbenchGraph(
                new[] { WorkbenchJsonBoundary.ModuleObject(_module) },
                EvidenceViewToggle.IsOn,
                WorkbenchJsonBoundary.ArtifactObjects(_artifacts));
            if (!response.Ok)
            {
                FormalModuleMeta.Text = UxText.Get("UxCode_Workbench_FormalGraphFailed") + (response.Error?.Code ?? "unknown");
                return;
            }
            var graph = WorkbenchViewParser.Graph(response);
            var nodeCount = graph.NodeCount;
            var annotationCount = graph.Nodes.Count(n => n.Type == "annotation");
            var claimCount = graph.Nodes.Count(n => n.Type == "claim");
            var moduleId = _module.Id ?? "mod-brief";
            var moduleTitle = _module.Title ?? UxText.Get("UxCode_Workbench_BriefTitle");
            FormalModuleTitle.Text = moduleTitle;
            FormalCardTitle.Text = FormalBracketTitle.Text = FormalStackTitle.Text = moduleTitle;
            FormalModuleMeta.Text = UxText.Format("UxCode_Workbench_FormalMeta", moduleId, nodeCount, annotationCount, claimCount);
            FormalCardMeta.Text = FormalBracketMeta.Text = FormalStackMeta.Text = FormalModuleMeta.Text;
            FormalCardStatus.Text = claimCount > 0 ? "verified · " + claimCount : "candidate";
            FillAdeNodes(graph);
        }
        catch (Exception ex)
        {
            FormalModuleMeta.Text = UxText.Get("UxCode_Workbench_FormalGraphError") + ex.Message;
        }
    }

    private void OnBlockSelected(object sender, SelectionChangedEventArgs e)
    {
        if (BlockList.SelectedIndex < 0 || BlockList.SelectedIndex >= _blocks.Count) return;
        BlockText.Text = _blocks[BlockList.SelectedIndex].Text ?? "";
        BlockMetaText.Text = SelectedBlockId ?? "";
    }

    private void OnSaveBlock(object sender, RoutedEventArgs e)
    {
        var doc = SelectedDocId;
        var block = SelectedBlockId;
        if (doc is null || block is null) { SetStatus(UxText.Get("UxCode_Workbench_SelectDocumentAndBlock")); return; }
        ShellActivity.ReportSaving();
        var response = _svc.IadeWorkspace.Require().UpdateBlock(doc, block, BlockText.Text);
        SetStatus(response.Ok ? UxText.Get("UxCode_Workbench_BlockSaved") : (UxText.ErrorStatus(response.Error?.Code, response.Error?.Message, response.Error?.Fix)));
        if (response.Ok)
        {
            ShellActivity.ReportSaved(block);
            _svc.Workbench?.InvalidateOutput();
            OnDocSelected(this, null!);
        }
        else
        {
            ShellActivity.ReportSaveFailed(response.Error?.Code ?? "");
        }
    }

    private void OnAnnotate(object sender, RoutedEventArgs e)
    {
        var doc = SelectedDocId;
        var block = SelectedBlockId;
        if (doc is null || block is null || string.IsNullOrWhiteSpace(AnnotationBox.Text)) { SetStatus(UxText.Get("UxCode_Workbench_SelectBlockAndAnnotation")); return; }
        var response = _svc.IadeWorkspace.Require().Annotate(doc, block, AnnotationBox.Text.Trim());
        SetStatus(response.Ok ? UxText.Get("UxCode_Workbench_AnnotationSaved") : (UxText.ErrorStatus(response.Error?.Code, response.Error?.Message, response.Error?.Fix)));
        if (response.Ok)
        {
            AnnotationBox.Text = "";
            OnDocSelected(this, null!);
        }
    }

    private void OnAnnotationSelected(object sender, SelectionChangedEventArgs e)
    {
        if (AnnotationList.SelectedIndex < 0 || AnnotationList.SelectedIndex >= _annotations.Count) return;
        AnnotationBox.Text = _annotations[AnnotationList.SelectedIndex].Text ?? "";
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
                var parsed = WorkbenchJsonBoundary.ParseModule(File.ReadAllText(file.Path));
                if (parsed is null || parsed.Schema != "nf-module/1")
                {
                    SetStatus(UxText.Get("UxCode_Workbench_ModuleFileNotSchema"));
                    return;
                }
                _module = parsed;
                RefreshFormalModule();
                SetStatus(UxText.Get("UxCode_Workbench_ModuleLoaded") + (parsed.Title ?? file.Name));
            }
            catch (Exception ex)
            {
                SetStatus(UxText.Get("UxCode_Workbench_ModuleParseFailed") + ex.Message);
            }
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnLoadModule"); }
    }

    private async void OnEditFormalModule(object sender, RoutedEventArgs e)
    {
        try
        {
            if (_module.IsEmpty) RefreshFormalModule();
            var box = new TextBox
            {
                AcceptsReturn = true, TextWrapping = TextWrapping.Wrap, MinHeight = 260,
                Text = WorkbenchJsonBoundary.ModuleIndented(_module)
            };
            Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(box, UxText.Get("UxCode_Workbench_EditFormalModule"));
            var panel = new StackPanel { Spacing = 8 };
            panel.Children.Add(new TextBlock
            {
                Text = UxText.Get("UxCode_Workbench_EditFormalModuleHint"),
                TextWrapping = TextWrapping.Wrap
            });
            panel.Children.Add(box);
            var dialog = new ContentDialog
            {
                Title = UxText.Get("UxCode_Workbench_EditFormalModule"), Content = panel,
                PrimaryButtonText = UxText.Get("UxCode_Workbench_Save"), CloseButtonText = UxText.Get("UxCode_Workbench_Cancel"), XamlRoot = XamlRoot
            };
            if (await dialog.ShowAsync() != ContentDialogResult.Primary) return;
            try
            {
                var parsed = WorkbenchJsonBoundary.ParseModule(box.Text);
                if (parsed is null || parsed.Schema != "nf-module/1")
                { SetStatus(UxText.Get("UxCode_Workbench_ModuleSchemaRequired")); return; }
                var mid = parsed.Id ?? "";
                if (mid.Length == 0 || !mid.All(c => char.IsLetterOrDigit(c) || c is '-' or '_' or '.'))
                { SetStatus(UxText.Get("UxCode_Workbench_ModuleIdInvalid")); return; }
                var dir = Path.Combine(HomePaths.DataHome(), "iade", "modules");
                Directory.CreateDirectory(dir);
                var path = Path.Combine(dir, mid + ".json");
                AtomicFile.WriteAllText(path, WorkbenchJsonBoundary.ModuleIndented(parsed));
                _module = parsed;
                RefreshFormalModule();
                SetStatus(UxText.Get("UxCode_Workbench_FormalModuleSaved") + path);
            }
            catch (Exception ex)
            {
                SetStatus(UxText.Get("UxCode_Workbench_ModuleSaveFailed") + ex.Message);
            }
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnEditFormalModule"); }
    }

    private async void OnDragFormalToAgent(object sender, RoutedEventArgs e)
    {
        try
        {
            SetStatus(UxText.Get("UxCode_Workbench_FormalModuleSelected"));
            await HandModuleToAgentAsync(CurrentAgentModuleId());
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnDragFormalToAgent"); }
    }

    private async void OnEditModule(object sender, RoutedEventArgs e)
    {
        try
        {
            var doc = SelectedDocId;
            AdeGraphNode? node = (AdeGraphList.SelectedIndex >= 0 && AdeGraphList.SelectedIndex < _adeView.Count)
                ? _adeView[AdeGraphList.SelectedIndex] : null;
            if (doc is not null && node is { Type: "module" } && node.Ref.Length > 0 &&
                _blocks.Any(b => b.Id == node.Ref))
            {
                var block = _blocks.First(b => b.Id == node.Ref);
                var box = new TextBox { AcceptsReturn = true, TextWrapping = TextWrapping.Wrap, MinHeight = 120, Text = block.Text ?? "" };
                Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(box, UxText.Get("UxCode_Workbench_EditStructureModule"));
                var panel = new StackPanel { Spacing = 8 };
                panel.Children.Add(new TextBlock { Text = UxText.Get("UxCode_Workbench_EditStructureModuleHint"), TextWrapping = TextWrapping.Wrap });
                panel.Children.Add(box);
                var dialog = new ContentDialog
                {
                    Title = UxText.Get("UxCode_Workbench_EditStructureModule"), Content = panel,
                    PrimaryButtonText = UxText.Get("UxCode_Workbench_Save"), CloseButtonText = UxText.Get("UxCode_Workbench_Cancel"), XamlRoot = XamlRoot
                };
                if (await dialog.ShowAsync() != ContentDialogResult.Primary) return;
                var response = _svc.IadeWorkspace.Require().UpdateBlock(doc, node.Ref, box.Text);
                SetStatus(response.Ok ? UxText.Get("UxCode_Workbench_ModuleTitleBlockSaved") : (UxText.Get("UxCode_Workbench_ModuleSaveFailed") + UxText.ErrorStatus(response.Error?.Code, response.Error?.Message, response.Error?.Fix)));
                if (response.Ok) OnDocSelected(this, null!);
                return;
            }
            BlockText.Focus(FocusState.Programmatic);
            SetStatus(UxText.Get("UxCode_Workbench_StructureModuleHint"));
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnEditModule"); }
    }

    private async void OnDragToAgent(object sender, RoutedEventArgs e)
    {
        try
        {
            SetStatus(UxText.Get("UxCode_Workbench_StructureModuleSelected"));
            await HandModuleToAgentAsync(CurrentAgentModuleId());
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnDragToAgent"); }
    }

    private void OnEvidenceToggled(object sender, RoutedEventArgs e)
    {
        // This switch changes what the next assembly includes; it does not control viewing.
        if (_initialized) _svc.Workbench?.InvalidateOutput();
        var on = EvidenceToggle.IsOn;
        SetStatus(on ? UxText.Get("UxCode_Workbench_EvidenceOn") : UxText.Get("UxCode_Workbench_EvidenceOff"));
    }

    private void OnEvidenceViewToggled(object sender, RoutedEventArgs e)
    {
        // View-only: never invalidates the assembly output.
        var on = EvidenceViewToggle.IsOn;
        if (!on) ClaimPreview.Visibility = Visibility.Collapsed; else RenderClaimPreview();
        RefreshFormalModule();
    }

    private void OnClaimCreate(object sender, RoutedEventArgs e)
    {
        var doc = SelectedDocId;
        var block = SelectedBlockId;
        if (doc is null || block is null) { SetStatus(UxText.Get("UxCode_Workbench_SelectDocumentAndBlock")); return; }
        var selected = BlockText.SelectionLength > 0 ? BlockText.SelectedText.Trim() : "";
        var text = !string.IsNullOrWhiteSpace(selected)
            ? selected
            : string.IsNullOrWhiteSpace(AnnotationBox.Text) ? BlockText.Text.Trim() : AnnotationBox.Text.Trim();
        if (string.IsNullOrWhiteSpace(text)) { SetStatus(UxText.Get("UxCode_Workbench_ClaimTextEmpty")); return; }
        var chosen = ClaimEvidenceList.SelectedItems.OfType<string>()
            .Select(item => item.Split(" · ")[0])
            .Where(id => id.Length > 0)
            .ToArray();
        var refs = ClaimEvidenceBox.Text.Split(new[] { ',', ';', ' ' }, StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries);
        var evidence = chosen.Length > 0 ? chosen : refs.Length > 0 ? refs : new[] { block };
        var response = _svc.IadeWorkspace.Require().ClaimCreate(doc, block, text, evidence);
        SetStatus(response.Ok
            ? (selected.Length > 0 ? UxText.Format("UxCode_Workbench_ClaimCreatedSelected", selected.Length) : UxText.Get("UxCode_Workbench_ClaimCreated"))
            : (UxText.ErrorStatus(response.Error?.Code, response.Error?.Message, response.Error?.Fix)));
        if (response.Ok) OnDocSelected(this, null!);
    }

    private void OnClaimSelected(object sender, SelectionChangedEventArgs e)
    {
        if (ClaimList.SelectedIndex < 0 || ClaimList.SelectedIndex >= _claims.Count) return;
        AnnotationBox.Text = _claims[ClaimList.SelectedIndex].Text ?? "";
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
        var anchor = claim.Anchor;
        var text = BlockText.Text;
        if (anchor is null || anchor.Count != 2) { ClaimPreview.Visibility = Visibility.Collapsed; return; }
        var start = Math.Clamp(anchor.At(0) ?? 0, 0, text.Length);
        var end = Math.Clamp(anchor.At(1) ?? start, start, text.Length);
        var p = new Microsoft.UI.Xaml.Documents.Paragraph();
        p.Inlines.Add(new Microsoft.UI.Xaml.Documents.Run { Text = text[..start] });
        p.Inlines.Add(new Microsoft.UI.Xaml.Documents.Run
        {
            Text = text[start..end],
            FontWeight = Microsoft.UI.Text.FontWeights.Bold,
            Foreground = new Microsoft.UI.Xaml.Media.SolidColorBrush(ToColor(AccessibleCodePalette.Highlight(_layout.DarkTheme)))
        });
        p.Inlines.Add(new Microsoft.UI.Xaml.Documents.Run { Text = text[end..] });
        ClaimPreview.Blocks.Add(p);
        ClaimPreview.Visibility = Visibility.Visible;
    }

    private void OnSelectClaimText(object sender, RoutedEventArgs e)
    {
        if (ClaimList.SelectedIndex < 0 || ClaimList.SelectedIndex >= _claims.Count) { SetStatus(UxText.Get("UxCode_Workbench_SelectClaimFirst")); return; }
        var claim = _claims[ClaimList.SelectedIndex];
        var anchor = claim.Anchor;
        if (anchor is null || anchor.Count != 2) { SetStatus(UxText.Get("UxCode_Workbench_ClaimNoSpan")); return; }
        var start = Math.Clamp(anchor.At(0) ?? 0, 0, BlockText.Text.Length);
        var end = Math.Clamp(anchor.At(1) ?? start, start, BlockText.Text.Length);
        BlockText.Focus(FocusState.Programmatic);
        BlockText.SelectionStart = start;
        BlockText.SelectionLength = end - start;
        SetStatus(UxText.Format("UxCode_Workbench_ClaimTextSelected", end - start));
    }

    private void OnClaimAccept(object sender, RoutedEventArgs e) => ReviewClaim("supported");
    private void OnClaimReject(object sender, RoutedEventArgs e) => ReviewClaim("rejected");

    private void ReviewClaim(string status)
    {
        if (ClaimList.SelectedIndex < 0 || ClaimList.SelectedIndex >= _claims.Count) { SetStatus(UxText.Get("UxCode_Workbench_SelectClaimFirst")); return; }
        var id = _claims[ClaimList.SelectedIndex].Id;
        if (id is null) return;
        var response = _svc.IadeWorkspace.Require().ClaimUpdate(id, status);
        SetStatus(response.Ok ? UxText.Get("UxCode_Workbench_ClaimUpdated") + status : (UxText.ErrorStatus(response.Error?.Code, response.Error?.Message, response.Error?.Fix)));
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
            ? UxText.Get("UxCode_Workbench_PolicyDisclaimerFallback")
            : UxText.Get("UxCode_Workbench_PolicyResolved") + resolved.Summary;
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
        SetStatus(UxText.Get("UxCode_Workbench_FloatPanelClosed"));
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
        RefreshHistory();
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
                Title = UxText.Get("UxCode_Workbench_WorkbenchShortcutsTitle"),
                Content = string.Join(Environment.NewLine, new[]
                {
                    UxText.Get("UxCode_Workbench_ShortcutSaveBlock"), UxText.Get("UxCode_Workbench_ShortcutAssemble"), UxText.Get("UxCode_Workbench_ShortcutExport"), UxText.Get("UxCode_Workbench_ShortcutSearch"),
                    UxText.Get("UxCode_Workbench_ShortcutNextHit"), UxText.Get("UxCode_Workbench_ShortcutRefresh"), UxText.Get("UxCode_Workbench_ShortcutCloseFloat"),
                    UxText.Get("UxCode_Workbench_ShortcutAdeTask"), UxText.Get("UxCode_Workbench_ShortcutAdeApply"), UxText.Get("UxCode_Workbench_ShortcutAdeRollback")
                }),
                CloseButtonText = UxText.Get("UxCode_Workbench_Close"),
                XamlRoot = (App.MainWindow?.Content as FrameworkElement)?.XamlRoot
            };
            await dialog.ShowAsync();
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnShortcuts"); }
    }

    private void OnCommand(object sender, RoutedEventArgs e)
    {
        SetStatus(UxText.Get("UxCode_Workbench_CommandPaletteEntry"));
    }
}
