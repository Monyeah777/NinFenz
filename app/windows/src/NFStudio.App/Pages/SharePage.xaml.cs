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
        if (string.IsNullOrWhiteSpace(markdown)) { StatusText.Text = UxText.Get("UxCode_Share_AssembleBeforeSave"); return; }
        try
        {
            var dir = Path.Combine(NFStudio.App.Core.HomePaths.DataHome(), "share");
            Directory.CreateDirectory(dir);
            var path = Path.Combine(dir, "share-" + DateTime.Now.ToString("yyyyMMdd-HHmmss") + ".md");
            AtomicFile.WriteAllText(path, markdown);
            StatusText.Text = UxText.Format("UxCode_Share_SavedFormat", path);
        }
        catch (Exception ex)
        {
            StatusText.Text = UxText.Format("UxCode_Share_SaveFailedFormat", ex.Message);
        }
    }

    private void OnSaveCard(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) { StatusText.Text = _svc.Error; return; }
        var markdown = _svc.Workbench.Require().Markdown;
        if (string.IsNullOrWhiteSpace(markdown)) { StatusText.Text = UxText.Get("UxCode_Share_AssembleBeforeCard"); return; }
        var theme = (ThemeBox.SelectedItem as ComboBoxItem)?.Content?.ToString() ?? "Light";
        try
        {
            var svg = new NFStudio.App.Core.ShareCardService().Render(markdown, new NFStudio.App.Core.ShareCardOptions(theme, RedactBox.IsChecked == true, WatermarkBox.Text.Trim()));
            var dir = Path.Combine(NFStudio.App.Core.HomePaths.DataHome(), "share");
            Directory.CreateDirectory(dir);
            var path = Path.Combine(dir, "card-" + DateTime.Now.ToString("yyyyMMdd-HHmmss") + ".svg");
            AtomicFile.WriteAllText(path, svg);
            _cards.Add(path);
            StatusText.Text = UxText.Format("UxCode_Share_CardGeneratedFormat", path);
        }
        catch (Exception ex)
        {
            StatusText.Text = UxText.Format("UxCode_Share_CardFailedFormat", ex.Message);
        }
    }

    private void OnUndoCard(object sender, RoutedEventArgs e)
    {
        if (_cards.Count == 0) { StatusText.Text = UxText.Get("UxCode_Share_NoCardToUndo"); return; }
        var path = _cards[^1];
        _cards.RemoveAt(_cards.Count - 1);
        try { File.Delete(path); StatusText.Text = UxText.Format("UxCode_Share_UndoneFormat", path); }
        catch (Exception ex) { StatusText.Text = UxText.Format("UxCode_Share_UndoFailedFormat", ex.Message); }
    }

    private void OnCopy(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) { StatusText.Text = _svc.Error; return; }
        var markdown = _svc.Workbench.Require().Markdown;
        if (string.IsNullOrWhiteSpace(markdown)) { StatusText.Text = UxText.Get("UxCode_Share_AssembleBeforeCopy"); return; }
        var package = new DataPackage();
        package.SetText(markdown);
        Clipboard.SetContent(package);
        StatusText.Text = UxText.Get("UxCode_Share_CopiedMarkdown");
    }
}
