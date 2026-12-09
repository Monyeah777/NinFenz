using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;

namespace NFStudio.App.Pages;

public sealed partial class ImportPage : Page
{
    public ImportPage()
    {
        InitializeComponent();
    }

    private void OnSample(object sender, RoutedEventArgs e)
    {
        if (!AppServices.Ensure()) { StatusText.Text = AppServices.Error; return; }
        var sample = Path.Combine(AppContext.BaseDirectory, "sample.md");
        File.WriteAllText(sample, "# 示例\n\n这是一份 P0 示例正文。\n", System.Text.Encoding.UTF8);
        var ok = AppServices.Workbench!.Import(sample);
        StatusText.Text = ok ? AppServices.Workbench.Message : AppServices.Workbench.Error;
    }

    private void OnImport(object sender, RoutedEventArgs e)
    {
        if (!AppServices.Ensure())
        {
            StatusText.Text = AppServices.Error;
            return;
        }
        var ok = AppServices.Workbench!.Import(PathBox.Text.Trim());
        StatusText.Text = ok ? AppServices.Workbench.Message : AppServices.Workbench.Error;
    }
}
