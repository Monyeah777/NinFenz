using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;

namespace NFStudio.App.Pages;

public sealed partial class AgentPage : Page
{
    public AgentPage()
    {
        InitializeComponent();
    }

    private void OnCheck(object sender, RoutedEventArgs e)
    {
        if (!AppServices.Ensure()) { StatusText.Text = AppServices.Error; return; }
        var response = AppServices.Agent!.CheckPlan(PathBox.Text.Trim());
        StatusText.Text = response.Ok ? "计划校验通过" : (response.Error?.Code + ": " + response.Error?.Message);
    }
}
