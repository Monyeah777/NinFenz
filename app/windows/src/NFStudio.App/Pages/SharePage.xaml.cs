using NFStudio.App.Core;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Windows.ApplicationModel.DataTransfer;

namespace NFStudio.App.Pages;

public sealed partial class SharePage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private readonly List<(string Path, string Svg)> _cards = new();
    private string? _source;
    private string _lastDisplay = "";
    private string _draft = "";
    public SharePage()
    {
        InitializeComponent();
        RecipientText.Header = UxText.Get("UxCode_Polish_Recipient");
        RefreshCopy.Content = UxText.Get("UxCode_Polish_RestoreCopy");
        ShareScope.Text = UxText.Get("UxCode_Polish_RedactScope");
        RedactBox.Click += (_, _) =>
        {
            if (RecipientText.Text != _lastDisplay) _draft = RecipientText.Text;
            RenderCopy();
        };
        Loaded += (_, _) => { if (_source == null) OnRefreshCopy(this, new RoutedEventArgs()); };
    }

    private void OnRefreshCopy(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) { StatusText.Text = _svc.Error; return; }
        var markdown = _svc.Workbench.Require().Markdown;
        _draft = _source = markdown;
        RenderCopy();
        StatusText.Text = "";
    }

    private void RenderCopy()
    {
        RecipientText.Text = RedactBox.IsChecked == true ? ShareCardService.RedactText(_draft) : _draft;
        _lastDisplay = RecipientText.Text;
    }

    private bool ReadCopy(ref string markdown)
    {
        if (_source != markdown) { StatusText.Text = UxText.Get("UxCode_Polish_Reload"); return false; }
        if (RecipientText.Text != _lastDisplay) _draft = RecipientText.Text;
        var actual = RedactBox.IsChecked == true ? ShareCardService.RedactText(_draft) : _draft;
        if (actual.ReplaceLineEndings() != RecipientText.Text.ReplaceLineEndings())
        {
            RenderCopy();
            StatusText.Text = UxText.Get("UxCode_Polish_CheckCopy");
            return false;
        }
        if (string.IsNullOrWhiteSpace(actual)) { StatusText.Text = UxText.Get("UxCode_Polish_EmptyCopy"); return false; }
        markdown = actual;
        return true;
    }

    /// <summary>UX P1-2：Ctrl+S 与「Save .md file」按钮同一路径；写门仍是真实文件原子写。</summary>
    private void OnSaveAccel(KeyboardAccelerator sender, KeyboardAcceleratorInvokedEventArgs args)
    {
        args.Handled = true;
        OnSaveFile(this, new RoutedEventArgs());
    }

    private void OnSaveFile(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) { StatusText.Text = _svc.Error; return; }
        var markdown = _svc.Workbench.Require().Markdown;
        if (string.IsNullOrWhiteSpace(markdown)) { StatusText.Text = UxText.Get("UxCode_Share_AssembleBeforeSave"); return; }
        if (!ReadCopy(ref markdown)) return;
        ShellActivity.ReportSaving();
        try
        {
            var dir = Path.Combine(NFStudio.App.Core.HomePaths.DataHome(), "share");
            Directory.CreateDirectory(dir);
            var path = Path.Combine(dir, "share-" + DateTime.Now.ToString("yyyyMMdd-HHmmss-fffffff") + ".md");
            AtomicFile.WriteAllText(path, markdown);
            StatusText.Text = UxText.Format("UxCode_Share_SavedFormat", path);
            ShellActivity.ReportSaved(Path.GetFileName(path));
        }
        catch (Exception ex)
        {
            StatusText.Text = UxText.Format("UxCode_Share_SaveFailedFormat", ex.Message);
            ShellActivity.ReportSaveFailed(ex.Message);
        }
    }

    private void OnSaveCard(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) { StatusText.Text = _svc.Error; return; }
        var markdown = _svc.Workbench.Require().Markdown;
        if (string.IsNullOrWhiteSpace(markdown)) { StatusText.Text = UxText.Get("UxCode_Share_AssembleBeforeCard"); return; }
        if (!ReadCopy(ref markdown)) return;
        var theme = (ThemeBox.SelectedItem as ComboBoxItem)?.Content?.ToString() ?? "Light";
        try
        {
            var svg = new NFStudio.App.Core.ShareCardService().Render(markdown, new NFStudio.App.Core.ShareCardOptions(theme, RedactBox.IsChecked == true, WatermarkBox.Text.Trim()));
            var dir = Path.Combine(NFStudio.App.Core.HomePaths.DataHome(), "share");
            Directory.CreateDirectory(dir);
            var path = Path.Combine(dir, "card-" + DateTime.Now.ToString("yyyyMMdd-HHmmss-fffffff") + ".svg");
            AtomicFile.WriteAllText(path, svg);
            _cards.Add((path, svg));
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
        var (path, svg) = _cards[^1];
        try
        {
            if (File.Exists(path) && File.ReadAllText(path) != svg) { StatusText.Text = UxText.Get("UxCode_Polish_ChangedFile"); return; }
            File.Delete(path);
            _cards.RemoveAt(_cards.Count - 1);
            StatusText.Text = UxText.Format("UxCode_Share_UndoneFormat", path);
        }
        catch (Exception ex) { StatusText.Text = UxText.Format("UxCode_Share_UndoFailedFormat", ex.Message); }
    }

    private void OnCopy(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) { StatusText.Text = _svc.Error; return; }
        var markdown = _svc.Workbench.Require().Markdown;
        if (string.IsNullOrWhiteSpace(markdown)) { StatusText.Text = UxText.Get("UxCode_Share_AssembleBeforeCopy"); return; }
        if (!ReadCopy(ref markdown)) return;
        var package = new DataPackage();
        package.SetText(markdown);
        try { Clipboard.SetContent(package); }
        catch (Exception) { StatusText.Text = UxText.Get("UxCode_Polish_CopyFailed"); return; }
        StatusText.Text = UxText.Get("UxCode_Share_CopiedMarkdown");
    }
}
