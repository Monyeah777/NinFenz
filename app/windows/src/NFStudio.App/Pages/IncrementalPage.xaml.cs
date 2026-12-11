using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;

namespace NFStudio.App.Pages;

public sealed partial class IncrementalPage : Page
{
    public IncrementalPage()
    {
        InitializeComponent();
    }

    private void OnCompare(object sender, RoutedEventArgs e)
    {
        if (!AppServices.Ensure()) { ResultBox.Text = AppServices.Error; return; }
        var response = AppServices.Incremental!.Compare(OldBox.Text.Trim(), NewBox.Text.Trim(), OutBox.Text.Trim());
        ResultBox.Text = response.Ok ? response.Result?.ToJsonString() ?? "ok" : (response.Error?.Code + ": " + response.Error?.Message);
    }
}
