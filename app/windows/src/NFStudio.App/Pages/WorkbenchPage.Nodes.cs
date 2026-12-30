using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.Workbench;

namespace NFStudio.App.Pages;

public sealed partial class WorkbenchPage
{
    private string? _selectedNodeId, _graphDocument;
    private bool _nodeFiltering;
    private int _nodePane = 1;
    private sealed record NodeView(string? Id, string? Scope, int Filter, string Search, double Left, double Top,
        float Zoom, bool Fit, int Pane, string? FocusId, string LinkQuery, int LinkLimit, double InspectorOffset);
    private readonly Stack<NodeView> _nodeBack = new();
    private readonly Stack<NodeView> _focusedBack = new();
    private Stack<NodeView> NodeHistory => _beforeFocus != null ? _focusedBack : _nodeBack;
    private bool HasNodeHistory => NodeHistory.Count != 0 || _beforeFocus != null;
    private string _appliedLinkQuery = "";
    private readonly Dictionary<string, int> _blockOrder = new();
    private NodeView? _beforeFocus;
    private string? _focusedNode;
    private Microsoft.UI.Dispatching.DispatcherQueueTimer? _nodeSearchDelay;
    private int _nodeLinkLimit = 12;
    private int _viewSerial;
    private string _appliedNodeSearch = "";
    private string NodeCaption(AdeGraphNode node) => _blockOrder.TryGetValue(node.NodeId, out var number)
        ? UxText.Format("UxCode_Workbench_NodeCardIndex", number) : NodeTypeLabel(node);
    private readonly Dictionary<string, AdeGraphNode> _nodeById = new();
    private readonly Dictionary<string, List<WorkbenchGraphEdgeView>> _links = new();
    private AdeGraphNode? SelectedNode => AdeGraphList.SelectedIndex is var i && i >= 0 && i < _adeView.Count ? _adeView[i] : null;

    private void OnFloatCenter(object sender, RoutedEventArgs e)
    {
        if (_floatCenterWindow is not null) { _floatCenterWindow.Activate(); return; }
        if (_body is not { } origin) { SetStatus(UxText.Get("UxCode_Workbench_SelectDocumentAndBlock")); return; }
        var title = DocTitleText.Text + " / " + UxText.Format("UxCode_Workbench_NodeLocation", BlockList.SelectedIndex + 1);
        var baseline = BlockText.Text;
        var status = new TextBlock { TextWrapping = TextWrapping.Wrap, FontSize = 12 };
        var editor = new TextBox
        {
            Text = BlockText.Text,
            AcceptsReturn = true,
            TextWrapping = TextWrapping.Wrap,
            MinHeight = 320
        };
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(editor, UxText.Get("UxCode_Workbench_FloatCanvasTitle"));
        AutomationProperties.SetAutomationId(editor, "FloatingBody");
        AutomationProperties.SetHelpText(editor, title + UxText.Get("UxCode_Workbench_CanvasCurrentBlock") + origin.Block);
        var sync = new Button { Content = UxText.Get("UxCode_Workbench_SyncBackToEditor") + " · " + title };
        AutomationProperties.SetName(sync, (string)sync.Content);
        AutomationProperties.SetAutomationId(sync, "FloatingSync");
        bool Sync()
        {
            if (!TrySyncFloating(origin, title, baseline, editor, status)) return false;
            baseline = BlockText.Text;
            return true;
        }
        sync.Click += (_, _) => Sync();
        var panel = new StackPanel { Spacing = 8, Padding = new Thickness(16) };
        panel.Children.Add(new TextBlock { Text = UxText.Get("UxCode_Workbench_FloatCanvasTitle"), FontSize = 16, FontWeight = Microsoft.UI.Text.FontWeights.SemiBold });
        panel.Children.Add(status);
        panel.Children.Add(editor);
        panel.Children.Add(sync);
        var window = new Window { Title = title + " · " + UxText.Get("UxCode_Workbench_FloatCanvasWindowTitle"), Content = new ScrollViewer { Content = panel } };
        status.Text = title;
        GuardFloatingDraft(window, editor, () => baseline, Sync);
        CenterLane.Visibility = Visibility.Collapsed;
        LaneGrid.ColumnDefinitions[2].Width = new GridLength(0);
        _floatCenterHidden = true;
        window.Closed += (_, _) =>
        {
            _floatCenterWindow = null;
            if (_floatCenterHidden) { CenterLane.Visibility = Visibility.Visible; LaneGrid.ColumnDefinitions[2].Width = new GridLength(1, GridUnitType.Star); _floatCenterHidden = false; }
        };
        _floatCenterWindow = window;
        MainWindow.BindFloatingWindow(window);
        window.Activate();
        editor.Select(BlockText.SelectionStart, BlockText.SelectionLength);
        SetStatus(UxText.Get("UxCode_Workbench_FloatCanvasStatus"));
    }

