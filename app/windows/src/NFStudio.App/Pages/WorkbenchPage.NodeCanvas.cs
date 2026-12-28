using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Shapes;
using Windows.System;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.Workbench;

namespace NFStudio.App.Pages;

// Own the primary pointer sequence, keeping Button keyboard and UIA invoke behavior.
internal sealed class AdePointerCard : Button
{
    protected override void OnPointerPressed(PointerRoutedEventArgs e)
    {
        if (!e.GetCurrentPoint(this).Properties.IsLeftButtonPressed) base.OnPointerPressed(e);
    }

    protected override void OnPointerReleased(PointerRoutedEventArgs e)
    {
        if (PointerCaptures?.Count is not > 0) base.OnPointerReleased(e);
    }
}

public sealed partial class WorkbenchPage
{
    private const double AdeCardWidth = 172;
    private const double AdeCardHeight = 46;
    private const double AdeColumnGap = 36;
    private const double AdeRowGap = 10;
    private const double AdeLayoutPad = 8;
    private const double AdeSnapThreshold = 6;
    private bool _adeSnapEnabled = true;
    private List<WorkbenchGraphEdgeView> _adeEdges = new();
    private readonly List<Line> _adeEdgeLines = new();
    private readonly Dictionary<string, Button> _adeButtonById = new();
    private Rectangle? _adeGuideVertical;
    private Rectangle? _adeGuideHorizontal;
    private readonly Dictionary<string, NodeCanvasPoint> _adeManualPositions = new();
    private readonly NodeCanvasPositionStore _adePositionStore = new();
    private Button? _adeDragButton;
    private uint _adeDragPointerId;
    private Windows.Foundation.Point _adeDragStart;
    private double _adeDragStartLeft;
    private double _adeDragStartTop;
    private bool _adeDragMoved;
    private readonly Stack<Dictionary<string, NodeCanvasPoint?>> _adeViewUndoStack = new();
    private readonly Stack<Dictionary<string, NodeCanvasPoint?>> _adeViewRedoStack = new();
    private readonly Dictionary<WorkbenchGraphEdgeView, Line[]> _segments = new();
    private readonly Dictionary<string, TextBlock> _markers = new();
    private bool _placing;
    private int _segmentIndex;
    private Line[]? _activeLines;

    private void RenderAdeCanvas()
    {
        if (AdeGraphCanvas is null) return;
        CancelAdeMove();
        AdeGraphCanvas.Children.Clear();
        _markers.Clear();
        _segments.Clear();
        _adeEdgeLines.Clear();
        _adeButtonById.Clear();
        _adeGuideVertical = null;
        _adeGuideHorizontal = null;
        if (_adeView.Count == 0) { AdeGraphCanvas.Width = 0; AdeGraphCanvas.Height = 0; return; }
        var maxRight = 0.0;
        var maxBottom = 0.0;
        var rowByDepth = new Dictionary<int, int>();
        // Keep the workspace and its documents adjacent. Unconnected template cards
        // must not sit on a vertical contains edge. Keep original list indices for selection.
        var order = Enumerable.Range(0, _adeView.Count).OrderBy(i => _adeView[i].Type == "workspace" ? 0 :
            _links[_adeView[i].NodeId].Count == 0 ? 2 : 1);
        foreach (var i in order)
        {
            var node = _adeView[i];
            var depth = Math.Clamp(node.Depth, 0, 6);
            var row = rowByDepth.TryGetValue(depth, out var next) ? next : 0;
            rowByDepth[depth] = row + 1;
            var button = CreateNodeCard(node, i);
            var x = AdeLayoutPad + depth * (AdeCardWidth + AdeColumnGap);
            var y = AdeLayoutPad + row * (AdeCardHeight + AdeRowGap);
            if (_adeManualPositions.TryGetValue(node.NodeId, out var manual)) { x = manual.X; y = manual.Y; }
            Canvas.SetLeft(button, x);
            Canvas.SetTop(button, y);
            AdeGraphCanvas.Children.Add(button);
            _adeButtonById[node.NodeId] = button;
            maxRight = Math.Max(maxRight, x + AdeCardWidth);
            maxBottom = Math.Max(maxBottom, y + AdeCardHeight);
        }
        AdeGraphCanvas.Width = maxRight + AdeLayoutPad;
        AdeGraphCanvas.Height = maxBottom + AdeLayoutPad;
        RenderAdeEdgeLines();
        CreateAdeGuides();
        UpdateAdeCanvasSelection();
    }

