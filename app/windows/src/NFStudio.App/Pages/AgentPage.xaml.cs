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
            ? "只读执行完成；见结果 JSON"
            : (response.Error?.Code + ": " + response.Error?.Message);
        if (response.Ok && response.Result is not null)
            StatusText.Text += "\n" + NFStudio.App.Core.ResultJsonText.Compact(response.Result);
    }

    private void OnCheck(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) { StatusText.Text = _svc.Error; return; }
        var response = _svc.Agent.Require().CheckPlan(PathBox.Text.Trim());
        StatusText.Text = response.Ok ? "计划校验通过" : (response.Error?.Code + ": " + response.Error?.Message);
    }
}