    private bool TrySyncFloating(BlockDraft origin, string title, string baseline, TextBox editor, TextBlock status)
    {
        try
        {
            if (SelectedDocId != origin.Document || SelectedBlockId != origin.Block ||
                _body?.Document != origin.Document || _body.Block != origin.Block)
            {
                status.Text = title + Environment.NewLine + UxText.Get("UxCode_Workbench_NodeFloatTarget");
                return false;
            }
            var saved = ReadBlock(origin.Document, origin.Block);
            if (_body.Before != origin.Before || BlockText.Text != baseline || saved != origin.Before)
            {
                var current = BlockText.Text != baseline ? BlockText.Text : saved;
                status.Text = title + Environment.NewLine + UxText.Get("UxCode_Workbench_NodeConflict")
                    + (current == null ? "" : Environment.NewLine + UxText.Get("UxCode_Workbench_NodeFloatCompare")
                        + Environment.NewLine + WorkbenchCodeOps.DiffLines(current.ReplaceLineEndings(), editor.Text.ReplaceLineEndings()));
                return false;
            }
            BlockText.Text = editor.Text;
            BlockText.Select(editor.SelectionStart, editor.SelectionLength);
            status.Text = title + Environment.NewLine + UxText.Get("UxCode_Workbench_FloatEditorSynced");
            SetStatus(UxText.Get("UxCode_Workbench_FloatEditorSynced"));
            return true;
        }
        catch (Exception ex) { status.Text = title + Environment.NewLine + ex.Message; return false; }
    }

    private static void GuardFloatingDraft(Window window, TextBox editor, Func<string> baseline, Func<bool> sync)
    {
        bool discard = false, asking = false;
        window.AppWindow.Closing += (sender, args) =>
        {
            if (discard || editor.Text == baseline()) return;
            args.Cancel = true;
            if (asking) return;
            asking = true;
            _ = ConfirmCloseAsync();
        };

        async Task ConfirmCloseAsync()
        {
            try
            {
                var dialog = new ContentDialog { XamlRoot = editor.XamlRoot, Title = UxText.Get("UxCode_Workbench_NodeUnsynced"),
                    PrimaryButtonText = UxText.Get("UxCode_Workbench_NodeSyncClose"),
                    SecondaryButtonText = UxText.Get("UxCode_Workbench_NodeConfirm"), CloseButtonText = UxText.Get("UxCode_Workbench_Cancel"),
                    DefaultButton = ContentDialogButton.Close };
                var result = await dialog.ShowAsync();
                if (result == ContentDialogResult.None || (result == ContentDialogResult.Primary && !sync())) return;
                discard = true;
                window.Close();
            }
            catch (Exception ex) { App.ReportUiException(ex, "ConfirmCloseAsync"); }
            finally { asking = false; }
        }
    }

    private string NodeTypeLabel(AdeGraphNode node) => node.Type switch
    {
        "workspace" => UxText.Get("UxCode_Workbench_NodeWorkspace"),
        "artifact" when _documents.Any(d => d.Id == node.Ref) => UxText.Get("UxCode_Workbench_NodeDocument"),
        "artifact" => UxText.Get("UxCode_Workbench_NodeArtifact"),
        "block" => UxText.Get("UxCode_Workbench_NodeBlock"),
        "module" => UxText.Get("UxCode_Workbench_NodeModule"),
        "code" => UxText.Get("UxCode_Workbench_NodeCode"),
        "dataset" => UxText.Get("UxCode_Workbench_NodeData"),
        "table" => UxText.Get("UxCode_Workbench_NodeTable"),
        "claim" => UxText.Get("UxCode_Workbench_NodeClaim"),
        "annotation" => UxText.Get("UxCode_Workbench_NodeNote"),
        "asset" => UxText.Get("UxCode_Workbench_NodeAsset"),
        _ => node.Type,
    };