    private Button CreateNodeCard(AdeGraphNode node, int index)
    {
        var marker = new TextBlock { FontSize = 11, Text = NodeTypeLabel(node) };
        _markers[node.NodeId] = marker;
        var content = new StackPanel { IsHitTestVisible = false };
        content.Children.Add(new TextBlock { Text = node.Label, FontSize = 13,
            FontWeight = Microsoft.UI.Text.FontWeights.SemiBold, TextTrimming = TextTrimming.CharacterEllipsis });
        content.Children.Add(marker);
        var button = new AdePointerCard
        {
            Content = content, Width = AdeCardWidth, Height = AdeCardHeight, Padding = new Thickness(8, 2, 8, 2),
            HorizontalContentAlignment = HorizontalAlignment.Stretch, Tag = index, CornerRadius = new CornerRadius(6),
            BorderBrush = AdeEdgeBrush(), UseSystemFocusVisuals = true
        };
        var moveHint = UxText.Get("UxCode_Workbench_NodeCanvasKeyboardHint");
        var relation = AdeRelationSummary(node.NodeId);
        var canvasHelp = node.Ref + relation + " · " + moveHint;
        ToolTipService.SetToolTip(button, node.Type + " · " + node.Label + "\n" + canvasHelp);
        AutomationProperties.SetName(button, NodeTypeLabel(node) + " · " + node.Label);
        AutomationProperties.SetAutomationId(button, "AdeCanvasNode_" + node.NodeId);
        AutomationProperties.SetHelpText(button, canvasHelp);
        button.Click += OnAdeCanvasNodeClick;
        button.PreviewKeyDown += OnAdeCanvasNodeKeyDown;
        button.AddHandler(PointerPressedEvent, new PointerEventHandler(OnAdeCanvasNodePointerPressed), true);
        button.AddHandler(PointerMovedEvent, new PointerEventHandler(OnAdeCanvasNodePointerMoved), true);
        button.AddHandler(PointerReleasedEvent, new PointerEventHandler(OnAdeCanvasNodePointerReleased), true);
        button.PointerCaptureLost += OnAdeCanvasNodePointerCaptureLost;
        button.PointerCanceled += OnAdeCanvasNodePointerCaptureLost;
        return button;
    }

    private void CreateAdeGuides()
    {
        _adeGuideVertical = new Rectangle { Width = 1, Height = 1, IsHitTestVisible = false, Visibility = Visibility.Collapsed, Fill = AdeEdgeBrush() };
        _adeGuideHorizontal = new Rectangle { Width = 1, Height = 1, IsHitTestVisible = false, Visibility = Visibility.Collapsed, Fill = AdeEdgeBrush() };
        Canvas.SetZIndex(_adeGuideVertical, 10);
        Canvas.SetZIndex(_adeGuideHorizontal, 10);
        AdeGraphCanvas.Children.Add(_adeGuideVertical);
        AdeGraphCanvas.Children.Add(_adeGuideHorizontal);
    }

    private void UpdateAdeCanvasSelection()
    {
        var selectedId = AdeGraphList is not null && AdeGraphList.SelectedIndex >= 0 && AdeGraphList.SelectedIndex < _adeView.Count
            ? _adeView[AdeGraphList.SelectedIndex].NodeId : null;
        var selectedText = UxText.Get("UxCode_Workbench_AdeNodeSelectedStatus");
        var outline = AdeEdgeBrush();
        var ink = NodeBrush("WbInk");
        var surface = NodeBrush("WbSurfaceCard");
        var selectedSurface = NodeBrush("WbSurfaceVariant");
        foreach (var pair in _adeButtonById)
        {
            var selected = pair.Key == selectedId;
            AutomationProperties.SetItemStatus(pair.Value, pair.Key == selectedId ? selectedText : "");
            pair.Value.BorderThickness = new Thickness(selected ? 2 : 1);
            pair.Value.BorderBrush = selected ? ink : outline;
            pair.Value.Background = selected ? selectedSurface : surface;
            Canvas.SetZIndex(pair.Value, selected ? 2 : 1);
            _markers[pair.Key].Text = (selected ? "✓ " + selectedText + " · " : "") + NodeTypeLabel(_nodeById[pair.Key]);
        }
        foreach (var (edge, lines) in _segments)
        {
            var near = edge.From == selectedId || edge.To == selectedId;
            foreach (var line in lines)
            {
                if (line is null) continue;
                line.Stroke = near ? ink : outline;
                line.StrokeThickness = near ? 2 : 1.25;
            }
        }
    }

