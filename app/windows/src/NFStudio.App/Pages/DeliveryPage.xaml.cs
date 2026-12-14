using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;

namespace NFStudio.App.Pages;

public sealed partial class DeliveryPage : Page
{
    public string DefaultRoot { get; } = NFStudio.App.Core.HomePaths.DataHome();

    public DeliveryPage()
    {
        InitializeComponent();
    }

    private void OnCreate(object sender, RoutedEventArgs e)
    {
        if (!AppServices.Ensure()) { StatusText.Text = AppServices.Error; return; }
        var formats = FormatsBox.Text.Split(',', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries);
        var result = AppServices.Delivery!.Create(TitleBox.Text.Trim(), AppServices.Workbench!.Markdown, RootBox.Text.Trim(), formats, CoverBox.Text.Trim(), NFStudio.App.BuildInfo.Display);
        StatusText.Text = (result.Ok ? "已生成 " : "未完整生成 ") + result.PackagePath + "（" + result.Message + "）";
        HistoryText.Text = "历史：" + string.Join("\n", AppServices.Delivery.History(RootBox.Text.Trim()).Take(5));
    }
}
