using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using NFStudio.App.Core;

namespace NFStudio.App.Pages;

public sealed partial class WorkbenchPage
{
    private readonly Dictionary<string, (string Type, string Ref, NodeCanvasPoint Position)> _previousPositions = new();

    private void RememberPreviousLayout(bool sameDocument)
    {
        _previousPositions.Clear();
        if (!sameDocument) return;
        foreach (var (id, point) in _adeManualPositions)
            if (_nodeById.TryGetValue(id, out var node)) _previousPositions[id] = (node.Type, node.Ref, point);
    }

    private IEnumerable<string> Inheritable() => _previousPositions.Keys.Where(id =>
        !_adeManualPositions.ContainsKey(id) && _nodeById.TryGetValue(id, out var node)
        && node.Type == _previousPositions[id].Type && node.Ref == _previousPositions[id].Ref);

    private void UpdateInheritedLayout()
    {
        var count = Inheritable().Count();
        NodeInherit.Visibility = count > 0 && _focusedNode == null ? Visibility.Visible : Visibility.Collapsed;
        NodeInherit.Label = UxText.Format("UxCode_Workbench_NodeInherit", count);
        AutomationProperties.SetName(NodeInherit, NodeInherit.Label);
        NodeArrange.IsEnabled = _adeManualPositions.Count > 0;
    }

    private void OnInheritNodes(object sender, RoutedEventArgs e)
    {
        var keys = Inheritable().ToArray();
        if (keys.Length == 0) return;
        PushAdeViewUndo(keys);
        foreach (var id in keys) _adeManualPositions[id] = _previousPositions[id].Position;
        AdeStatus.Text = UxText.Get("UxCode_Workbench_NodeRestored");
        SaveAdeCanvasPositions();
        RenderAdeCanvas();
        BuildOverview();
    }

    private void OnArrangeNodes(object sender, RoutedEventArgs e) => ResetAdeCanvasLayout();

    private void BrowseNearby(Button origin, int dx, int dy)
    {
        var best = double.PositiveInfinity;
        Button? target = null;
        foreach (var candidate in _adeButtonById.Values)
        {
            var x = Canvas.GetLeft(candidate) - Canvas.GetLeft(origin);
            var y = Canvas.GetTop(candidate) - Canvas.GetTop(origin);
            var forward = x * dx + y * dy;
            var score = forward + 2 * Math.Abs(x * dy - y * dx);
            if (forward <= 0 || score >= best) continue;
            target = candidate;
            best = score;
        }
        if (target?.Tag is not int index) return;
        AdeGraphList.SelectedIndex = index;
        target.Focus(FocusState.Keyboard);
    }

    private void OnMoveNode(object sender, RoutedEventArgs e)
    {
        if (_focusedNode != null) return;
        if (_placing) { CommitMove(); return; }
        if (_adeDragButton != null || SelectedNode is not { } node || !_adeButtonById.TryGetValue(node.NodeId, out var button)) return;
        _placing = true;
        _adeDragButton = button;
        _adeDragStartLeft = Canvas.GetLeft(button);
        _adeDragStartTop = Canvas.GetTop(button);
        NodeMove.Label = UxText.Get("UxCode_Workbench_NodePlace");
        AutomationProperties.SetName(NodeMove, NodeMove.Label);
        NodeMoveHint.Text = UxText.Get("UxCode_Workbench_NodeMoving");
        RevealSelection(true);
    }

    private void OnMapTapped(object sender, TappedRoutedEventArgs e)
    {
        if (!_placing || _adeDragButton is not { } button || !ReferenceEquals(e.OriginalSource, AdeGraphCanvas)) return;
        var pos = e.GetPosition(AdeGraphCanvas);
        PreviewMove(button, pos.X - AdeCardWidth / 2, pos.Y - AdeCardHeight / 2);
        CommitMove();
    }

    private void PreviewMove(Button button, double x, double y)
    {
        var point = NodeCanvasPositionStore.Normalize(new(x, y));
        Canvas.SetLeft(button, point.X);
        Canvas.SetTop(button, point.Y);
        Canvas.SetZIndex(button, 5);
        AdeGraphCanvas.Width = Math.Max(AdeGraphCanvas.Width, point.X + AdeCardWidth + AdeLayoutPad);
        AdeGraphCanvas.Height = Math.Max(AdeGraphCanvas.Height, point.Y + AdeCardHeight + AdeLayoutPad);
        if (button.Tag is int index && _links.TryGetValue(_adeView[index].NodeId, out var edges))
            foreach (var edge in edges) DrawEdge(edge);
    }

    private void EndMove(Button button)
    {
        _adeDragButton = null;
        _adeDragMoved = _placing = false;
        _adeDragPointerId = 0;
        HideAdeGuides();
        NodeMove.Label = UxText.Get("UxCode_Workbench_NodeMove");
        AutomationProperties.SetName(NodeMove, NodeMove.Label);
        NodeMoveHint.Text = UxText.Get(_focusedNode == null ? "UxCode_Workbench_NodeCanvasKeyboardHint" : "UxCode_Workbench_NodeFocusHelp");
        if (button.Tag is int index && index < _adeView.Count)
        {
            var id = _adeView[index].NodeId;
            var related = SelectedNode is { } current && _links.TryGetValue(current.NodeId, out var edges)
                && edges.Any(edge => edge.From == id || edge.To == id);
            Canvas.SetZIndex(button, index == AdeGraphList.SelectedIndex ? 3 : related ? 2 : 1);
        }
        AdeGraphCanvas.Width = _adeButtonById.Values.Max(b => Canvas.GetLeft(b)) + AdeCardWidth + AdeLayoutPad;
        AdeGraphCanvas.Height = _adeButtonById.Values.Max(b => Canvas.GetTop(b)) + AdeCardHeight + AdeLayoutPad;
        DrawGroup();
    }

    private bool CancelAdeMove()
    {
        ClearPendingMove();
        if (_adeDragButton is not { } button) return false;
        PreviewMove(button, _adeDragStartLeft, _adeDragStartTop);
        EndMove(button);
        button.ReleasePointerCaptures();
        return true;
    }

    private void CommitMove()
    {
        if (_adeDragButton is not { Tag: int index } button) return;
        var point = new NodeCanvasPoint(Canvas.GetLeft(button), Canvas.GetTop(button));
        EndMove(button);
        if (point == new NodeCanvasPoint(_adeDragStartLeft, _adeDragStartTop)) return;
        var id = _adeView[index].NodeId;
        PushAdeViewUndo(new[] { id });
        _adeManualPositions[id] = point;
        AdeStatus.Text = UxText.Format("UxCode_Workbench_NodeMoved", _adeView[index].Label, Math.Round(point.X), Math.Round(point.Y));
        SaveAdeCanvasPositions();
        BuildOverview();
        button.StartBringIntoView();
    }
}