    private Brush NodeBrush(string key)
    {
        var dict = (ResourceDictionary)Resources.ThemeDictionaries[_layout.DarkTheme ? "Dark" : "Light"];
        return (Brush)dict[key];
    }

    /// <summary>P15/P18: directed edges stop at card borders and show a small arrowhead; the ADE list names every edge.</summary>
    private void RenderAdeEdgeLines()
    {
        foreach (var old in _adeEdgeLines) AdeGraphCanvas.Children.Remove(old);
        _adeEdgeLines.Clear();
        _segments.Clear();
        foreach (var edge in _adeEdges) DrawEdge(edge);
    }

    private void DrawEdge(WorkbenchGraphEdgeView edge)
    {
        if (!_adeButtonById.TryGetValue(edge.From, out var from) || !_adeButtonById.TryGetValue(edge.To, out var to)) return;
        if (!_segments.TryGetValue(edge, out _activeLines)) _segments[edge] = _activeLines = new Line[3];
        _segmentIndex = 0;
        var sx = Canvas.GetLeft(from) + from.Width / 2;
        var sy = Canvas.GetTop(from) + from.Height / 2;
        var tx = Canvas.GetLeft(to) + to.Width / 2;
        var ty = Canvas.GetTop(to) + to.Height / 2;
        var dx = tx - sx;
        var dy = ty - sy;
        var dist = Math.Sqrt(dx * dx + dy * dy);
        if (Math.Abs(dx) <= AdeCardWidth && Math.Abs(dy) <= AdeCardHeight)
        {
            foreach (var segment in _activeLines) if (segment != null) segment.Visibility = Visibility.Collapsed;
            return;
        }
        var ux = dx / dist;
        var uy = dy / dist;
        var x1 = sx + ux * EdgeBorderDistance(ux, uy, from.Width, from.Height);
        var y1 = sy + uy * EdgeBorderDistance(ux, uy, from.Width, from.Height);
        var x2 = tx - ux * EdgeBorderDistance(ux, uy, to.Width, to.Height);
        var y2 = ty - uy * EdgeBorderDistance(ux, uy, to.Width, to.Height);
        // Route between facing edges, avoiding unrelated cards above/below the endpoints.
        if (Math.Abs(dx) >= AdeCardWidth + 12 && Math.Abs(dy) > AdeCardHeight)
        {
            var sign = Math.Sign(dx);
            x1 = sx + sign * (from.Width / 2);
            x2 = tx - sign * (to.Width / 2);
            y1 = sy + Math.Sign(dy) * 10;
            y2 = ty - Math.Sign(dy) * 10;
            dist = Math.Sqrt(Math.Pow(x2 - x1, 2) + Math.Pow(y2 - y1, 2));
            ux = (x2 - x1) / dist;
            uy = (y2 - y1) / dist;
        }
        var baseX = x2 - ux * 8;
        var baseY = y2 - uy * 8;
        var sideX = -uy * Math.Min(4, Math.Abs(ux) * 7 + (dx == 0 ? 4 : 0));
        var sideY = ux * 4;
        AddAdeEdgeSegment(x1, y1, x2, y2);
        AddAdeEdgeSegment(x2, y2, baseX + sideX, baseY + sideY);
        AddAdeEdgeSegment(x2, y2, baseX - sideX, baseY - sideY);
    }


    // Extracted to keep the member block under the internal quality ratchet.
    private void AddAdeEdgeSegment(double x1, double y1, double x2, double y2)
    {
        var lines = _activeLines!;
        var index = _segmentIndex++;
        var line = lines[index] ?? new Line
        {
            Stroke = AdeEdgeBrush(),
            StrokeThickness = 1.25,
            Opacity = 1, // WCAG 1.4.11: 0.6 made the edge/arrow contrast fall below 3:1 on light surfaces
            IsHitTestVisible = false,
        };
        line.X1 = x1;
        line.Y1 = y1;
        line.X2 = x2;
        line.Y2 = y2;
        line.Visibility = Visibility.Visible;
        if (lines[index] != null) return;
        lines[index] = line;
        Canvas.SetZIndex(line, -1);
        AdeGraphCanvas.Children.Add(line);
        _adeEdgeLines.Add(line);
    }

