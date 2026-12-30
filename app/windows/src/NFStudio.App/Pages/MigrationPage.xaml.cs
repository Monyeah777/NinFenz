using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;

namespace NFStudio.App.Pages;

public sealed partial class MigrationPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private string? _plan;
    public MigrationPage()
    {
        InitializeComponent();
        FromBox.SelectionChanged += (_, _) => InvalidatePlan();
        ToBox.SelectionChanged += (_, _) => InvalidatePlan();
        DocBox.TextChanged += (_, _) => ConfirmBox.IsChecked = false;
    }

    private void InvalidatePlan()
    {
        ConfirmBox.IsChecked = false;
        if (_plan == null) return;
        _plan = null;
        StatusText.Text = UxText.Get("UxCode_Polish_Stale");
    }

    private void OnPlan(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) { StatusText.Text = _svc.Error; return; }
        InvalidatePlan();
        var response = _svc.Migration.Require().Plan(From(), To());
        if (!response.Ok) { StatusText.Text = UxText.ErrorStatus(response.Error?.Code, response.Error?.Message, response.Error?.Fix); return; }
        PlanBox.Text = NFStudio.App.Core.ResultJsonText.Compact(response.Result);
        _plan = PlanBox.Text;
        StatusText.Text = From() + " → " + To() + " · " + UxText.Get("UxCode_Migration_PlanGenerated");
    }

    private void OnApply(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) { StatusText.Text = _svc.Error; return; }
        if (_plan == null || _plan != PlanBox.Text || PlanBox.Text.Length == 0) { StatusText.Text = UxText.Get("UxCode_Migration_GeneratePlanFirst"); return; }
        var response = _svc.Migration.Require().Apply(PlanBox.Text, DocBox.Text.Trim(), ConfirmBox.IsChecked == true);
        ConfirmBox.IsChecked = false;
        if (!response.Ok) { StatusText.Text = UxText.Get("UxCode_Migration_Failed") + " · " + response.Error?.Message; return; }
        _plan = null;
        PlanBox.Text = NFStudio.App.Core.ResultJsonText.Compact(response.Result);
        StatusText.Text = UxText.Get("UxCode_Migration_Completed") + " · " + DocBox.Text;
    }

    private string From() => (FromBox.SelectedItem as ComboBoxItem)?.Content?.ToString() ?? "nf-draft/1";
    private string To() => (ToBox.SelectedItem as ComboBoxItem)?.Content?.ToString() ?? "nf-doc/1";
}
