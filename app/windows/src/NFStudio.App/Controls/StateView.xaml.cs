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
    }

    public void Show(PageStateView state)
    {
        ArgumentNullException.ThrowIfNull(state);
        State = state;
        StateGlyph.Text = state.Glyph;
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
        Visibility = Visibility.Collapsed;
    }

    private void OnActionClick(object sender, RoutedEventArgs e) => ActionInvoked?.Invoke(this, EventArgs.Empty);
}
