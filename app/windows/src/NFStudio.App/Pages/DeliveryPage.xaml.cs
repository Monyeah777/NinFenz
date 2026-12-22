using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;

namespace NFStudio.App.Pages;

public sealed partial class DeliveryPage : Page
{
    private ServiceGraph _svc = ServiceGraph.Current;
    public string DefaultRoot { get; } = NFStudio.App.Core.HomePaths.DataHome();

    public DeliveryPage()
    {
        InitializeComponent();
    }

    private void OnCreate(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) { StatusText.Text = _svc.Error; return; }
        var formats = FormatsBox.Text.Split(',', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries);
        var result = _svc.Delivery!.Create(TitleBox.Text.Trim(), _svc.Workbench!.Markdown, RootBox.Text.Trim(), formats, CoverBox.Text.Trim(), NFStudio.App.BuildInfo.Display);
        StatusText.Text = (result.Ok ? "已生成 " : "未完整生成 ") + result.PackagePath + "（" + result.Message + "）";
        HistoryText.Text = "历史：" + string.Join("\n", _svc.Delivery.History(RootBox.Text.Trim()).Take(5));
    }
}
