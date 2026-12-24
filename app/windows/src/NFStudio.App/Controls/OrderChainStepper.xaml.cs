using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core.Domain.Orders;

namespace NFStudio.App.Controls;

/// <summary>UX P0-6：生产单详情的五段链 Stepper（只读）。每段显示标题、状态与一句摘要。</summary>
public sealed partial class OrderChainStepper : UserControl
{
    public OrderChainStepper()
    {
        InitializeComponent();
    }

    public IReadOnlyList<OrderChainStepView> Steps { get; private set; } = Array.Empty<OrderChainStepView>();

    public void SetSteps(IReadOnlyList<OrderChainStepView>? steps)
    {
        Steps = steps ?? Array.Empty<OrderChainStepView>();
        StepHost.Children.Clear();
        StepHost.ColumnDefinitions.Clear();
        for (var i = 0; i < Steps.Count; i++)
        {
            StepHost.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            var card = BuildCard(Steps[i]);
            Grid.SetColumn(card, i);
            StepHost.Children.Add(card);
        }
    }

    private Border BuildCard(OrderChainStepView step)
    {
        var stack = new StackPanel { Spacing = 2 };
        stack.Children.Add(new TextBlock
        {
            Text = step.Glyph + "  " + step.Heading,
            FontWeight = Microsoft.UI.Text.FontWeights.SemiBold,
            TextWrapping = TextWrapping.Wrap,
        });
        stack.Children.Add(new TextBlock { Text = step.StatusLabel, FontSize = 12, TextWrapping = TextWrapping.Wrap });
        stack.Children.Add(new TextBlock { Text = step.Summary, FontSize = 12, TextWrapping = TextWrapping.Wrap, Opacity = 0.86 });
        var current = step.State is OrderChainStepState.Current or OrderChainStepState.Attention;
        var card = new Border
        {
            Child = stack,
            Style = (Style)Resources[current ? "ChainStepCurrentStyle" : "ChainStepStyle"],
        };
        AutomationProperties.SetName(card, step.AutomationName);
        return card;
    }
}
