using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Shapes;
using Windows.System;
using Point = Windows.Foundation.Point;
using EdgePath = Microsoft.UI.Xaml.Shapes.Path;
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
    private const double AdeCardWidth = 208;
    private const double AdeCardHeight = 78;
    private const double AdeColumnGap = 70;
    private const double AdeRowGap = 18;
    private const double AdeLayoutPad = 16;
    private const double AdeSnapThreshold = 6;
    private bool _adeSnapEnabled = true;
    private List<WorkbenchGraphEdgeView> _adeEdges = new();
    private readonly Dictionary<string, int> _laneById = new();
    private readonly Dictionary<string, int> _incoming = new();
    private string? _paintedNode;
    private readonly Windows.UI.ViewManagement.AccessibilitySettings _nodeAccessibility = new();
    private readonly Dictionary<string, Button> _adeButtonById = new();
    private Rectangle? _adeGuideVertical;
    private Rectangle? _adeGuideHorizontal;
    private readonly Dictionary<string, NodeCanvasPoint> _adeManualPositions = new();
    private readonly NodeCanvasPositionStore _adePositionStore = new();
    private Button? _adeDragButton;
    private uint _adeDragPointerId;
    private long _pointerSequence;
    private Windows.Foundation.Point _adeDragStart;
    private double _adeDragStartLeft;
    private double _adeDragStartTop;
    private bool _adeDragMoved;
    private readonly Stack<Dictionary<string, NodeCanvasPoint?>> _adeViewUndoStack = new();
    private readonly Stack<Dictionary<string, NodeCanvasPoint?>> _adeViewRedoStack = new();
    private readonly Dictionary<WorkbenchGraphEdgeView, NodeConnector> _segments = new();
    private NodeConnector? _tracedLink;
    private readonly Dictionary<string, TextBlock> _markers = new();
    private readonly Dictionary<string, TextBlock> _captions = new();
    private bool _placing;
    private bool _moveFramePending;
    private (double X, double Y, bool Bypass)? _nextMove;

    private void RenderAdeCanvas()
    {
        if (AdeGraphCanvas is null) return;
        CancelAdeMove();
        AdeGraphCanvas.Children.Clear();
        _tracedLink = null;
        _markers.Clear();
        _segments.Clear();
        _paintedNode = null;
        _captions.Clear();
        _adeButtonById.Clear();
        _adeGuideVertical = null;
        _adeGuideHorizontal = null;
        if (_adeView.Count == 0) { AdeGraphCanvas.Width = 0; AdeGraphCanvas.Height = 0; return; }
        var maxRight = 0.0;
        var maxBottom = 0.0;
        var rowByDepth = new Dictionary<int, int>();
        var order = Enumerable.Range(0, _adeView.Count).OrderBy(i => _adeView[i].Type == "workspace" ? 0 :
            _links[_adeView[i].NodeId].Count == 0 ? 2 : 1);
        var columns = _adeView.Select(n => n.Depth).Distinct().Order().Select((d, i) => (d, i)).ToDictionary(v => v.d, v => v.i);
        foreach (var i in order)
        {
            var node = _adeView[i];
            var depth = columns[node.Depth];
            var row = rowByDepth.TryGetValue(depth, out var next) ? next : 0;
            rowByDepth[depth] = row + 1;
            var button = CreateNodeCard(node, i);
            var x = AdeLayoutPad + depth * (AdeCardWidth + AdeColumnGap);
            var y = AdeLayoutPad + row * (AdeCardHeight + AdeRowGap);
            if (_focusedNode == null && _adeManualPositions.TryGetValue(node.NodeId, out var manual)) { x = manual.X; y = manual.Y; }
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
        DrawGroup();
        CreateAdeGuides();
        UpdateAdeCanvasSelection();
    }

    private StackPanel CardContents(AdeGraphNode node)
    {
        var label = new TextBlock { FontSize = 11, FontWeight = Microsoft.UI.Text.FontWeights.SemiBold,
            VerticalAlignment = VerticalAlignment.Center, TextTrimming = TextTrimming.CharacterEllipsis };
        var marker = new TextBlock { FontSize = 11, VerticalAlignment = VerticalAlignment.Center,
            Foreground = NodeBrush("WbSecondary") };
        _captions[node.NodeId] = label;
        _markers[node.NodeId] = marker;
        var glyph = node.Type switch
        {
            "workspace" => "\uE80F", "block" => "\uE8A5", "module" => "\uE8B7",
            "claim" or "annotation" => "\uE90A", "dataset" or "table" => "\uE80A",
            "code" => "\uE943", _ => "\uE8A5",
        };
        var head = new Grid { ColumnSpacing = 6 };
        head.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        head.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
        head.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        var icon = new FontIcon { Glyph = glyph, FontSize = 13, Foreground = NodeRoleBrush(node) };
        Grid.SetColumn(label, 1);
        Grid.SetColumn(marker, 2);
        head.Children.Add(icon);
        head.Children.Add(label);
        head.Children.Add(marker);
        var content = new StackPanel { IsHitTestVisible = false, Spacing = 5 };
        content.Children.Add(head);
        content.Children.Add(new TextBlock { Text = node.Label, FontSize = 13, TextWrapping = TextWrapping.Wrap,
            MaxLines = 2, FontWeight = Microsoft.UI.Text.FontWeights.SemiBold, TextTrimming = TextTrimming.CharacterEllipsis });
        return content;
    }

    private Brush NodeRoleBrush(AdeGraphNode node) => NodeBrush(node.Type switch
    {
        "module" or "annotation" or "claim" => "WbNodeModule",
        "artifact" or "dataset" or "code" => "WbNodeFile",
        _ => "WbNodeAccent",
    });

    private Button CreateNodeCard(AdeGraphNode node, int index)
    {
        var button = new AdePointerCard
        {
            Content = CardContents(node), Width = AdeCardWidth, Height = AdeCardHeight, Padding = new Thickness(11, 8, 11, 6),
            HorizontalContentAlignment = HorizontalAlignment.Stretch, VerticalContentAlignment = VerticalAlignment.Top,
            Tag = index, CornerRadius = new CornerRadius(9), BorderBrush = AdeEdgeBrush(), UseSystemFocusVisuals = true
        };
        var moveHint = UxText.Get("UxCode_Workbench_NodeCanvasKeyboardHint");
        var relation = AdeRelationSummary(node.NodeId);
        var canvasHelp = node.Ref + relation + " · " + moveHint;
        ToolTipService.SetToolTip(button, NodeCaption(node) + " · " + node.Label + "\n" + canvasHelp);
        AutomationProperties.SetName(button, NodeCaption(node) + " · " + node.Label + " · " + UxText.Format("UxCode_Workbench_NodeCardCount", _links[node.NodeId].Count));
        AutomationProperties.SetPositionInSet(button, index + 1);
        AutomationProperties.SetSizeOfSet(button, _adeView.Count);
        AutomationProperties.SetAutomationId(button, "AdeCanvasNode_" + node.NodeId);
        AutomationProperties.SetHelpText(button, canvasHelp);
        button.Click += OnAdeCanvasNodeClick;
        button.PreviewKeyDown += OnAdeCanvasNodeKeyDown;
        button.AddHandler(PointerPressedEvent, new PointerEventHandler(OnAdeCanvasNodePointerPressed), true);
        button.AddHandler(PointerMovedEvent, new PointerEventHandler(OnAdeCanvasNodePointerMoved), true);
        button.AddHandler(PointerReleasedEvent, new PointerEventHandler(OnAdeCanvasNodePointerReleased), true);
        button.PointerCaptureLost += OnAdeCanvasNodePointerCaptureLost;
        button.PointerCanceled += OnAdeCanvasNodePointerCanceled;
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
        ClearLinkTrace();
        var selectedId = SelectedNode?.NodeId;
        // Only the previous and current neighborhoods change on selection.
        if (_paintedNode != null && _nodeById.ContainsKey(_paintedNode))
        {
            PaintNeighborhood(_paintedNode, false);
            if (selectedId != null) PaintNeighborhood(selectedId, true);
        }
        else
        {
            foreach (var id in _adeButtonById.Keys) PaintNode(id, false, false);
            if (selectedId != null) PaintNeighborhood(selectedId, true);
        }
        _paintedNode = selectedId;
    }

    private void PaintNeighborhood(string id, bool active)
    {
        foreach (var edge in _links[id])
        {
            var peer = edge.From == id ? edge.To : edge.From;
            if (_adeButtonById.ContainsKey(peer)) PaintNode(peer, false, active);
            if (_segments.TryGetValue(edge, out var connector)) EmphasizeEdge(connector, active);
        }
        PaintNode(id, active, false);
    }

    private void PaintNode(string id, bool selected, bool related)
    {
        if (!_adeButtonById.TryGetValue(id, out var card)) return;
        var node = _nodeById[id];
        var selectedText = UxText.Get("UxCode_Workbench_AdeNodeSelectedStatus");
        var dirty = _nodeDrafts.TryGetValue(id, out var draft) && draft.Before != draft.Text;
        var state = selected ? selectedText : related ? UxText.Get("UxCode_Workbench_NodeDirectHint") : "";
        if (_group.Contains(id)) state += " · " + UxText.Get("UxCode_Polish_InGroup");
        if (dirty) state = (state.Length == 0 ? "" : state + " · ") + UxText.Get("UxCode_Workbench_NodeDraftMark");
        AutomationProperties.SetItemStatus(card, state);
        card.BorderThickness = new Thickness(selected ? 2 : 1);
        card.Padding = selected ? new Thickness(10, 7, 10, 5) : new Thickness(11, 8, 11, 6);
        card.BorderBrush = selected || related ? NodeBrush("WbNodeAccent") : AdeEdgeBrush();
        card.Background = NodeBrush(selected ? "WbNodeTint" : "WbSurfaceCard");
        card.Foreground = NodeBrush("WbText");
        Canvas.SetZIndex(card, selected ? 3 : related ? 2 : 1);
        var count = _links[id].Count;
        _captions[id].Text = NodeCaption(node) + (dirty ? " · " + UxText.Get("UxCode_Workbench_NodeDraftMark") : "");
        _captions[id].Foreground = NodeRoleBrush(node);
        _markers[id].Text = selected ? "✓ " + selectedText : count == 0 ? "" : UxText.Format("UxCode_Workbench_NodeCardCount", count);
        if (_group.Contains(id)) _markers[id].Text = "▣ " + _markers[id].Text;
        _markers[id].Foreground = NodeBrush(selected ? "WbNodeAccent" : "WbSecondary");
    }

    private Brush NodeBrush(string key)
    {
        if (_nodeAccessibility.HighContrast)
        {
            var palette = new Windows.UI.ViewManagement.UISettings();
            return new SolidColorBrush(palette.UIElementColor(key is "WbSurfaceCard" or "WbNodeTint"
                ? Windows.UI.ViewManagement.UIElementType.Window : Windows.UI.ViewManagement.UIElementType.WindowText));
        }
        var dict = (ResourceDictionary)Resources.ThemeDictionaries[_layout.DarkTheme ? "Dark" : "Light"];
        return (Brush)dict[key];
    }

    // One visual per directed edge. Every drag updates the existing path in place.
    private sealed class NodeConnector
    {
        public readonly EdgePath Shape = new() { IsHitTestVisible = false, StrokeLineJoin = PenLineJoin.Round };
        public readonly PathFigure Route = new() { IsClosed = false, IsFilled = false };
        public readonly BezierSegment Entry = new();
        public readonly LineSegment Spine = new();
        public readonly BezierSegment Exit = new();
        public readonly PathFigure Arrow = new() { IsClosed = false, IsFilled = false };
        public readonly LineSegment Tip = new();
        public readonly LineSegment Wing = new();

        public NodeConnector()
        {
            Route.Segments.Add(Entry);
            Route.Segments.Add(Spine);
            Route.Segments.Add(Exit);
            Arrow.Segments.Add(Tip);
            Arrow.Segments.Add(Wing);
            var geometry = new PathGeometry();
            geometry.Figures.Add(Route);
            geometry.Figures.Add(Arrow);
            Shape.Data = geometry;
        }

        public void Head(Point end, double ux, double uy)
        {
            Arrow.StartPoint = new(end.X - ux * 7 - uy * 3.5, end.Y - uy * 7 + ux * 3.5);
            Tip.Point = end;
            Wing.Point = new(end.X - ux * 7 + uy * 3.5, end.Y - uy * 7 - ux * 3.5);
        }
    }

    private void RenderAdeEdgeLines()
    {
        foreach (var connector in _segments.Values) AdeGraphCanvas.Children.Remove(connector.Shape);
        _segments.Clear();
        _laneById.Clear();
        var lane = 0;
        foreach (var (id, button) in _adeButtonById)
            if (_links[id].Any(e => e.From == id)) _laneById[id] = lane++ % 4;
        _paintedNode = null;
        foreach (var edge in _adeEdges) DrawEdge(edge);
    }

    private void EmphasizeEdge(NodeConnector connector, bool active)
    {
        connector.Shape.Stroke = active ? NodeBrush("WbNodeAccent") : AdeEdgeBrush();
        connector.Shape.StrokeThickness = active ? 2.4 : 1.2;
        Canvas.SetZIndex(connector.Shape, active ? 0 : -1);
    }

    private void ClearLinkTrace()
    {
        if (_tracedLink == null) return;
        EmphasizeEdge(_tracedLink, true);
        _tracedLink = null;
    }

    private void TraceLink(WorkbenchGraphEdgeView edge, bool active)
    {
        if (!_segments.TryGetValue(edge, out var path)) return;
        if (!active && path != _tracedLink) return;
        ClearLinkTrace();
        if (!active || SelectedNode is not { } node || (node.NodeId != edge.From && node.NodeId != edge.To)) return;
        _tracedLink = path;
        path.Shape.Stroke = NodeBrush("WbText");
        path.Shape.StrokeThickness = 3.2;
        Canvas.SetZIndex(path.Shape, 1);
    }

    private void DrawEdge(WorkbenchGraphEdgeView edge)
    {
        if (!_adeButtonById.TryGetValue(edge.From, out var from) || !_adeButtonById.TryGetValue(edge.To, out var to)) return;
        if (!_segments.TryGetValue(edge, out var connector))
        {
            _segments[edge] = connector = new NodeConnector();
            EmphasizeEdge(connector, false);
            AdeGraphCanvas.Children.Add(connector.Shape);
        }
        var sx = Canvas.GetLeft(from) + from.Width / 2;
        var sy = Canvas.GetTop(from) + from.Height / 2;
        var tx = Canvas.GetLeft(to) + to.Width / 2;
        var ty = Canvas.GetTop(to) + to.Height / 2;
        var dx = tx - sx;
        var dy = ty - sy;
        var separated = Math.Abs(dx) >= AdeCardWidth + 2 || Math.Abs(dy) >= AdeCardHeight + 2;
        connector.Shape.Visibility = separated ? Visibility.Visible : Visibility.Collapsed;
        if (!separated) return;
        if (RouteManually(edge, connector, from, to, sx, sy, tx, ty)) return;
        if (Math.Abs(dx) >= AdeCardWidth + 12)
        {
            var direction = Math.Sign(dx);
            var lane = _laneById.GetValueOrDefault(edge.From);
            var offset = _incoming.GetValueOrDefault(edge.To) > 1 ? (lane - 1.5) * 8 : 0;
            var start = new Point(sx + direction * from.Width / 2, sy);
            var end = new Point(tx - direction * to.Width / 2, ty + offset);
            var rail = start.X + (end.X - start.X) * (0.29 + lane * 0.14);
            RouteAcross(connector, start, end, rail);
            connector.Head(end, direction, 0);
            return;
        }
        if (Math.Abs(dy) > AdeCardHeight * 1.8 && Math.Abs(dx) < AdeCardWidth / 2)
        {
            var x = Math.Max(sx, tx) + from.Width / 2 + 12;
            var end = new Point(tx + to.Width / 2, ty);
            RouteAcross(connector, new(sx + from.Width / 2, sy), end, x);
            connector.Head(end, -1, 0);
            return;
        }
        var dist = Math.Sqrt(dx * dx + dy * dy);
        var ux = dx / dist;
        var uy = dy / dist;
        var d = EdgeBorderDistance(ux, uy, from.Width, from.Height);
        var a = new Point(sx + ux * d, sy + uy * d);
        var b = new Point(tx - ux * d, ty - uy * d);
        connector.Route.StartPoint = connector.Entry.Point1 = connector.Entry.Point2 = connector.Entry.Point3 = a;
        connector.Spine.Point = connector.Exit.Point1 = connector.Exit.Point2 = connector.Exit.Point3 = b;
        connector.Head(b, ux, uy);
    }

    private static void RouteAcross(NodeConnector path, Point start, Point end, double rail)
    {
        var bend = Math.Clamp((end.Y - start.Y) / 2, -18, 18);
        path.Route.StartPoint = start;
        path.Entry.Point1 = path.Entry.Point2 = new(rail, start.Y);
        path.Entry.Point3 = new(rail, start.Y + bend);
        path.Spine.Point = new(rail, end.Y - bend);
        path.Exit.Point1 = path.Exit.Point2 = new(rail, end.Y);
        path.Exit.Point3 = end;
    }

    /// <summary>WCAG 1.4.11: WbControlOutline is theme-specific and >=3:1 on all Workbench surfaces; fallback is opaque slate.</summary>
    private Brush AdeEdgeBrush()
    {
        if (_nodeAccessibility.HighContrast) return NodeBrush("WbText");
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
        ReadOnlySpan<double> mine = [proposed, proposed + size / 2, proposed + size];
        var best = AdeSnapThreshold + 1;
        var bestOffset = 0.0;
        foreach (var other in _adeButtonById.Values)
        {
            if (ReferenceEquals(other, moving)) continue;
            var at = horizontal ? Canvas.GetLeft(other) : Canvas.GetTop(other);
            var otherSize = horizontal ? other.Width : other.Height;
            ReadOnlySpan<double> theirs = [at, at + otherSize / 2, at + otherSize];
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
        if (vertical) { guide.Width = 2; guide.Height = canvasHeight; Canvas.SetLeft(guide, coordinate); Canvas.SetTop(guide, 0); }
        else { guide.Width = canvasWidth; guide.Height = 2; Canvas.SetLeft(guide, 0); Canvas.SetTop(guide, coordinate); }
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
        _pointerSequence++;
        _adeDragPointerId = e.Pointer.PointerId;
        _dragLimitX = NodeViewport.ScrollableWidth;
        _dragLimitY = NodeViewport.ScrollableHeight;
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
        if (!_placing && Math.Max(Math.Abs(dx), Math.Abs(dy)) * NodeViewport.ZoomFactor > 4) _adeDragMoved = true;
        if (!_adeDragMoved || _focusedNode != null) return;
        _nextMove = (dx, dy, e.KeyModifiers.HasFlag(VirtualKeyModifiers.Shift));
        _edgePointer = e.GetCurrentPoint(NodeViewport).Position;
        _edgeBypass = e.KeyModifiers.HasFlag(VirtualKeyModifiers.Shift);
        if (!_moveFramePending)
        {
            _moveFramePending = true;
            CompositionTarget.Rendering += OnMoveFrame;
        }
        e.Handled = true;
    }

    private void OnMoveFrame(object? sender, object e)
    {
        FlushPendingMove();
        ScrollDragEdge();
    }

    private void ClearPendingMove()
    {
        if (_moveFramePending) CompositionTarget.Rendering -= OnMoveFrame;
        _moveFramePending = false;
        _nextMove = null;
    }

    private void FlushPendingMove()
    {
        var latest = _nextMove;
        ClearPendingMove();
        if (latest is not { } delta || _adeDragButton == null) return;
        var nx = Math.Max(0, _adeDragStartLeft + delta.X);
        var ny = Math.Max(0, _adeDragStartTop + delta.Y);
        var guideX = double.NaN;
        var guideY = double.NaN;
        if (_adeSnapEnabled && !delta.Bypass)
        {
            nx = SnapAdeCanvasAxis(_adeDragButton, nx, true, out guideX);
            ny = SnapAdeCanvasAxis(_adeDragButton, ny, false, out guideY);
        }
        PreviewMove(_adeDragButton, nx, ny);
        var aligned = (double.IsFinite(guideX), double.IsFinite(guideY)) switch
        {
            (true, true) => UxText.Get("UxCode_Polish_Both"),
            (true, false) => UxText.Get("UxCode_Polish_Vertical"),
            (false, true) => UxText.Get("UxCode_Polish_Horizontal"),
            _ => UxText.Get("UxCode_Workbench_NodeMoving")
        };
        if (NodeMoveHint.Text != aligned) NodeMoveHint.Text = aligned;
        ShowAdeGuide(_adeGuideVertical, guideX, AdeGraphCanvas.Width, AdeGraphCanvas.Height, true);
        ShowAdeGuide(_adeGuideHorizontal, guideY, AdeGraphCanvas.Width, AdeGraphCanvas.Height, false);
    }

    private void OnAdeCanvasNodePointerReleased(object sender, PointerRoutedEventArgs e)
    {
        if (!ReferenceEquals(sender, _adeDragButton) || e.Pointer.PointerId != _adeDragPointerId) return;
        var button = _adeDragButton;
        var moved = _adeDragMoved;
        if (moved && _focusedNode == null)
        {
            var final = e.GetCurrentPoint(AdeGraphCanvas).Position;
            _nextMove = (final.X - _adeDragStart.X, final.Y - _adeDragStart.Y, e.KeyModifiers.HasFlag(VirtualKeyModifiers.Shift));
            FlushPendingMove();
            CommitMove();
        }
        else
        {
            _adeDragButton = null;
            _adeDragPointerId = 0;
            _adeDragMoved = false;
        }
        button.ReleasePointerCapture(e.Pointer);
        if (!moved) OnAdeCanvasNodeClick(button, e);
        e.Handled = true;
    }

    private void OnAdeCanvasNodePointerCanceled(object sender, PointerRoutedEventArgs e)
    {
        if (!_placing && ReferenceEquals(sender, _adeDragButton) && e.Pointer.PointerId == _adeDragPointerId)
            CancelAdeMove();
    }

    private void OnAdeCanvasNodePointerCaptureLost(object sender, PointerRoutedEventArgs e)
    {
        if (_placing || !ReferenceEquals(sender, _adeDragButton)) return;
        var id = e.Pointer.PointerId;
        var sequence = _pointerSequence;
        // Button can release capture inside its own PointerReleased class handler.
        DispatcherQueue.TryEnqueue(() =>
        {
            if (!_placing && sequence == _pointerSequence && id == _adeDragPointerId && ReferenceEquals(sender, _adeDragButton))
                CancelAdeMove();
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
        if (links.Count > 5) return " · " + UxText.Format("UxCode_Workbench_NodeCardCount", links.Count);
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
        BuildOverview();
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
        BuildOverview();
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

    private void OnRetryLayout(object sender, RoutedEventArgs e)
    {
        SaveAdeCanvasPositions();
        if (RetryLayout.Visibility == Visibility.Collapsed) AdeStatus.Text = UxText.Get("UxCode_Polish_LayoutSaved");
    }

    private void SaveAdeCanvasPositions()
    {
        var saved = _adePositionStore.Save(_adeGraphDigest, _adeManualPositions);
        RetryLayout.Visibility = saved ? Visibility.Collapsed : Visibility.Visible;
        RetryLayout.Content = UxText.Get("UxCode_Polish_RetryLayout");
        AutomationProperties.SetName(RetryLayout, (string)RetryLayout.Content);
        if (!saved)
            AdeStatus.Text = UxText.Get("UxCode_Workbench_NodeLayoutFailed");
        UpdateInheritedLayout();
    }
}
