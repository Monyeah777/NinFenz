using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;

namespace NFStudio.App.Pages;

public sealed partial class AgentPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    public AgentPage()
    {
        InitializeComponent();
    }

    private void OnExecute(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) { StatusText.Text = _svc.Error; return; }
        var response = _svc.Agent.Require().ExecutePlan(PathBox.Text.Trim());
        StatusText.Text = response.Ok
            ? UxText.Get("UxCode_Agent_ReadOnlyExecuted")
            : UxText.ErrorStatus(response.Error?.Code, response.Error?.Message, response.Error?.Fix);
        if (response.Ok && response.Result is not null)
            StatusText.Text += "\n" + NFStudio.App.Core.ResultJsonText.Compact(response.Result);
    }

    private void OnCheck(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) { StatusText.Text = _svc.Error; return; }
        var response = _svc.Agent.Require().CheckPlan(PathBox.Text.Trim());
        StatusText.Text = response.Ok ? UxText.Get("UxCode_Agent_PlanValidated") : UxText.ErrorStatus(response.Error?.Code, response.Error?.Message, response.Error?.Fix);
    }
}
