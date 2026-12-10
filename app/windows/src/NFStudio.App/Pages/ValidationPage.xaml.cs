using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;

namespace NFStudio.App.Pages;

public sealed partial class ValidationPage : Page
{
    public ValidationPage()
    {
        InitializeComponent();
    }

    private void OnAnalyze(object sender, RoutedEventArgs e)
    {
        if (!AppServices.Ensure()) return;
        var report = new NFStudio.App.Core.TextValidationService().Analyze(AppServices.Workbench!.Markdown);
        StatusText.Text = $"评分 {report.Score}\n{string.Join("；", report.Stats)}\n{string.Join("\n", report.Issues)}";
    }

    private void OnFix(object sender, RoutedEventArgs e)
    {
        if (!AppServices.Ensure()) return;
        AppServices.Workbench!.SetText(new NFStudio.App.Core.TextValidationService().Fix(AppServices.Workbench.Markdown));
        StatusText.Text = "已修复连续空格/多余空行";
    }

    private void OnValidate(object sender, RoutedEventArgs e)
    {
        if (!AppServices.Ensure()) { StatusText.Text = AppServices.Error; return; }
        var response = AppServices.Validator!.Validate(PathBox.Text.Trim());
        StatusText.Text = response.Ok
            ? "校验通过"
            : (response.Error?.Code + ": " + response.Error?.Message);
    }
}
