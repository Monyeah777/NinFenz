using NFStudio.App.Core;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Windows.ApplicationModel.DataTransfer;

namespace NFStudio.App.Pages;

public sealed partial class SharePage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private readonly List<string> _cards = new();
    public SharePage()
    {
        InitializeComponent();
    }

    private void OnSaveFile(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) { StatusText.Text = _svc.Error; return; }
        var markdown = _svc.Workbench.Require().Markdown;
        if (string.IsNullOrWhiteSpace(markdown)) { StatusText.Text = "先装配，再保存。"; return; }
        try
        {
            var dir = Path.Combine(NFStudio.App.Core.HomePaths.DataHome(), "share");
            Directory.CreateDirectory(dir);
            var path = Path.Combine(dir, "share-" + DateTime.Now.ToString("yyyyMMdd-HHmmss") + ".md");
            AtomicFile.WriteAllText(path, markdown);
            StatusText.Text = "已保存 " + path;
        }
        catch (Exception ex)
        {
            StatusText.Text = "保存失败：" + ex.Message;
        }
    }

    private void OnSaveCard(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) { StatusText.Text = _svc.Error; return; }
        var markdown = _svc.Workbench.Require().Markdown;
        if (string.IsNullOrWhiteSpace(markdown)) { StatusText.Text = "先装配，再生成卡片。"; return; }
        var theme = (ThemeBox.SelectedItem as ComboBoxItem)?.Content?.ToString() ?? "Light";
        try
        {
            var svg = new NFStudio.App.Core.ShareCardService().Render(markdown, new NFStudio.App.Core.ShareCardOptions(theme, RedactBox.IsChecked == true, WatermarkBox.Text.Trim()));
            var dir = Path.Combine(NFStudio.App.Core.HomePaths.DataHome(), "share");
            Directory.CreateDirectory(dir);
            var path = Path.Combine(dir, "card-" + DateTime.Now.ToString("yyyyMMdd-HHmmss") + ".svg");
            AtomicFile.WriteAllText(path, svg);
            _cards.Add(path);
            StatusText.Text = "已生成卡片 " + path;
        }
        catch (Exception ex)
        {
            StatusText.Text = "生成卡片失败：" + ex.Message;
        }
    }

    private void OnUndoCard(object sender, RoutedEventArgs e)
    {
        if (_cards.Count == 0) { StatusText.Text = "没有可撤销的卡片。"; return; }
        var path = _cards[^1];
        _cards.RemoveAt(_cards.Count - 1);
        try { File.Delete(path); StatusText.Text = "已撤销 " + path; }
        catch (Exception ex) { StatusText.Text = "撤销失败：" + ex.Message; }
    }

    private void OnCopy(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) { StatusText.Text = _svc.Error; return; }
        var markdown = _svc.Workbench.Require().Markdown;
        if (string.IsNullOrWhiteSpace(markdown)) { StatusText.Text = "先装配，再复制。"; return; }
        var package = new DataPackage();
        package.SetText(markdown);
        Clipboard.SetContent(package);
        StatusText.Text = "已复制 Markdown（本机剪贴板）";
    }
}