    /// <summary>WCAG 1.4.11: WbControlOutline is theme-specific and >=3:1 on all Workbench surfaces; fallback is opaque slate.</summary>
    private Brush AdeEdgeBrush()
    {
        var themeKey = _layout.DarkTheme ? "Dark" : "Light";
        if (Resources.ThemeDictionaries.TryGetValue(themeKey, out var entry) && entry is ResourceDictionary dict
            && dict.TryGetValue("WbControlOutline", out var value) && value is Brush brush)
            return brush;
        return new SolidColorBrush(Microsoft.UI.Colors.SlateGray);
    }

    private static double EdgeBorderDistance(double ux, double uy, double width, double height)
    {
        var tx = Math.Abs(ux) > 0.0001 ? width / 2 / Math.Abs(ux) : double.PositiveInfinity;
        var ty = Math.Abs(uy) > 0.0001 ? height / 2 / Math.Abs(uy) : double.PositiveInfinity;
        return Math.Min(tx, ty);
    }

    private double SnapAdeCanvasAxis(Button moving, double proposed, bool horizontal, out double guide)
    {
        guide = double.NaN;
        var size = horizontal ? moving.Width : moving.Height;
        var mine = new[] { proposed, proposed + size / 2, proposed + size };
        var best = AdeSnapThreshold + 1;
        var bestOffset = 0.0;
        foreach (var other in _adeButtonById.Values)
        {
            if (ReferenceEquals(other, moving)) continue;
            var at = horizontal ? Canvas.GetLeft(other) : Canvas.GetTop(other);
            var otherSize = horizontal ? other.Width : other.Height;
            var theirs = new[] { at, at + otherSize / 2, at + otherSize };
            foreach (var mineAt in mine)
            foreach (var theirAt in theirs)
            {
                var delta = Math.Abs(mineAt - theirAt);
                if (delta <= AdeSnapThreshold && delta < best) { best = delta; bestOffset = theirAt - mineAt; guide = theirAt; }
            }
        }
        return double.IsNaN(guide) ? proposed : proposed + bestOffset;
    }

    private static void ShowAdeGuide(Rectangle? guide, double coordinate, double canvasWidth, double canvasHeight, bool vertical)
    {
        if (guide is null) return;
        if (double.IsNaN(coordinate)) { guide.Visibility = Visibility.Collapsed; return; }
        guide.Visibility = Visibility.Visible;
        if (vertical) { guide.Width = 1; guide.Height = canvasHeight; Canvas.SetLeft(guide, coordinate); Canvas.SetTop(guide, 0); }
        else { guide.Width = canvasWidth; guide.Height = 1; Canvas.SetLeft(guide, 0); Canvas.SetTop(guide, coordinate); }
    }

    private void HideAdeGuides()
    {
        if (_adeGuideVertical is not null) _adeGuideVertical.Visibility = Visibility.Collapsed;
        if (_adeGuideHorizontal is not null) _adeGuideHorizontal.Visibility = Visibility.Collapsed;
    }

    private void OnAdeCanvasNodeClick(object sender, RoutedEventArgs e)
    {
        if (_adeDragMoved || _placing) return;
        if (sender is Button { Tag: int index } && index >= 0 && index < _adeView.Count)
            AdeGraphList.SelectedIndex = index;
    }

    private void OnAdeCanvasNodeKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (sender is not Button { Tag: int index } button || index < 0 || index >= _adeView.Count) return;
        if (e.Key == VirtualKey.Escape) { e.Handled = CancelAdeMove(); return; }
        if (_placing && e.Key == VirtualKey.Enter) { CommitMove(); e.Handled = true; return; }
        if (e.Key == VirtualKey.F2)
        {
            if (!_placing) { AdeGraphList.SelectedIndex = index; OnMoveNode(this, e); }
            e.Handled = true;
            return;
        }
        var dx = e.Key == VirtualKey.Left ? -1 : e.Key == VirtualKey.Right ? 1 : 0;
        var dy = e.Key == VirtualKey.Up ? -1 : e.Key == VirtualKey.Down ? 1 : 0;
        if (dx == 0 && dy == 0) return;
        e.Handled = true;
        if (_placing && _adeDragButton is { } moving)
        {
            PreviewMove(moving, Canvas.GetLeft(moving) + dx * 20, Canvas.GetTop(moving) + dy * 20);
            moving.StartBringIntoView();
        }
        else BrowseNearby(button, dx, dy);
    }

    private void OnAdeSnapToggled(object sender, RoutedEventArgs e)
    {
        if (sender is not CheckBox box) return;
        _adeSnapEnabled = box.IsChecked == true;
        AppSettings.SetWorkbenchSnapGuides(_adeSnapEnabled);
        if (!_adeSnapEnabled) HideAdeGuides();
    }

    private void OnAdeCanvasNodePointerPressed(object sender, PointerRoutedEventArgs e)
    {
        if (sender is not Button { Tag: int } button || _adeDragButton is not null) return;
        var point = e.GetCurrentPoint(AdeGraphCanvas);
        if (!point.Properties.IsLeftButtonPressed) return;
        _adeDragButton = button;
        _adeDragPointerId = e.Pointer.PointerId;
        _adeDragStart = point.Position;
        _adeDragStartLeft = Canvas.GetLeft(button);
        _adeDragStartTop = Canvas.GetTop(button);
        _adeDragMoved = false;
        if (!button.CapturePointer(e.Pointer)) { _adeDragButton = null; return; }
        button.Focus(FocusState.Pointer);
        e.Handled = true;
    }

    private void OnAdeCanvasNodePointerMoved(object sender, PointerRoutedEventArgs e)
    {
        if (!ReferenceEquals(sender, _adeDragButton) || e.Pointer.PointerId != _adeDragPointerId) return;
        var pos = e.GetCurrentPoint(AdeGraphCanvas).Position;
        var dx = pos.X - _adeDragStart.X;
        var dy = pos.Y - _adeDragStart.Y;
        if (!_placing && (Math.Abs(dx) > 4 || Math.Abs(dy) > 4)) _adeDragMoved = true;
        if (!_adeDragMoved) return;
        var nx = Math.Max(0, _adeDragStartLeft + dx);
        var ny = Math.Max(0, _adeDragStartTop + dy);
        var guideX = double.NaN;
        var guideY = double.NaN;
        if (_adeSnapEnabled && !e.KeyModifiers.HasFlag(VirtualKeyModifiers.Shift))
        {
            nx = SnapAdeCanvasAxis(_adeDragButton, nx, true, out guideX);
            ny = SnapAdeCanvasAxis(_adeDragButton, ny, false, out guideY);
        }
        PreviewMove(_adeDragButton, nx, ny);
        ShowAdeGuide(_adeGuideVertical, guideX, AdeGraphCanvas.Width, AdeGraphCanvas.Height, true);
        ShowAdeGuide(_adeGuideHorizontal, guideY, AdeGraphCanvas.Width, AdeGraphCanvas.Height, false);
        e.Handled = true;
    }

    private void OnAdeCanvasNodePointerReleased(object sender, PointerRoutedEventArgs e)
    {
        if (!ReferenceEquals(sender, _adeDragButton) || e.Pointer.PointerId != _adeDragPointerId) return;
        var button = _adeDragButton;
        var moved = _adeDragMoved;
        CommitMove();
        button.ReleasePointerCapture(e.Pointer);
        if (!moved) OnAdeCanvasNodeClick(button, e);
        e.Handled = true;
    }

    private void OnAdeCanvasNodePointerCaptureLost(object sender, PointerRoutedEventArgs e)
    {
        if (_placing || !ReferenceEquals(sender, _adeDragButton)) return;
        var id = e.Pointer.PointerId;
        // Button can release capture inside its own PointerReleased class handler.
        DispatcherQueue.TryEnqueue(() =>
        {
            if (!_placing && id == _adeDragPointerId && ReferenceEquals(sender, _adeDragButton)) CancelAdeMove();
        });
    }

    /// <summary>P18: screen-reader text for an edge kind; unknown kinds stay visible rather than silently dropped.</summary>
    private static string AdeRelationText(string kind) => kind switch
    {
        "contains" => UxText.Get("UxCode_Workbench_AdeRelContains"),
        "annotates" => UxText.Get("UxCode_Workbench_AdeRelAnnotates"),
        "derived_from" => UxText.Get("UxCode_Workbench_AdeRelDerivedFrom"),
        _ => kind,
    };

    private string AdeRelationSummary(string nodeId)
    {
        if (!_links.TryGetValue(nodeId, out var links)) return "";
        var parts = new List<string>();
        foreach (var edge in links)
        {
            var kind = AdeRelationText(edge.Kind);
            if (edge.From == nodeId)
                parts.Add(UxText.Format("UxCode_Workbench_AdeRelOutFormat", kind, _nodeById.GetValueOrDefault(edge.To)?.Label ?? edge.To));
            else if (edge.To == nodeId)
                parts.Add(UxText.Format("UxCode_Workbench_AdeRelInFormat", _nodeById.GetValueOrDefault(edge.From)?.Label ?? edge.From, kind));
        }
        return parts.Count == 0 ? "" : " — " + UxText.Get("UxCode_Workbench_AdeRelPrefix") + string.Join("; ", parts);
    }

    private void ResetAdeCanvasLayout()
    {
        CancelAdeMove();
        if (_adeManualPositions.Count == 0) return;
        PushAdeViewUndo(_adeManualPositions.Keys);
        _adeManualPositions.Clear();
        AdeStatus.Text = UxText.Get("UxCode_Workbench_NodeArranged");
        SaveAdeCanvasPositions();
        RenderAdeCanvas();
    }

    private Dictionary<string, NodeCanvasPoint?> Snapshot(IEnumerable<string> ids) =>
        ids.ToDictionary(id => id, id => _adeManualPositions.TryGetValue(id, out var value) ? value : (NodeCanvasPoint?)null);

    private void PushAdeViewUndo(IEnumerable<string> ids)
    {
        _adeViewUndoStack.Push(Snapshot(ids));
        _adeViewRedoStack.Clear();
        UpdateAdeUndoButton();
    }

    private void RestorePositions(Dictionary<string, NodeCanvasPoint?> changes)
    {
        foreach (var (nodeId, before) in changes)
        {
            if (before.HasValue) _adeManualPositions[nodeId] = before.Value;
            else _adeManualPositions.Remove(nodeId);
        }
        SaveAdeCanvasPositions();
        RenderAdeCanvas();
        UpdateAdeUndoButton();
        RevealSelection();
    }

    private void OnAdeUndoViewMove(object sender, RoutedEventArgs e)
    {
        if (!_adeViewUndoStack.TryPop(out var changes)) return;
        _adeViewRedoStack.Push(Snapshot(changes.Keys));
        AdeStatus.Text = UxText.Get("UxCode_Workbench_AdeViewUndoDone");
        RestorePositions(changes);
    }

    private void OnAdeRedoViewMove(object sender, RoutedEventArgs e)
    {
        if (!_adeViewRedoStack.TryPop(out var changes)) return;
        _adeViewUndoStack.Push(Snapshot(changes.Keys));
        AdeStatus.Text = UxText.Get("UxCode_Workbench_AdeViewRedoDone");
        RestorePositions(changes);
    }

    private void InitializeWorkbenchAuxiliaryButtonLabels()
    {
            var undoMoveText = UxText.Get("UxCode_Workbench_AdeUndoMove");
            AdeUndoMoveButton.Label = undoMoveText;
            Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(AdeUndoMoveButton, undoMoveText);
            var undoMoveHelp = UxText.Get("UxCode_Workbench_AdeUndoMoveHelp");
            ToolTipService.SetToolTip(AdeUndoMoveButton, undoMoveHelp);
            Microsoft.UI.Xaml.Automation.AutomationProperties.SetHelpText(AdeUndoMoveButton, undoMoveHelp);
            var redoMoveText = UxText.Get("UxCode_Workbench_AdeRedoMove");
            AdeRedoMoveButton.Label = redoMoveText;
            Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(AdeRedoMoveButton, redoMoveText);
            var redoMoveHelp = UxText.Get("UxCode_Workbench_AdeRedoMoveHelp");
            ToolTipService.SetToolTip(AdeRedoMoveButton, redoMoveHelp);
            Microsoft.UI.Xaml.Automation.AutomationProperties.SetHelpText(AdeRedoMoveButton, redoMoveHelp);
            Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(ClearSearchButton, UxText.Get("UxCode_Workbench_ClearSearchName"));
            Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(ClearHistoryButton, UxText.Get("UxCode_Workbench_ClearHistoryName"));
            Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(DeleteHistoryButton, UxText.Get("UxCode_Workbench_DeleteHistoryName"));
    }

    private void UpdateAdeUndoButton()
    {
        if (AdeUndoMoveButton is not null) AdeUndoMoveButton.IsEnabled = _adeViewUndoStack.Count > 0;
        if (AdeRedoMoveButton is not null) AdeRedoMoveButton.IsEnabled = _adeViewRedoStack.Count > 0;
    }

    private void SaveAdeCanvasPositions()
    {
        if (!_adePositionStore.Save(_adeGraphDigest, _adeManualPositions))
            AdeStatus.Text = UxText.Get("UxCode_Workbench_NodeLayoutFailed");
        UpdateInheritedLayout();
    }
}
