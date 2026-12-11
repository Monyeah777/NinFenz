using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;

namespace NFStudio.App.Pages;

public sealed partial class ReaderPage : Page
{
    private string _fullText = "";
    private readonly List<(string Label, double Offset)> _bookmarks = new();

    public ReaderPage()
    {
        InitializeComponent();
        BodyText.FontSize = NFStudio.App.Core.StyleSettings.ReaderFontSize;
        BodyText.Text = AppServices.Ensure() && !string.IsNullOrWhiteSpace(AppServices.Workbench!.Markdown)
            ? AppServices.Workbench.Markdown
            : "先导入并装配，再进入 Reader。";
        _fullText = BodyText.Text;
        foreach (var line in _fullText.Split('\n').Where(l => l.TrimStart().StartsWith("#")))
            TocList.Items.Add(line.Trim());
    }

    private void OnAddTag(object sender, RoutedEventArgs e)
    {
        var tag = TagBox.Text.Trim();
        if (tag.Length == 0) return;
        TagList.Items.Add(tag);
        TagBox.Text = "";
    }

    private void OnBookmark(object sender, RoutedEventArgs e)
    {
        var label = "位置 " + ((int)ReaderScroll.VerticalOffset);
        _bookmarks.Add((label, ReaderScroll.VerticalOffset));
        BookmarkList.Items.Add(label);
    }

    private void OnBookmarkSelected(object sender, SelectionChangedEventArgs e)
    {
        if (BookmarkList.SelectedIndex < 0 || BookmarkList.SelectedIndex >= _bookmarks.Count) return;
        ReaderScroll.ChangeView(null, _bookmarks[BookmarkList.SelectedIndex].Offset, null);
    }

    private void OnTocSelected(object sender, SelectionChangedEventArgs e)
    {
        if (TocList.SelectedItem is not string title) return;
        var lines = _fullText.Split('\n');
        var count = 0;
        for (var i = 0; i < lines.Length; i++)
        {
            if (lines[i].Trim() == title) { ReaderScroll.ChangeView(null, i * 24, null); return; }
            count += lines[i].Length / 60 + 1;
        }
        ReaderScroll.ChangeView(null, count * 24, null);
    }

    private void OnFocus(object sender, RoutedEventArgs e)
    {
        ChromePanel.Visibility = ChromePanel.Visibility == Visibility.Visible ? Visibility.Collapsed : Visibility.Visible;
        FocusButton.Content = ChromePanel.Visibility == Visibility.Visible ? "Focus" : "Exit focus";
    }

    private void OnPrintPreview(object sender, RoutedEventArgs e)
    {
        var layout = new NFStudio.App.Core.PrintLayout(210, 20, BodyText.ActualWidth);
        if (PrintNote.Visibility == Visibility.Visible)
        {
            PrintNote.Visibility = Visibility.Collapsed;
            BodyText.Width = double.NaN;
            PrintButton.Content = "Print preview";
            return;
        }
        BodyText.Width = layout.ContentWidthDips;
        PrintNote.Text = $"打印预览：A4 内容宽 {layout.ContentWidthMm:0}mm / {layout.ContentWidthDips:0}dip，缩放 {layout.FitScale:0.00}；与屏幕同源。";
        PrintNote.Visibility = Visibility.Visible;
        PrintButton.Content = "Exit print";
    }

    private void OnA200(object sender, RoutedEventArgs e) => BodyText.FontSize = BodyText.FontSize >= 32 ? 16 : 32;

    private void OnRtl(object sender, RoutedEventArgs e) => FlowDirection = FlowDirection == FlowDirection.RightToLeft ? FlowDirection.LeftToRight : FlowDirection.RightToLeft;

    private void OnNight(object sender, RoutedEventArgs e)
    {
        RequestedTheme = RequestedTheme == ElementTheme.Dark ? ElementTheme.Light : ElementTheme.Dark;
        NightButton.Content = RequestedTheme == ElementTheme.Dark ? "Day" : "Night";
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
