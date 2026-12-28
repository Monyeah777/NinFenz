using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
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
            ToolTipService.SetToolTip(button, node.Type + " · " + node.Label + "\n" + node.Ref);
            AutomationProperties.SetName(button, node.Type + " · " + node.Label);
            AutomationProperties.SetHelpText(button, node.Ref);
            button.Click += OnAdeCanvasNodeClick;
            var x = AdeLayoutPad + depth * (AdeCardWidth + AdeColumnGap);
            var y = AdeLayoutPad + row * (AdeCardHeight + AdeRowGap);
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
}
