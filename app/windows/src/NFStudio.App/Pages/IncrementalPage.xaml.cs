using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;

namespace NFStudio.App.Pages;

public sealed partial class IncrementalPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    public IncrementalPage()
    {
        InitializeComponent();
    }

    private void OnCompare(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) { ResultBox.Text = _svc.Error; return; }
        var response = _svc.Incremental.Require().Compare(OldBox.Text.Trim(), NewBox.Text.Trim(), OutBox.Text.Trim());
        ResultBox.Text = response.Ok ? NFStudio.App.Core.ResultJsonText.CompactOr(response.Result, "ok") : (UxText.ErrorStatus(response.Error?.Code, response.Error?.Message, response.Error?.Fix));
    }
}