    private void InitializeNodeWorkspace()
    {
        NodeOpen.Content = UxText.Get("UxCode_Workbench_NodeOpen");
        NodeFocus.Content = UxText.Get("UxCode_Workbench_NodeFocus");
        NodeLocate.Content = UxText.Get("UxCode_Workbench_NodeLocate");
        ToolTipService.SetToolTip(NodeFocus, UxText.Get("UxCode_Workbench_NodeFocusHelp"));
        NodeLinkSearch.PlaceholderText = UxText.Get("UxCode_Workbench_NodeLinkSearch");
        AutomationProperties.SetName(NodeLinkSearch, NodeLinkSearch.PlaceholderText);
        ToolTipService.SetToolTip(NodeSearch, UxText.Get("UxCode_Workbench_NodeFindHint"));
        _nodeSearchDelay = DispatcherQueue.CreateTimer();
        _nodeSearchDelay.Interval = TimeSpan.FromMilliseconds(120);
        _nodeSearchDelay.IsRepeating = false;
        _nodeSearchDelay.Tick += (_, _) => ApplyAdeFilter(true);
        AutomationProperties.SetHelpText(NodeOpen, UxText.Get("UxCode_Workbench_NodeOpenHelp"));
        NodeReturn.Content = UxText.Get("UxCode_Workbench_NodeReturn");
        NodeShowList.Content = UxText.Get("UxCode_Workbench_NodeShowList");
        NodeShowMap.Content = UxText.Get("UxCode_Workbench_NodeShowMap");
        NodeShowInfo.Content = UxText.Get("UxCode_Workbench_NodeShowInfo");
        AutomationProperties.SetHelpText(NodeShowList, UxText.Get("UxCode_Workbench_NodeShowListHelp"));
        AutomationProperties.SetHelpText(NodeShowMap, UxText.Get("UxCode_Workbench_NodeShowMapHelp"));
        AutomationProperties.SetHelpText(NodeShowInfo, UxText.Get("UxCode_Workbench_NodeShowInfoHelp"));
        NodeClear.Content = UxText.Get("UxCode_Workbench_NodeClear");
        NodePrevious.Content = UxText.Get("UxCode_Workbench_NodePrevious");
        NodeMove.Label = UxText.Get("UxCode_Workbench_NodeMove");
        AutomationProperties.SetName(NodeMove, NodeMove.Label);
        var nodeMoveHelp = UxText.Get("UxCode_Workbench_NodeMoveHelp");
        AutomationProperties.SetHelpText(NodeMove, nodeMoveHelp);
        ToolTipService.SetToolTip(NodeMove, nodeMoveHelp);
        NodeArrange.Label = UxText.Get("UxCode_Workbench_NodeArrange");
        AutomationProperties.SetName(NodeArrange, NodeArrange.Label);
        var nodeArrangeHelp = UxText.Get("UxCode_Workbench_NodeArrangeHelp");
        AutomationProperties.SetHelpText(NodeArrange, nodeArrangeHelp);
        ToolTipService.SetToolTip(NodeArrange, nodeArrangeHelp);
        NodeEdit.Content = UxText.Get("UxCode_Workbench_NodeEdit");
        NodeChanges.Content = UxText.Get("UxCode_Workbench_NodeChanges");
        NodeReload.Content = UxText.Get("UxCode_Workbench_NodeReload");
        NodeEndTask.Content = UxText.Get("UxCode_Workbench_NodeEndTask");
        NodeRemoveStep.Content = UxText.Get("UxCode_Workbench_NodeRemoveStep");
        NodeGoTarget.Content = UxText.Get("UxCode_Workbench_NodeGoTarget");
        NodeSideOpen.Content = UxText.Get("UxCode_Workbench_NodeOpen");
        NodeEmptyAction.Content = UxText.Get("UxCode_Workbench_NodeClear");
        NodeSearch.PlaceholderText = UxText.Get("UxCode_Workbench_NodeSearch");
        NodeHeading.Text = UxText.Get("UxCode_Workbench_NodeOpen");
        InitializeGroup();
        NodeLinkBack.Content = UxText.Get("UxCode_Workbench_NodeBackScope");
        NodeFit.Content = UxText.Get("UxCode_Workbench_NodeFit");
        NodePercent.Text = "100%";
        NodeMapLabel.Text = UxText.Get("UxCode_Workbench_NodeMapLabel");
        AutomationProperties.SetName(NodeOverviewNav, UxText.Get("UxCode_Workbench_NodeJump"));
        var jumpHelp = UxText.Get("UxCode_Workbench_NodeJumpHelp");
        AutomationProperties.SetHelpText(NodeOverviewNav, jumpHelp);
        ToolTipService.SetToolTip(NodeOverview, jumpHelp);
        AutomationProperties.SetName(NodeScale, UxText.Get("UxCode_Workbench_NodeScale"));
        AutomationProperties.SetName(NodeSearch, NodeSearch.PlaceholderText);
        AutomationProperties.SetName(NodePreview, UxText.Get("UxCode_Workbench_NodePreview"));
        NodeMoveHint.Text = UxText.Get("UxCode_Workbench_NodeCanvasKeyboardHint");
        BindNodeWorkspaceLifetime();
    }

    private void BindNodeWorkspaceLifetime()
    {
        // WinUI updates the map's ThemeResource even on unpackaged desktops where
        // AccessibilitySettings.HighContrastChanged registration is unavailable.
        NodeMapPane.RegisterPropertyChangedCallback(Panel.BackgroundProperty, OnNodePaletteChanged);
        Unloaded += (_, _) =>
        {
            _nodeSearchDelay?.Stop();
            CancelAdeMove();
        };
    }

    private void OnNodePaletteChanged(DependencyObject sender, DependencyProperty property)
    {
        DispatcherQueue.TryEnqueue(() =>
        {
            if (!IsLoaded) return;
            NodePaper.Visibility = _nodeAccessibility.HighContrast ? Visibility.Collapsed : Visibility.Visible;
            if (NodeWorkspace.Visibility != Visibility.Visible) return;
            CancelAdeMove();
            var focused = Microsoft.UI.Xaml.Input.FocusManager.GetFocusedElement(XamlRoot);
            var id = _adeButtonById.FirstOrDefault(pair => ReferenceEquals(pair.Value, focused)).Key;
            RenderAdeCanvas();
            if (id != null && _adeButtonById.TryGetValue(id, out var button)) button.Focus(FocusState.Programmatic);
        });
    }

    private void UpdateBodyAnchor()
    {
        if (NodeAnchor is null) return;
        ToolTipService.SetToolTip(NodeAnchor, string.IsNullOrWhiteSpace(ResultBox.Text)
            ? UxText.Get("UxCode_Workbench_NoAssemblyResult") : UxText.Get("UxCode_Workbench_HasAssemblyResult"));
        if (_body is not { } draft) { NodeAnchor.Text = UxText.Get("UxCode_Workbench_NotSelected"); return; }
        var key = (draft.Document, draft.Block);
        var dirty = draft.Text != draft.Before;
        if (dirty) _bodyDrafts[key] = draft;
        else _bodyDrafts.Remove(key);
        BlockMetaText.Text = draft.Block + " · " + (dirty ? UxText.Get("UxCode_Workbench_NodeDirty") : UxText.Get("UxCode_Workbench_NodeClean"));
        NodeAnchor.Text = DocTitleText.Text + " / " + UxText.Format("UxCode_Workbench_NodeLocation", BlockList.SelectedIndex + 1)
            + " · " + (dirty ? UxText.Get("UxCode_Workbench_NodeDirty") : UxText.Get("UxCode_Workbench_NodeClean"));
        AutomationProperties.SetName(NodeAnchor, NodeAnchor.Text);
    }

