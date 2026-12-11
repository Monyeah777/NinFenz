using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;

namespace NFStudio.App.Pages;

public sealed partial class AgentPage : Page
{
    public AgentPage()
    {
        InitializeComponent();
    }

    private void OnExecute(object sender, RoutedEventArgs e)
    {
        if (!AppServices.Ensure()) { StatusText.Text = AppServices.Error; return; }
        var response = AppServices.Agent!.ExecutePlan(PathBox.Text.Trim());
        StatusText.Text = response.Ok
            ? "只读执行完成；见结果 JSON"
            : (response.Error?.Code + ": " + response.Error?.Message);
        if (response.Ok && response.Result is not null)
            StatusText.Text += "\n" + response.Result.ToJsonString();
    }

    private void OnCheck(object sender, RoutedEventArgs e)
    {
        if (!AppServices.Ensure()) { StatusText.Text = AppServices.Error; return; }
        var response = AppServices.Agent!.CheckPlan(PathBox.Text.Trim());
        StatusText.Text = response.Ok ? "计划校验通过" : (response.Error?.Code + ": " + response.Error?.Message);
    }
}
