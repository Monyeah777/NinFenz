using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Point = Windows.Foundation.Point;
using NFStudio.App.Core.Domain.Workbench;

namespace NFStudio.App.Pages;

public sealed partial class WorkbenchPage
{
    private readonly Dictionary<WorkbenchGraphEdgeView, int> _routeOffsets = new();

    private bool RouteManually(WorkbenchGraphEdgeView edge, NodeConnector connector, Button from, Button to,
        double sx, double sy, double tx, double ty)
    {
        if (_routeOffsets.TryGetValue(edge, out var offsetX))
        {
            var direction = offsetX < 0 ? -1 : 1;
            var end = new Point(tx + direction * to.Width / 2, ty);
            var rail = direction < 0 ? Math.Min(sx, tx) - from.Width / 2 + offsetX
                : Math.Max(sx, tx) + from.Width / 2 + offsetX;
            rail = Math.Clamp(rail, 2, Math.Max(2, AdeGraphCanvas.Width - 2));
            if (Math.Abs(ty - sy) >= AdeCardHeight && (rail - end.X) * direction > 1)
            {
                RouteAcross(connector, new(sx + direction * from.Width / 2, sy), end, rail);
                connector.Head(end, -direction, 0);
                return true;
            }
        }
        return false;
    }

    private void AddRoutingMenu(Button link, WorkbenchGraphEdgeView edge)
    {
        var menu = new MenuFlyout();
        void Option(string label, int offset)
        {
            var item = new MenuFlyoutItem { Text = label };
            AutomationProperties.SetName(item, label);
            item.Click += (_, _) =>
            {
                if (!_adeButtonById.TryGetValue(edge.From, out var from) || !_adeButtonById.TryGetValue(edge.To, out var to)) return;
                if (offset == 0) _routeOffsets.Remove(edge);
                else
                {
                    if (Math.Abs(Canvas.GetTop(from) - Canvas.GetTop(to)) < AdeCardHeight)
                    {
                        AdeStatus.Text = UxText.Get("UxCode_Polish_RouteSpace");
                        return;
                    }
                    _routeOffsets[edge] = offset;
                }
                DrawEdge(edge);
                AdeStatus.Text = label + " · " + UxText.Get("UxCode_Polish_LocalRoute");
            };
            menu.Items.Add(item);
        }
        Option(UxText.Get("UxCode_Polish_Left"), -32);
        Option(UxText.Get("UxCode_Polish_Right"), 32);
        Option(UxText.Get("UxCode_Polish_Auto"), 0);
        link.ContextFlyout = menu;
        AutomationProperties.SetHelpText(link, UxText.Get("UxCode_Polish_RouteHelp"));
    }

    // Only scroll inside the extent that existed on pointer-down. A stationary pointer cannot grow the canvas.
    private double _dragLimitX, _dragLimitY;
    private Windows.Foundation.Point _edgePointer;
    private bool _edgeBypass;

    private void ScrollDragEdge()
    {
        if (_placing || !_adeDragMoved || _adeDragButton == null || _focusedNode != null) return;
        static double Step(double point, double extent) =>
            point < 32 ? -Math.Min(12, (32 - point) / 2) : point > extent - 32 ? Math.Min(12, (point - extent + 32) / 2) : 0;

        var x = NodeViewport.HorizontalOffset;
        var y = NodeViewport.VerticalOffset;
        var nextX = Math.Clamp(x + Step(_edgePointer.X, NodeViewport.ViewportWidth), 0, _dragLimitX);
        var nextY = Math.Clamp(y + Step(_edgePointer.Y, NodeViewport.ViewportHeight), 0, _dragLimitY);
        if (Math.Abs(nextX - x) < 0.5 && Math.Abs(nextY - y) < 0.5) return;
        if (!NodeViewport.ChangeView(nextX, nextY, null, true)) return;
        var scale = NodeViewport.ZoomFactor;
        _nextMove = ((_edgePointer.X + nextX) / scale - _adeDragStart.X,
            (_edgePointer.Y + nextY) / scale - _adeDragStart.Y, _edgeBypass);
        _moveFramePending = true;
        Microsoft.UI.Xaml.Media.CompositionTarget.Rendering += OnMoveFrame;
    }
}
