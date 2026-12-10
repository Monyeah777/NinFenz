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

    private void OnSaveFile(object sender, RoutedEventArgs e)
    {
        if (!AppServices.Ensure()) { StatusText.Text = AppServices.Error; return; }
        var markdown = AppServices.Workbench!.Markdown;
        if (string.IsNullOrWhiteSpace(markdown)) { StatusText.Text = "先装配，再保存。"; return; }
        var dir = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), "NFStudio", "share");
        Directory.CreateDirectory(dir);
        var path = Path.Combine(dir, "share-" + DateTime.Now.ToString("yyyyMMdd-HHmmss") + ".md");
        File.WriteAllText(path, markdown);
        StatusText.Text = "已保存 " + path;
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
