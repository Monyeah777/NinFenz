using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;

namespace NFStudio.App.Pages;

public sealed partial class ReaderPage : Page
{
    private string _fullText = "";

    public ReaderPage()
    {
        InitializeComponent();
        BodyText.FontSize = NFStudio.App.Core.StyleSettings.ReaderFontSize;
        BodyText.Text = AppServices.Ensure() && !string.IsNullOrWhiteSpace(AppServices.Workbench!.Markdown)
            ? AppServices.Workbench.Markdown
            : "先导入并装配，再进入 Reader。";
        _fullText = BodyText.Text;
    }

    private void OnFilter(object sender, RoutedEventArgs e)
    {
        var q = SearchBox.Text.Trim();
        if (q.Length == 0) { BodyText.Text = _fullText; return; }
        BodyText.Text = string.Join("\n", _fullText.Split('\n').Where(line => line.Contains(q, StringComparison.OrdinalIgnoreCase)));
    }

    private void OnClear(object sender, RoutedEventArgs e)
    {
        SearchBox.Text = "";
        BodyText.Text = _fullText;
    }
}