    private void OnToggleNodes(object sender, RoutedEventArgs e)
    {
        if (NodeWorkspace.Visibility == Visibility.Visible) { CloseNodeWorkspace(); return; }
        LaneGrid.Visibility = Visibility.Collapsed;
        NodeWorkspace.Visibility = Visibility.Visible;
        EditorToolbar.Visibility = Visibility.Collapsed;
        AdeStatus.Text = UxText.Get("UxCode_Workbench_NodeZoom");
        AutomationProperties.SetName(NodeOpen, (string)NodeOpen.Content);
        UpdateBodyAnchor();
        if (_adeNodes.Count == 0) RefreshFormalModule();
        ApplyAdeFilter();
        DispatcherQueue.TryEnqueue(() =>
        {
            LayoutNodes();
            if (NodeListPane.Visibility == Visibility.Visible) NodeSearch.Focus(FocusState.Programmatic);
            else NodeShowList.Focus(FocusState.Programmatic);
            RevealSelection();
        });
    }

    private void CloseNodeWorkspace()
    {
        _nodeSearchDelay?.Stop();
        CancelAdeMove();
        NodeWorkspace.Visibility = Visibility.Collapsed;
        LaneGrid.Visibility = Visibility.Visible;
        EditorToolbar.Visibility = Visibility.Visible;
        AutomationProperties.SetName(NodeOpen, (string)NodeOpen.Content);
        if (_floatCenterHidden) NodeOpen.Focus(FocusState.Programmatic);
        else BlockText.Focus(FocusState.Programmatic);
    }

    private bool _updatingScale, _updatingOverview, _fitNodes = true;

    private void OnOverviewSize(object sender, SizeChangedEventArgs e) => BuildOverview();

    private void BuildOverview()
    {
        if (NodeOverviewPlot == null) return;
        UpdateMapTools();
        if (NodeOverview.Visibility != Visibility.Visible) return;
        var width = NodeOverviewPlot.ActualWidth;
        var height = NodeOverviewPlot.ActualHeight;
        if (width < 8 || height < 16 || AdeGraphCanvas.Height <= 0 || AdeGraphCanvas.Width <= 0) return;
        var sx = (width - 8) / AdeGraphCanvas.Width;
        var sy = (height - 8) / AdeGraphCanvas.Height;
        var blocks = new Microsoft.UI.Xaml.Media.GeometryGroup { FillRule = Microsoft.UI.Xaml.Media.FillRule.Nonzero };
        foreach (var card in _adeButtonById.Values)
        {
            var x = 4 + Canvas.GetLeft(card) * sx;
            var y = 4 + Canvas.GetTop(card) * sy;
            var w = Math.Max(1, card.Width * sx);
            var h = Math.Clamp(card.Height * sy * 0.74, 1, 6);
            blocks.Children.Add(new Microsoft.UI.Xaml.Media.RectangleGeometry { Rect = new(x, y, w, h) });
        }
        NodeOverviewBlocks.Data = blocks;
        SyncOverview();
    }

    private void SyncOverview()
    {
        if (NodeOverview.Visibility != Visibility.Visible || AdeGraphCanvas.Height <= 0) return;
        var width = NodeOverviewPlot.ActualWidth;
        var height = NodeOverviewPlot.ActualHeight;
        if (width < 8 || height < 16) return;
        var fraction = NodeViewport.VerticalOffset / Math.Max(1, NodeViewport.ScrollableHeight);
        var portion = NodeViewport.ViewportHeight / Math.Max(1, NodeViewport.ExtentHeight);
        NodeOverviewFrame.Width = width;
        NodeOverviewFrame.Height = Math.Clamp(portion * height, 10, height);
        Canvas.SetTop(NodeOverviewFrame, fraction * (height - NodeOverviewFrame.Height));
        NodeOverviewMark.Visibility = Visibility.Collapsed;
        if (SelectedNode is { } node && _adeButtonById.TryGetValue(node.NodeId, out var card))
        {
            NodeOverviewMark.Width = Math.Max(2, (width - 8) * card.Width / AdeGraphCanvas.Width);
            Canvas.SetLeft(NodeOverviewMark, 4 + (width - 8) * Canvas.GetLeft(card) / AdeGraphCanvas.Width);
            Canvas.SetTop(NodeOverviewMark, 4 + (height - 8) * Canvas.GetTop(card) / AdeGraphCanvas.Height);
            NodeOverviewMark.Visibility = Visibility.Visible;
        }
        _updatingOverview = true;
        NodeOverviewNav.Value = Math.Round((1 - fraction) * 1000);
        _updatingOverview = false;
        NodeMapOffset.Text = Math.Round(fraction * 100) + "%";
        AutomationProperties.SetItemStatus(NodeOverviewNav, UxText.Format("UxCode_Workbench_NodeJumpAt", Math.Round(fraction * 100)));
    }

