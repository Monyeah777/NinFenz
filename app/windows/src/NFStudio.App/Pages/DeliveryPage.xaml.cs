using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core.Domain.Ui;

namespace NFStudio.App.Pages;

public sealed partial class DeliveryPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    public string DefaultRoot { get; } = NFStudio.App.Core.HomePaths.DataHome();

    public DeliveryPage()
    {
        InitializeComponent();
        PageTitleText.Text = PageCopy.DeliveryTitle;
    }

    private void OnCreate(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) { StatusText.Text = _svc.Error; return; }
        var formats = FormatsBox.Text.Split(',', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries);
        var workbench = _svc.Workbench.Require();
        if (workbench.CurrentOutput is not { } output) { StatusText.Text = workbench.OutputHint; return; }
        var delivery = _svc.Delivery.Require();
        var result = delivery.Create(string.IsNullOrWhiteSpace(TitleBox.Text) ? output.Title : TitleBox.Text.Trim(), output.Markdown, RootBox.Text.Trim(), formats, CoverBox.Text.Trim(), NFStudio.App.BuildInfo.Display);
        StatusText.Text = result.Ok
            ? UxText.Format("UxCode_Delivery_GeneratedFormat", result.PackagePath, result.Message)
            : UxText.Format("UxCode_Delivery_IncompleteFormat", result.PackagePath, result.Message);
        HistoryText.Text = UxText.Format("UxCode_Delivery_HistoryFormat", string.Join("\n", delivery.History(RootBox.Text.Trim()).Take(5)));
    }
}
