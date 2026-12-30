using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core.Domain.Ui;

namespace NFStudio.App.Controls;

/// <summary>UX P0-5：加载 / 空 / 错误的共享视图。页面只负责 Show(state)，文案全部来自 Core PageStates。</summary>
public sealed partial class StateView : UserControl
{
    public event EventHandler? ActionInvoked;

    public PageStateView? State { get; private set; }

    public StateView()
    {
        InitializeComponent();
        SizeChanged += (_, _) => FitArt();
        RegisterPropertyChangedCallback(FontSizeProperty, (_, _) => FitArt());
    }

    private void FitArt()
    {
        if (State == null) return;
        StateArt.MaxHeight = FontSize > 18 || ActualWidth < 360 ? 48 : 132;
        StateArt.MaxWidth = Math.Min(220, Math.Max(1, ActualWidth - 42));
    }

    public void Show(PageStateView state)
    {
        ArgumentNullException.ThrowIfNull(state);
        State = state;
        StateArt.Show(state.Illustration);
        FitArt();
        StateGlyph.Text = state.Glyph;
        StateGlyph.Visibility = state.Illustration == StateIllustrationKind.None ? Visibility.Visible : Visibility.Collapsed;
        StateHeadline.Text = state.Headline;
        StateMessage.Text = state.Message;
        StateAction.Content = state.ActionLabel;
        StateAction.Visibility = state.HasAction ? Visibility.Visible : Visibility.Collapsed;
        AutomationProperties.SetName(StateHeadline, state.Headline);
        AutomationProperties.SetName(StateAction, string.IsNullOrWhiteSpace(state.ActionAutomationName) ? state.ActionLabel : state.ActionAutomationName);
        Visibility = Visibility.Visible;
    }

    public void Hide()
    {
        State = null;
        StateArt.Hide();
        StateGlyph.Visibility = Visibility.Visible;
        Visibility = Visibility.Collapsed;
    }

    private void OnActionClick(object sender, RoutedEventArgs e) => ActionInvoked?.Invoke(this, EventArgs.Empty);
}