    private void OnOverviewJump(object sender, Microsoft.UI.Xaml.Controls.Primitives.RangeBaseValueChangedEventArgs e)
    {
        if (_updatingOverview || !_initialized || NodeOverview.Visibility != Visibility.Visible) return;
        NodeViewport.ChangeView(null, Math.Round(NodeViewport.ScrollableHeight * (1 - e.NewValue / 1000)), null, true);
    }

    private void OnOverviewFocus(object sender, RoutedEventArgs e)
    {
        NodeOverview.BorderBrush = NodeBrush("WbNodeAccent");
        NodeOverview.BorderThickness = new Thickness(2);
    }

    private void OnOverviewBlur(object sender, RoutedEventArgs e)
    {
        NodeOverview.BorderBrush = NodeBrush("WbOutlineVariant");
        NodeOverview.BorderThickness = new Thickness(1, 0, 0, 0);
    }

    private void UpdateMapTools()
    {
        if (NodeOverview == null || NodeViewport.ActualHeight < 1) return;
        var longMap = AdeGraphCanvas.Height * 0.8 > NodeViewport.ActualHeight * 1.8;
        NodeOverview.Visibility = longMap && NodeMapPane.ActualWidth >= 440 ? Visibility.Visible : Visibility.Collapsed;
        NodeFit.Content = longMap ? UxText.Get("UxCode_Workbench_NodeFitWidth") : UxText.Get("UxCode_Workbench_NodeFit");
        NodeCommands.Visibility = _focusedNode != null && NodeViewport.ActualWidth < 620 ? Visibility.Collapsed : Visibility.Visible;
    }

    private void OnViewportSize(object sender, SizeChangedEventArgs e)
    {
        if (NodeScale is null || e.NewSize.Width <= 0) return;
        NodeMapHeader.Visibility = e.NewSize.Width >= 620 ? Visibility.Visible : Visibility.Collapsed;
        NodeScale.Visibility = NodeMapPane.ActualWidth >= 456 ? Visibility.Visible : Visibility.Collapsed;
        UpdateMapTools();
        if (_fitNodes) FitNodes();
    }

    private void OnFitNodes(object sender, RoutedEventArgs e)
    {
        _fitNodes = true;
        FitNodes(0.35);
    }

    private void FitNodes() => FitNodes(0.80);

    private void FitNodes(double minimum)
    {
        if (NodeWorkspace.Visibility != Visibility.Visible || NodeViewport.ActualWidth <= 0 || _adeView.Count == 0) return;
        var widthScale = (NodeViewport.ActualWidth - 24) / AdeGraphCanvas.Width;
        var heightScale = (NodeViewport.ActualHeight - 24) / AdeGraphCanvas.Height;
        var longMap = AdeGraphCanvas.Height * 0.8 > NodeViewport.ActualHeight * 1.8;
        var scale = longMap ? widthScale : Math.Min(widthScale, heightScale);
        if (!double.IsFinite(scale) || scale <= 0) return;
        var zoom = (float)Math.Clamp(scale, minimum, 1.5);
        var top = longMap ? NodeViewport.VerticalOffset * zoom / NodeViewport.ZoomFactor : 0;
        NodeViewport.ChangeView(0, top, zoom, true);
        SyncOverview();
    }

    private void OnNodeViewChanged(object sender, ScrollViewerViewChangedEventArgs e)
    {
        if (NodePercent is null || NodeScale is null) return;
        SyncOverview();
        _updatingScale = true;
        var percent = Math.Round(NodeViewport.ZoomFactor * 100);
        NodeScale.Value = percent;
        NodePercent.Text = percent + "%";
        _updatingScale = false;
    }

    private void OnScaleChanged(object sender, Microsoft.UI.Xaml.Controls.Primitives.RangeBaseValueChangedEventArgs e)
    {
        if (_updatingScale || !_initialized || NodeViewport is null) return;
        _fitNodes = false;
        ZoomAroundCenter((float)(e.NewValue / 100));
    }

    private void ZoomAroundCenter(float zoom)
    {
        // Keep the same document point under the center of the viewport.
        var ratio = zoom / NodeViewport.ZoomFactor;
        static double Offset(double start, double size, double ratio, double extent)
        {
            var center = Math.Min(extent, size) / 2;
            return Math.Max(0, (start + center) * ratio - size / 2);
        }
        var x = Offset(NodeViewport.HorizontalOffset, NodeViewport.ViewportWidth, ratio, NodeViewport.ExtentWidth);
        var y = Offset(NodeViewport.VerticalOffset, NodeViewport.ViewportHeight, ratio, NodeViewport.ExtentHeight);
        NodeViewport.ChangeView(x, y, zoom, true);
    }

    private void OnPaperSize(object sender, SizeChangedEventArgs e)
    {
        var geometry = new Microsoft.UI.Xaml.Media.PathGeometry();
        for (double y = 12; y < e.NewSize.Height; y += 24)
        {
            var row = new Microsoft.UI.Xaml.Media.PathFigure { StartPoint = new(12, y), IsClosed = false };
            row.Segments.Add(new Microsoft.UI.Xaml.Media.LineSegment { Point = new(e.NewSize.Width, y) });
            geometry.Figures.Add(row);
        }
        NodeDots.Data = geometry;
    }

