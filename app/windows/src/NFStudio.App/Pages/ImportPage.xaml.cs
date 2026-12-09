using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;

namespace NFStudio.App.Pages;

public sealed partial class ImportPage : Page
{
    public ImportPage()
    {
        InitializeComponent();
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
