using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;

namespace NFStudio.App.Pages;

public sealed partial class ValidationPage : Page
{
    public ValidationPage()
    {
        InitializeComponent();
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