    private void OnNodeWidthChanged(object sender, SizeChangedEventArgs e) => LayoutNodes();

    private void OnNodePane(object sender, RoutedEventArgs e)
    {
        _nodePane = ReferenceEquals(sender, NodeShowList) ? 0 : ReferenceEquals(sender, NodeShowInfo) ? 2 : 1;
        LayoutNodes();
        if (_nodePane == 0) NodeSearch.Focus(FocusState.Programmatic);
        else if (_nodePane == 2) NodePreview.Focus(FocusState.Programmatic);
        else RevealSelection(true);
    }

    private void LayoutNodes()
    {
        var width = NodeWorkspace.ActualWidth;
        if (width <= 0 || NodeInfoPane is null) return;
        bool wide = width >= 1040, split = width >= 740;
        NodeLocate.Visibility = width >= 710 ? Visibility.Visible : Visibility.Collapsed;
        var list = wide || _nodePane == 0;
        var info = wide || _nodePane == 2 || (split && !list);
        var map = split || _nodePane == 1;
        NodeListColumn.Width = !list ? new(0) : split ? new(240) : new(1, GridUnitType.Star);
        NodeInfoColumn.Width = !info ? new(0) : split ? new(344) : new(1, GridUnitType.Star);
        NodeMapColumn.Width = map ? new(1, GridUnitType.Star) : new(0);
        NodeListPane.Visibility = list ? Visibility.Visible : Visibility.Collapsed;
        NodeMapPane.Visibility = map ? Visibility.Visible : Visibility.Collapsed;
        NodeInfoPane.Visibility = info ? Visibility.Visible : Visibility.Collapsed;
        NodeShowList.Visibility = NodeShowMap.Visibility = NodeShowInfo.Visibility = wide ? Visibility.Collapsed : Visibility.Visible;
        NodeShowMap.Visibility = split ? Visibility.Collapsed : Visibility.Visible;
        NodeShowList.IsChecked = !wide && list;
        NodeShowMap.IsChecked = !split && map;
        NodeShowInfo.IsChecked = !wide && info;
    }

    private void IndexNodeRelations()
    {
        _nodeById.Clear();
        _links.Clear();
        _incoming.Clear();
        foreach (var n in _adeNodes)
        {
            _nodeById[n.NodeId] = n;
            _links[n.NodeId] = new();
        }
        foreach (var e in _adeEdges)
        {
            _links.GetValueOrDefault(e.From)?.Add(e);
            _incoming[e.To] = _incoming.GetValueOrDefault(e.To) + 1;
            if (e.From != e.To) _links.GetValueOrDefault(e.To)?.Add(e);
        }
        UpdateInheritedLayout();
    }

    private void UpdateNodeCounts()
    {
        var scope = _adeScope is null ? UxText.Get("UxCode_Workbench_NodeWhole") : _nodeById.GetValueOrDefault(_adeScope)?.Label;
        if (_focusedNode != null) scope = UxText.Format("UxCode_Workbench_NodeFocusScope", _nodeById.GetValueOrDefault(_focusedNode)?.Label);
        NodeCount.Text = UxText.Format("UxCode_Workbench_NodeCount", _adeView.Count, _adeNodes.Count, scope);
        NodeEmpty.Visibility = _adeView.Count == 0 ? Visibility.Visible : Visibility.Collapsed;
        NodeEmptyText.Text = _adeNodes.Count == 0 ? UxText.Get("UxCode_Workbench_NodeNoGraph") : UxText.Get("UxCode_Workbench_NodeEmpty");
        NodeEmptyAction.Visibility = _adeNodes.Count == 0 ? Visibility.Collapsed : Visibility.Visible;
        NodePrevious.IsEnabled = HasNodeHistory;
        BuildOverview();
        NodeClear.IsEnabled = NodeSearch.Text.Length > 0 || GranularityBox.SelectedIndex > 0;
        NodeMapStats.Text = UxText.Format("UxCode_Workbench_NodeStats", _adeView.Count, _segments.Count);
        NodeFit.IsEnabled = NodeScale.IsEnabled = _adeView.Count > 0;
        NodeMove.Visibility = AdeUndoMoveButton.Visibility = AdeRedoMoveButton.Visibility =
            NodeArrange.Visibility = _focusedNode == null ? Visibility.Visible : Visibility.Collapsed;
        NodeMoveHint.Text = _focusedNode == null ? UxText.Get("UxCode_Workbench_NodeCanvasKeyboardHint") :
            UxText.Get("UxCode_Workbench_NodeFocusHelp");
        AdeSnapToggle.Visibility = _focusedNode == null ? Visibility.Visible : Visibility.Collapsed;
        NodeHeading.Text = _focusedNode == null ? UxText.Get("UxCode_Workbench_NodeOpen") : UxText.Get("UxCode_Workbench_NodeFocus");
        UpdateInheritedLayout();
        var serial = ++_viewSerial;
        if (_fitNodes) DispatcherQueue.TryEnqueue(() =>
        {
            if (serial != _viewSerial) return;
            FitNodes();
            if (SelectedNode != null) RevealSelection();
        });
    }

