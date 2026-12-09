using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core;

namespace NFStudio.App.Pages;

public sealed partial class CcosPage : Page
{
    public CcosPage()
    {
        InitializeComponent();
    }

    private void OnBuild(object sender, RoutedEventArgs e)
    {
        if (!AppServices.Ensure()) { StatusText.Text = AppServices.Error; return; }
        if (!int.TryParse(BudgetBox.Text.Trim(), out var seconds) || seconds <= 0) { StatusText.Text = "max_seconds 非法"; return; }
        var response = AppServices.Ccos!.BuildTask(ProjectBox.Text.Trim(), TaskBox.Text.Trim(), CreatedBox.Text.Trim(), seconds);
        StatusText.Text = response.Ok ? "已生成 CCOS 任务" : (response.Error?.Code + ": " + response.Error?.Message);
    }
}
