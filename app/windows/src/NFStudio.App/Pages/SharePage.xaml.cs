using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Windows.ApplicationModel.DataTransfer;

namespace NFStudio.App.Pages;

public sealed partial class SharePage : Page
{
    public SharePage()
    {
        InitializeComponent();
    }

    private void OnCopy(object sender, RoutedEventArgs e)
    {
        if (!AppServices.Ensure()) { StatusText.Text = AppServices.Error; return; }
        var markdown = AppServices.Workbench!.Markdown;
        if (string.IsNullOrWhiteSpace(markdown)) { StatusText.Text = "先装配，再复制。"; return; }
        var package = new DataPackage();
        package.SetText(markdown);
        Clipboard.SetContent(package);
        StatusText.Text = "已复制 Markdown（本机剪贴板）";
    }
}