    private void OnNodeSearch(object sender, TextChangedEventArgs e)
    {
        if (_nodeFiltering || !_initialized) return;
        _nodeSearchDelay?.Stop();
        if (NodeSearch.Text == _appliedNodeSearch) return;
        if (_adeNodes.Count < 40 || NodeSearch.Text.Length == 0) ApplyAdeFilter(true);
        else _nodeSearchDelay?.Start();
    }

    private void SelectNextNode(int delta)
    {
        var count = _adeView.Count;
        if (count == 0) return;
        var current = AdeGraphList.SelectedIndex;
        if (current < 0 && delta < 0) current = 0;
        AdeGraphList.SelectedIndex = (current + delta + count) % count;
    }

    private void OnNodeClear(object sender, RoutedEventArgs e) => SetNodeView(_selectedNodeId, _adeScope, 0, "");

    private void UpdateHiddenSelection()
    {
        NodeLocate.Content = UxText.Get("UxCode_Workbench_NodeLocate");
        NodeLocate.IsEnabled = SelectedNode != null;
        AutomationProperties.SetItemStatus(NodeLocate, "");
        if (SelectedNode != null || _selectedNodeId == null || !_nodeById.TryGetValue(_selectedNodeId, out var hidden)) return;
        NodeLocate.IsEnabled = true;
        NodeLocate.Content = UxText.Get("UxCode_Workbench_NodeReveal");
        NodeTitle.Text = TargetName(hidden);
        NodeMode.Text = UxText.Get("UxCode_Workbench_NodeFilteredOut");
        AutomationProperties.SetItemStatus(NodeLocate, NodeTitle.Text + " · " + NodeMode.Text);
    }

    private void OnNodePrevious(object sender, RoutedEventArgs e)
    {
        if (NodeHistory.TryPop(out var view)) RestoreNodeView(view);
        else if (_beforeFocus != null) ExitNodeFocus();
    }

    private NodeView CurrentNodeView() => new(_selectedNodeId, _adeScope, GranularityBox.SelectedIndex, NodeSearch.Text,
        NodeViewport.HorizontalOffset, NodeViewport.VerticalOffset, NodeViewport.ZoomFactor, _fitNodes,
        _nodePane, _focusedNode, NodeLinkSearch.Text, _nodeLinkLimit, NodeInfoPane.VerticalOffset);

    private void RememberNodeView() => NodeHistory.Push(CurrentNodeView());

    private void RestoreNodeView(NodeView view)
    {
        _fitNodes = false;
        _nodePane = view.Pane;
        _focusedNode = view.FocusId;
        LayoutNodes();
        SetNodeView(view.Id, view.Scope, view.Filter, view.Search, view);
        var serial = _viewSerial;
        // Wait for the larger graph to be measured before supplying its scroll offsets.
        DispatcherQueue.TryEnqueue(Microsoft.UI.Dispatching.DispatcherQueuePriority.Low, () =>
        {
            if (serial != _viewSerial) return;
            NodeWorkspace.UpdateLayout();
            if (serial != _viewSerial) return;
            NodeViewport.ChangeView(view.Left, view.Top, view.Zoom, true);
            NodeInfoPane.ChangeView(null, view.InspectorOffset, null, true);
            _fitNodes = view.Fit;
            if (SelectedNode != null) AdeGraphList.ScrollIntoView(AdeGraphList.SelectedItem);
        });
    }

    private void OnNodeLocate(object sender, RoutedEventArgs e)
    {
        if (SelectedNode == null && _selectedNodeId != null) VisitNode(_selectedNodeId);
        _nodePane = 1;
        LayoutNodes();
        RevealSelection(true);
    }

    private void OnNodeFocus(object sender, RoutedEventArgs e)
    {
        if (_beforeFocus != null) { ExitNodeFocus(); return; }
        if (SelectedNode is not { } node) return;
        _beforeFocus = CurrentNodeView();
        ToolTipService.SetToolTip(NodeFocus, UxText.Get("UxCode_Workbench_NodeMapReturn"));
        _focusedNode = node.NodeId;
        _fitNodes = true;
        _nodePane = 1;
        LayoutNodes();
        SetNodeView(node.NodeId, null, 0, "");
        AdeStatus.Text = UxText.Format("UxCode_Workbench_NodeFocusNotice", node.Label, _adeView.Count);
    }

    private void ExitNodeFocus()
    {
        if (_beforeFocus is not { } view) return;
        _focusedBack.Clear();
        _focusedNode = null;
        _beforeFocus = null;
        ToolTipService.SetToolTip(NodeFocus, UxText.Get("UxCode_Workbench_NodeFocusHelp"));
        RestoreNodeView(view);
    }

    private void SetNodeView(string? id, string? scope, int filter, string search, NodeView? restore = null)
    {
        _nodeFiltering = true;
        _selectedNodeId = id;
        _adeScope = scope;
        GranularityBox.SelectedIndex = filter;
        NodeSearch.Text = search;
        _nodeFiltering = false;
        ApplyAdeFilter(true, restore);
    }

    private void VisitNode(string id)
    {
        if (!_nodeById.ContainsKey(id) || SelectedNode?.NodeId == id) return;
        RememberNodeView();
        if (!_adeButtonById.ContainsKey(id))
        {
            if (_beforeFocus != null) _focusedNode = id;
            var inScope = _adeScope != null && AdeGraphView.ScopeClosure(_adeChildren, _adeScope).Contains(id);
            SetNodeView(id, inScope ? _adeScope : null, 0, "");
            if (!_fitNodes) DispatcherQueue.TryEnqueue(() => { if (SelectedNode?.NodeId == id) RevealSelection(); });
        }
        else AdeGraphList.SelectedIndex = _adeView.FindIndex(n => n.NodeId == id);
    }

