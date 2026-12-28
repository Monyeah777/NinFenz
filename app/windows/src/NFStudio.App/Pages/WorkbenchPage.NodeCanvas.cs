using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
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
    private readonly Dictionary<string, NodeCanvasPoint> _adeManualPositions = new();
    private readonly NodeCanvasPositionStore _adePositionStore = new();
    private Button? _adeDragButton;
    private uint _adeDragPointerId;
    private Windows.Foundation.Point _adeDragStart;
    private double _adeDragStartLeft;
    private double _adeDragStartTop;
    private bool _adeDragMoved;

    private void RenderAdeCanvas()
    {
        if (AdeGraphCanvas is null) return;
        AdeGraphCanvas.Children.Clear();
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
            ToolTipService.SetToolTip(button, node.Type + " · " + node.Label + "\n" + node.Ref + "\n" + moveHint);
            AutomationProperties.SetName(button, node.Type + " · " + node.Label);
            AutomationProperties.SetHelpText(button, node.Ref + " · " + moveHint);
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
            maxRight = Math.Max(maxRight, x + AdeCardWidth);
            maxBottom = Math.Max(maxBottom, y + AdeCardHeight);
        }
        AdeGraphCanvas.Width = maxRight + AdeLayoutPad;
        AdeGraphCanvas.Height = maxBottom + AdeLayoutPad;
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
        _adeManualPositions[_adeView[index].NodeId] = new NodeCanvasPoint(x, y);
        SaveAdeCanvasPositions();
        e.Handled = true;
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
        Canvas.SetLeft(_adeDragButton, Math.Max(0, _adeDragStartLeft + dx));
        Canvas.SetTop(_adeDragButton, Math.Max(0, _adeDragStartTop + dy));
        e.Handled = true;
    }

    private void OnAdeCanvasNodePointerReleased(object sender, PointerRoutedEventArgs e)
    {
        if (!ReferenceEquals(sender, _adeDragButton) || e.Pointer.PointerId != _adeDragPointerId) return;
        var button = _adeDragButton;
        button.ReleasePointerCapture(e.Pointer);
        if (_adeDragMoved && button.Tag is int index && index >= 0 && index < _adeView.Count)
        {
            _adeManualPositions[_adeView[index].NodeId] = new NodeCanvasPoint(Canvas.GetLeft(button), Canvas.GetTop(button));
            SaveAdeCanvasPositions();
        }
        e.Handled = _adeDragMoved;
        _adeDragButton = null;
        _adeDragPointerId = 0;
        _adeDragMoved = false;
    }

    private void OnAdeCanvasNodePointerCaptureLost(object sender, PointerRoutedEventArgs e)
    {
        if (ReferenceEquals(sender, _adeDragButton)) { _adeDragButton = null; _adeDragPointerId = 0; _adeDragMoved = false; }
    }

    private void ResetAdeCanvasLayout()
    {
        _adeManualPositions.Clear();
        _adePositionStore.ClearAll();
        RenderAdeCanvas();
    }

    private void SaveAdeCanvasPositions()
    {
        if (string.IsNullOrWhiteSpace(_adeGraphDigest)) return;
        _adePositionStore.Save(_adeGraphDigest, _adeManualPositions);
    }
}
