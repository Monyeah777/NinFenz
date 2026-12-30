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
        StepHost.RowSpacing = 8;
        StepHost.SizeChanged += (_, _) => Reflow();
    }

    public IReadOnlyList<OrderChainStepView> Steps { get; private set; } = Array.Empty<OrderChainStepView>();

    public void SetSteps(IReadOnlyList<OrderChainStepView>? steps)
    {
        Steps = steps ?? Array.Empty<OrderChainStepView>();
        StepHost.Children.Clear();
        for (var i = 0; i < Steps.Count; i++)
        {
            var card = BuildCard(Steps[i]);
            StepHost.Children.Add(card);
        }
        Reflow(true);
    }

    private void Reflow(bool force = false)
    {
        var columns = Math.Min(Steps.Count, Math.Max(1, (int)(StepHost.ActualWidth / Math.Max(150, FontSize * 11))));
        if (!force && columns == StepHost.ColumnDefinitions.Count) return;
        StepHost.ColumnDefinitions.Clear();
        StepHost.RowDefinitions.Clear();
        for (var i = 0; i < columns; i++)
            StepHost.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
        for (var i = 0; i < Steps.Count; i++)
        {
            if (i % columns == 0) StepHost.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
            var card = (Border)StepHost.Children[i];
            Grid.SetColumn(card, i % columns);
            Grid.SetRow(card, i / columns);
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

    internal static string ContinueLabel(Button button, OrderDetailViewModel vm)
    {
        var visible = vm.View is not null && OrderChainPresentation.HasNextStep(vm.View);
        button.Visibility = visible ? Visibility.Visible : Visibility.Collapsed;
        if (!visible || vm.View is null) return "";
        var text = OrderChainPresentation.PrimaryActionText(vm.View);
        AutomationProperties.SetName(button, text);
        return text;
    }

    internal static void Reveal(FrameworkElement? target)
    {
        if (target == null) return;
        target.StartBringIntoView(new BringIntoViewOptions { AnimationDesired = false, VerticalAlignmentRatio = 0.25 });
        if (target is Control control) control.Focus(FocusState.Programmatic);
    }
}