    private void RevealSelection(bool focus = false)
    {
        if (SelectedNode is not { } node || !_adeButtonById.TryGetValue(node.NodeId, out var button)) return;
        AdeGraphList.ScrollIntoView(AdeGraphList.SelectedItem);
        SyncOverview();
        if (focus) button.Focus(FocusState.Keyboard);
        var zoom = NodeViewport.ZoomFactor;
        var cx = (Canvas.GetLeft(button) + button.Width / 2) * zoom;
        var cy = (Canvas.GetTop(button) + button.Height / 2) * zoom;
        var left = NodeViewport.HorizontalOffset;
        var top = NodeViewport.VerticalOffset;
        var w = NodeViewport.ViewportWidth;
        var h = NodeViewport.ViewportHeight;
        if (w <= 0 || h <= 0) return;
        if (focus || Math.Abs(cx - left - w / 2) + button.Width * zoom / 2 > w / 2 ||
            Math.Abs(cy - top - h / 2) + button.Height * zoom / 2 > h / 2)
            NodeViewport.ChangeView(Math.Max(0, cx - w / 2), Math.Max(0, cy - h / 2), null, true);
    }

    private void OnLinkSearch(object sender, TextChangedEventArgs e)
    {
        if (_readingPreview || SelectedNode is not { } node || _appliedLinkQuery == NodeLinkSearch.Text) return;
        _appliedLinkQuery = NodeLinkSearch.Text;
        _nodeLinkLimit = 12;
        ShowNodeLinks(node);
    }

    private void OnMoreLinks(object sender, RoutedEventArgs e)
    {
        if (SelectedNode is not { } node) return;
        _nodeLinkLimit += 12;
        ShowNodeLinks(node);
    }

    private void ShowNodeLinks(AdeGraphNode node)
    {
        ClearLinkTrace();
        NodeLinks.Children.Clear();
        if (!_links.TryGetValue(node.NodeId, out var links)) return;
        NodeLinkSearch.Visibility = links.Count > 8 ? Visibility.Visible : Visibility.Collapsed;
        var query = NodeLinkSearch.Text.Trim();
        int hidden = 0, matches = 0;
        foreach (var edge in links)
        {
            var outgoing = edge.From == node.NodeId;
            var id = outgoing ? edge.To : edge.From;
            var target = _nodeById.GetValueOrDefault(id);
            var label = target?.Label ?? id;
            var visible = _adeButtonById.ContainsKey(id);
            if (!visible) hidden++;
            if (query.Length != 0 && !label.Contains(query, StringComparison.OrdinalIgnoreCase)
                && !AdeRelationText(edge.Kind).Contains(query, StringComparison.OrdinalIgnoreCase)
                && !(target?.Ref.Contains(query, StringComparison.OrdinalIgnoreCase) ?? false)) continue;
            if (++matches > _nodeLinkLimit) continue;
            var title = outgoing ? "→ " + UxText.Format("UxCode_Workbench_NodeOutgoing", AdeRelationText(edge.Kind), label)
                : "← " + UxText.Format("UxCode_Workbench_NodeIncoming", label, AdeRelationText(edge.Kind));
            if (!visible) title += " · " + UxText.Get("UxCode_Workbench_NodeHidden");
            var link = new Button { Content = new TextBlock { Text = title, TextWrapping = TextWrapping.Wrap, MaxLines = 2,
                    TextTrimming = TextTrimming.CharacterEllipsis }, HorizontalAlignment = HorizontalAlignment.Stretch,
                HorizontalContentAlignment = HorizontalAlignment.Left, IsEnabled = target != null };
            AutomationProperties.SetName(link, title + " · " + id);
            AutomationProperties.SetAutomationId(link, "AdeLink_" + edge.Kind + "_" + id);
            ToolTipService.SetToolTip(link, title + Environment.NewLine + target?.Ref);
            if (visible)
            {
                link.PointerEntered += (_, _) => TraceLink(edge, true);
                link.PointerExited += (_, _) => TraceLink(edge, false);
                link.GotFocus += (_, _) => TraceLink(edge, true);
                link.LostFocus += (_, _) => TraceLink(edge, false);
                AddRoutingMenu(link, edge);
            }
            link.Click += (_, _) => VisitNode(id);
            NodeLinks.Children.Add(link);
        }
        NodeMore.Visibility = matches > _nodeLinkLimit ? Visibility.Visible : Visibility.Collapsed;
        NodeMore.Content = UxText.Format("UxCode_Workbench_NodeLinkMore", Math.Min(12, Math.Max(0, matches - _nodeLinkLimit)));
        NodeLinksTitle.Text = links.Count == 0 ? UxText.Get("UxCode_Workbench_NodeNoLinks")
            : query.Length != 0 ? UxText.Format("UxCode_Workbench_NodeCardCount", matches)
            : hidden > 0 ? UxText.Format("UxCode_Workbench_NodeLinkCount", links.Count - hidden, hidden)
            : UxText.Format("UxCode_Workbench_NodeLinks", links.Count);
    }
}
