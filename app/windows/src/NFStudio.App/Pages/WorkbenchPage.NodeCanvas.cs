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

/// <summary>P17 first slice: deterministic read-only auto layout of the ADE graph nodes, arranged by depth left-to-right.</summary>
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
    private readonly Stack<(string NodeId, NodeCanvasPoint? Before)> _adeViewUndoStack = new();
    private readonly Stack<(string NodeId, NodeCanvasPoint? After)> _adeViewRedoStack = new();

    private void RenderAdeCanvas()
    {
        if (AdeGraphCanvas is null) return;
        AdeGraphCanvas.Children.Clear();
        _adeEdgeLines.Clear();
        _adeButtonById.Clear();
        _adeGuideVertical = null;
        _adeGuideHorizontal = null;
        if (_adeView.Count == 0) { AdeGraphCanvas.Width = 0; AdeGraphCanvas.Height = 0; return; }
        var maxRight = 0.0;
        var maxBottom = 0.0;
        var rowByDepth = new Dictionary<int, int>();
        foreach (var node in _adeView)
        {
            var depth = Math.Clamp(node.Depth, 0, 6);
            var row = rowByDepth.TryGetValue(depth, out var next) ? next : 0;
            rowByDepth[depth] = row + 1;
            var button = new Button
            {
                Content = node.Type + " · " + node.Label,
                Width = AdeCardWidth,
                Height = AdeCardHeight,
                Padding = new Thickness(8, 4, 8, 4),
                HorizontalContentAlignment = HorizontalAlignment.Left,
                VerticalContentAlignment = VerticalAlignment.Center,
                Tag = _adeView.IndexOf(node),
            };
            var moveHint = UxText.Get("UxCode_Workbench_NodeCanvasKeyboardHint");
            var relation = AdeRelationSummary(node.NodeId);
            var canvasHelp = node.Ref + relation + " · " + moveHint;
            ToolTipService.SetToolTip(button, node.Type + " · " + node.Label + "\n" + canvasHelp);
            AutomationProperties.SetName(button, node.Type + " · " + node.Label);
            AutomationProperties.SetAutomationId(button, "AdeCanvasNode_" + _adeView.IndexOf(node));
            AutomationProperties.SetHelpText(button, canvasHelp);
            button.Click += OnAdeCanvasNodeClick;
            button.KeyDown += OnAdeCanvasNodeKeyDown;
            button.PointerPressed += OnAdeCanvasNodePointerPressed;
            button.PointerMoved += OnAdeCanvasNodePointerMoved;
            button.PointerReleased += OnAdeCanvasNodePointerReleased;
            button.PointerCaptureLost += OnAdeCanvasNodePointerCaptureLost;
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

    private void CreateAdeGuides()
    {
        _adeGuideVertical = new Rectangle { Width = 1, Height = 1, IsHitTestVisible = false, Visibility = Visibility.Collapsed, Fill = new SolidColorBrush(Microsoft.UI.Colors.Orange) };
        _adeGuideHorizontal = new Rectangle { Width = 1, Height = 1, IsHitTestVisible = false, Visibility = Visibility.Collapsed, Fill = new SolidColorBrush(Microsoft.UI.Colors.Orange) };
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
        foreach (var pair in _adeButtonById)
            AutomationProperties.SetItemStatus(pair.Value, pair.Key == selectedId ? selectedText : "");
    }

    /// <summary>P15/P18: directed edges stop at card borders and show a small arrowhead; the ADE list names every edge.</summary>
    private void RenderAdeEdgeLines()
    {
        foreach (var old in _adeEdgeLines) AdeGraphCanvas.Children.Remove(old);
        _adeEdgeLines.Clear();
        foreach (var edge in _adeEdges)
        {
            if (!_adeButtonById.TryGetValue(edge.From, out var from) || !_adeButtonById.TryGetValue(edge.To, out var to)) continue;
            var sx = Canvas.GetLeft(from) + from.Width / 2;
            var sy = Canvas.GetTop(from) + from.Height / 2;
            var tx = Canvas.GetLeft(to) + to.Width / 2;
            var ty = Canvas.GetTop(to) + to.Height / 2;
            var dx = tx - sx;
            var dy = ty - sy;
            var dist = Math.Sqrt(dx * dx + dy * dy);
            if (dist < 1) continue;
            var ux = dx / dist;
            var uy = dy / dist;
            var x1 = sx + ux * EdgeBorderDistance(ux, uy, from.Width, from.Height);
            var y1 = sy + uy * EdgeBorderDistance(ux, uy, from.Width, from.Height);
            var x2 = tx - ux * EdgeBorderDistance(ux, uy, to.Width, to.Height);
            var y2 = ty - uy * EdgeBorderDistance(ux, uy, to.Width, to.Height);
            var baseX = x2 - ux * 8;
            var baseY = y2 - uy * 8;
            var sideX = -uy * 4;
            var sideY = ux * 4;
            AddAdeEdgeSegment(x1, y1, x2, y2);
            AddAdeEdgeSegment(x2, y2, baseX + sideX, baseY + sideY);
            AddAdeEdgeSegment(x2, y2, baseX - sideX, baseY - sideY);
        }
    }


    // Extracted to keep the member block under the internal quality ratchet.
    private void AddAdeEdgeSegment(double x1, double y1, double x2, double y2)
    {
        var line = new Line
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
        foreach (var child in AdeGraphCanvas.Children)
        {
            if (child is not Button other || ReferenceEquals(other, moving)) continue;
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
        if (sender is Button { Tag: int index } && index >= 0 && index < _adeView.Count)
            AdeGraphList.SelectedIndex = index;
    }

    private void OnAdeCanvasNodeKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (sender is not Button { Tag: int index } button || index < 0 || index >= _adeView.Count) return;
        var step = 20.0;
        var dx = e.Key == VirtualKey.Left ? -step : e.Key == VirtualKey.Right ? step : 0;
        var dy = e.Key == VirtualKey.Up ? -step : e.Key == VirtualKey.Down ? step : 0;
        if (dx == 0 && dy == 0) return;
        var x = Math.Max(0, Canvas.GetLeft(button) + dx);
        var y = Math.Max(0, Canvas.GetTop(button) + dy);
        Canvas.SetLeft(button, x);
        Canvas.SetTop(button, y);
        PushAdeViewUndo(_adeView[index].NodeId);
        _adeManualPositions[_adeView[index].NodeId] = new NodeCanvasPoint(x, y);
        SaveAdeCanvasPositions();
        RenderAdeEdgeLines();
        e.Handled = true;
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
        button.CapturePointer(e.Pointer);
    }

    private void OnAdeCanvasNodePointerMoved(object sender, PointerRoutedEventArgs e)
    {
        if (!ReferenceEquals(sender, _adeDragButton) || e.Pointer.PointerId != _adeDragPointerId) return;
        var pos = e.GetCurrentPoint(AdeGraphCanvas).Position;
        var dx = pos.X - _adeDragStart.X;
        var dy = pos.Y - _adeDragStart.Y;
        if (Math.Abs(dx) > 2 || Math.Abs(dy) > 2) _adeDragMoved = true;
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
        Canvas.SetLeft(_adeDragButton, nx);
        Canvas.SetTop(_adeDragButton, ny);
        RenderAdeEdgeLines();
        ShowAdeGuide(_adeGuideVertical, guideX, AdeGraphCanvas.Width, AdeGraphCanvas.Height, true);
        ShowAdeGuide(_adeGuideHorizontal, guideY, AdeGraphCanvas.Width, AdeGraphCanvas.Height, false);
        e.Handled = true;
    }

    private void OnAdeCanvasNodePointerReleased(object sender, PointerRoutedEventArgs e)
    {
        if (!ReferenceEquals(sender, _adeDragButton) || e.Pointer.PointerId != _adeDragPointerId) return;
        var button = _adeDragButton;
        button.ReleasePointerCapture(e.Pointer);
        if (_adeDragMoved && button.Tag is int index && index >= 0 && index < _adeView.Count)
        {
            PushAdeViewUndo(_adeView[index].NodeId);
            _adeManualPositions[_adeView[index].NodeId] = new NodeCanvasPoint(Canvas.GetLeft(button), Canvas.GetTop(button));
            SaveAdeCanvasPositions();
        }
        e.Handled = _adeDragMoved;
        HideAdeGuides();
        _adeDragButton = null;
        _adeDragPointerId = 0;
        _adeDragMoved = false;
    }

    private void OnAdeCanvasNodePointerCaptureLost(object sender, PointerRoutedEventArgs e)
    {
        if (ReferenceEquals(sender, _adeDragButton)) { HideAdeGuides(); _adeDragButton = null; _adeDragPointerId = 0; _adeDragMoved = false; }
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
        var labelById = new Dictionary<string, string>();
        foreach (var node in _adeNodes) labelById[node.NodeId] = node.Label;
        var parts = new List<string>();
        foreach (var edge in _adeEdges)
        {
            var kind = AdeRelationText(edge.Kind);
            if (edge.From == nodeId)
                parts.Add(UxText.Format("UxCode_Workbench_AdeRelOutFormat", kind, labelById.GetValueOrDefault(edge.To) ?? edge.To));
            else if (edge.To == nodeId)
                parts.Add(UxText.Format("UxCode_Workbench_AdeRelInFormat", labelById.GetValueOrDefault(edge.From) ?? edge.From, kind));
        }
        return parts.Count == 0 ? "" : " — " + UxText.Get("UxCode_Workbench_AdeRelPrefix") + string.Join("; ", parts);
    }

    private void ResetAdeCanvasLayout()
    {
        _adeManualPositions.Clear();
        _adeViewUndoStack.Clear();
        _adeViewRedoStack.Clear();
        _adePositionStore.ClearAll();
        RenderAdeCanvas();
        UpdateAdeUndoButton();
    }

    private void PushAdeViewUndo(string nodeId)
    {
        var before = _adeManualPositions.TryGetValue(nodeId, out var old) ? old : (NodeCanvasPoint?)null;
        _adeViewUndoStack.Push((nodeId, before));
        _adeViewRedoStack.Clear();
        UpdateAdeUndoButton();
    }

    private NodeCanvasPoint? CurrentAdeViewPosition(string nodeId) =>
        _adeManualPositions.TryGetValue(nodeId, out var point) ? point : null;

    /// <summary>P19: per-move view undo, separate from content Ctrl+Z.</summary>
    private void OnAdeUndoViewMove(object sender, RoutedEventArgs e)
    {
        if (_adeViewUndoStack.Count == 0) return;
        var (nodeId, before) = _adeViewUndoStack.Pop();
        _adeViewRedoStack.Push((nodeId, CurrentAdeViewPosition(nodeId)));
        if (before.HasValue) _adeManualPositions[nodeId] = before.Value;
        else _adeManualPositions.Remove(nodeId);
        SaveAdeCanvasPositions();
        RenderAdeCanvas();
        UpdateAdeUndoButton();
        SetStatus(UxText.Get("UxCode_Workbench_AdeViewUndoDone"));
    }

    /// <summary>P19: redo is also a pure view action; it never re-enters content history.</summary>
    private void OnAdeRedoViewMove(object sender, RoutedEventArgs e)
    {
        if (_adeViewRedoStack.Count == 0) return;
        var (nodeId, after) = _adeViewRedoStack.Pop();
        _adeViewUndoStack.Push((nodeId, CurrentAdeViewPosition(nodeId)));
        if (after.HasValue) _adeManualPositions[nodeId] = after.Value;
        else _adeManualPositions.Remove(nodeId);
        SaveAdeCanvasPositions();
        RenderAdeCanvas();
        UpdateAdeUndoButton();
        SetStatus(UxText.Get("UxCode_Workbench_AdeViewRedoDone"));
    }

    private void InitializeWorkbenchAuxiliaryButtonLabels()
    {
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
        if (string.IsNullOrWhiteSpace(_adeGraphDigest)) return;
        _adePositionStore.Save(_adeGraphDigest, _adeManualPositions);
    }
}
