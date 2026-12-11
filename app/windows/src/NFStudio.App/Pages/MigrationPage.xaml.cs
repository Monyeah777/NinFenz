using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;

namespace NFStudio.App.Pages;

public sealed partial class MigrationPage : Page
{
    public MigrationPage()
    {
        InitializeComponent();
    }

    private void OnPlan(object sender, RoutedEventArgs e)
    {
        if (!AppServices.Ensure()) { StatusText.Text = AppServices.Error; return; }
        var response = AppServices.Migration!.Plan(From(), To());
        if (!response.Ok) { StatusText.Text = response.Error?.Code + ": " + response.Error?.Message; return; }
        PlanBox.Text = response.Result?.ToJsonString() ?? "";
        StatusText.Text = "计划已生成";
    }

    private void OnApply(object sender, RoutedEventArgs e)
    {
        if (!AppServices.Ensure()) { StatusText.Text = AppServices.Error; return; }
        if (PlanBox.Text.Length == 0) { StatusText.Text = "先生成计划"; return; }
        var response = AppServices.Migration!.Apply(PlanBox.Text, DocBox.Text.Trim(), ConfirmBox.IsChecked == true);
        PlanBox.Text = response.Ok ? response.Result?.ToJsonString() ?? "" : response.Error?.Message ?? "";
        StatusText.Text = response.Ok ? "迁移完成" : "迁移失败";
    }

    private string From() => (FromBox.SelectedItem as ComboBoxItem)?.Content?.ToString() ?? "nf-draft/1";
    private string To() => (ToBox.SelectedItem as ComboBoxItem)?.Content?.ToString() ?? "nf-doc/1";
}
