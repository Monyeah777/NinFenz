using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;

namespace NFStudio.App.Pages;

public sealed partial class MigrationPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    public MigrationPage()
    {
        InitializeComponent();
    }

    private void OnPlan(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) { StatusText.Text = _svc.Error; return; }
        var response = _svc.Migration.Require().Plan(From(), To());
        if (!response.Ok) { StatusText.Text = UxText.ErrorStatus(response.Error?.Code, response.Error?.Message, response.Error?.Fix); return; }
        PlanBox.Text = NFStudio.App.Core.ResultJsonText.Compact(response.Result);
        StatusText.Text = UxText.Get("UxCode_Migration_PlanGenerated");
    }

    private void OnApply(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) { StatusText.Text = _svc.Error; return; }
        if (PlanBox.Text.Length == 0) { StatusText.Text = UxText.Get("UxCode_Migration_GeneratePlanFirst"); return; }
        var response = _svc.Migration.Require().Apply(PlanBox.Text, DocBox.Text.Trim(), ConfirmBox.IsChecked == true);
        PlanBox.Text = response.Ok ? NFStudio.App.Core.ResultJsonText.Compact(response.Result) : response.Error?.Message ?? "";
        StatusText.Text = response.Ok ? UxText.Get("UxCode_Migration_Completed") : UxText.Get("UxCode_Migration_Failed");
    }

    private string From() => (FromBox.SelectedItem as ComboBoxItem)?.Content?.ToString() ?? "nf-draft/1";
    private string To() => (ToBox.SelectedItem as ComboBoxItem)?.Content?.ToString() ?? "nf-doc/1";
}
