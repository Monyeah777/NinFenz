using NFStudio.App.Core;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;

namespace NFStudio.App.Pages;

public sealed partial class ReaderPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private string _fullText = "";
    private readonly List<(string Body, int Offset)> _bookmarks = new();
    private readonly List<int> _headingOffsets = new();
    private long _jump;

    public ReaderPage()
    {
        InitializeComponent();
        PageTitle.Text = "Reader";
        BodyText.FontSize = NFStudio.App.Core.StyleSettings.ReaderFontSize;
        var workbench = _svc.Ensure() ? _svc.Workbench.Require() : null;
        BodyText.Text = workbench is not null && !string.IsNullOrWhiteSpace(workbench.Markdown)
            ? workbench.Markdown
            : UxText.Get("UxCode_Reader_EmptyHint");
        _fullText = BodyText.Text;
        int offset = 0;
        foreach (var line in _fullText.Split('\n'))
        {
            if (line.TrimStart().StartsWith("#"))
            {
                _headingOffsets.Add(offset);
                TocList.Items.Add(line.Trim());
            }
            offset += line.Length + 1;
        }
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
        var text = BodyText.Text;
        int offset = Anchor();
        var label = UxText.Format("UxCode_Reader_BookmarkPositionFormat", (int)ReaderScroll.VerticalOffset)
            + " · " + text.Substring(offset, Math.Min(38, text.Length - offset)).Replace('\n', ' ');
        _bookmarks.Add((text, offset));
        BookmarkList.Items.Add(label);
    }

    private void OnBookmarkSelected(object sender, SelectionChangedEventArgs e)
    {
        if (BookmarkList.SelectedIndex < 0 || BookmarkList.SelectedIndex >= _bookmarks.Count) return;
        var mark = _bookmarks[BookmarkList.SelectedIndex];
        Jump(mark.Body, mark.Offset);
    }

    private void OnTocSelected(object sender, SelectionChangedEventArgs e)
    {
        if (TocList.SelectedIndex < 0 || TocList.SelectedIndex >= _headingOffsets.Count) return;
        SearchBox.Text = "";
        Jump(_fullText, _headingOffsets[TocList.SelectedIndex]);
    }

    private double TopAt(int offset)
    {
        var direction = Microsoft.UI.Xaml.Documents.LogicalDirection.Forward;
        var point = BodyText.ContentStart.GetPositionAtOffset(offset, direction);
        return point?.GetCharacterRect(direction).Y ?? BodyText.ActualHeight;
    }

    private int Anchor()
    {
        int lo = 0, hi = BodyText.Text.Length;
        while (lo < hi)
        {
            int mid = lo + (hi - lo) / 2;
            if (TopAt(mid) < ReaderScroll.VerticalOffset) lo = mid + 1;
            else hi = mid;
        }
        return lo;
    }

    private void Jump(string text, int offset)
    {
        var request = ++_jump;
        if (BodyText.Text != text) BodyText.Text = text;
        DispatcherQueue.TryEnqueue(() =>
        {
            if (!IsLoaded || request != _jump || BodyText.Text != text) return;
            BodyText.UpdateLayout();
            ReaderScroll.ChangeView(null, TopAt(offset), null, true);
            ReaderScroll.StartBringIntoView(new BringIntoViewOptions { AnimationDesired = false });
        });
    }

    private void OnFocus(object sender, RoutedEventArgs e)
    {
        var anchor = Anchor();
        ChromePanel.Visibility = ChromePanel.Visibility == Visibility.Visible ? Visibility.Collapsed : Visibility.Visible;
        Jump(BodyText.Text, anchor);
        FocusButton.Content = ChromePanel.Visibility == Visibility.Visible ? "Focus" : "Exit focus";
    }

    private Microsoft.UI.Xaml.Printing.PrintDocument? _printDoc;
    private Windows.Graphics.Printing.IPrintDocumentSource? _printSource;
    private readonly List<UIElement> _printPages = new();
    private Windows.Graphics.Printing.PrintManager? _printManager;
    private Windows.Foundation.TypedEventHandler<Windows.Graphics.Printing.PrintManager, Windows.Graphics.Printing.PrintTaskRequestedEventArgs>? _printTaskRequested;

    /// <summary>系统打印：分页后交给 Windows 打印栈（可选 Microsoft Print to PDF，从而在 Windows 上获得 PDF）。</summary>
    private async void OnPrint(object sender, RoutedEventArgs e)
    {
        try
        {
            try
            {
                if (!TryBeginPrint(out var hwnd)) return;
                BuildPrintPages();
                AttachPrintDocument();
                AttachPrintTask(hwnd);
                await Windows.Graphics.Printing.PrintManagerInterop.ShowPrintUIForWindowAsync(hwnd);
                ShowPrintNote(UxText.Get("UxCode_Reader_PrintDialogClosed"));
            }
            catch (Exception ex)
            {
                ShowPrintNote(UxText.Format("UxCode_Reader_PrintFailedFormat", ex.Message));
            }
            finally
            {
                DetachPrintTask();
            }
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnPrint"); }
    }

    /// <summary>A-04：打印前置守卫（core / 窗口句柄），失败直接给出状态文案。</summary>
    private bool TryBeginPrint(out IntPtr hwnd)
    {
        hwnd = IntPtr.Zero;
        if (!_svc.Ensure()) { ShowPrintNote(_svc.Error ?? UxText.Get("UxCode_Reader_CoreNotLoaded")); return false; }
        hwnd = WindowInterop.HwndFor(this);
        if (hwnd == IntPtr.Zero) { ShowPrintNote(UxText.Get("UxCode_Reader_NoWindowHandle")); return false; }
        return true;
    }

    private void ShowPrintNote(string text)
    {
        PrintNote.Text = text;
        PrintNote.Visibility = Visibility.Visible;
    }

    /// <summary>A-04：按 PrintPaginator 分段生成打印页（每页 720 宽、24 padding、12pt Segoe UI）。</summary>
    private void BuildPrintPages()
    {
        var chunks = NFStudio.App.Core.PrintPaginator.Paginate(_fullText);
        _printPages.Clear();
        foreach (var chunk in chunks) _printPages.Add(BuildPrintPage(chunk));
        PrintTrace($"paginate pages={_printPages.Count}");
    }

    private static StackPanel BuildPrintPage(string chunk)
    {
        var panel = new StackPanel { Width = 720, Padding = new Thickness(24) };
        panel.Children.Add(new TextBlock
        {
            Text = chunk,
            TextWrapping = TextWrapping.Wrap,
            FontSize = 12,
            FontFamily = new Microsoft.UI.Xaml.Media.FontFamily("Segoe UI")
        });
        return panel;
    }

    /// <summary>A-04：PrintDocument 的分页/预览/加页事件接线（沿用既有 PrintTrace 证据）。</summary>
    private void AttachPrintDocument()
    {
        _printDoc = new Microsoft.UI.Xaml.Printing.PrintDocument();
        _printSource = _printDoc.DocumentSource;
        _printDoc.Paginate += (_, _) =>
        {
            PrintTrace("paginate-event");
            _printDoc.SetPreviewPageCount(_printPages.Count, Microsoft.UI.Xaml.Printing.PreviewPageCountType.Final);
        };
        _printDoc.GetPreviewPage += (_, args) =>
        {
            PrintTrace("preview page=" + args.PageNumber);
            if (args.PageNumber >= 1 && args.PageNumber <= _printPages.Count)
                _printDoc.SetPreviewPage(args.PageNumber, _printPages[args.PageNumber - 1]);
        };
        _printDoc.AddPages += (_, _) =>
        {
            foreach (var page in _printPages) _printDoc.AddPage(page);
            _printDoc.AddPagesComplete();
        };
    }

    /// <summary>A-04：打印管理器接线——任务标题空白回退 "NF Studio"；取消订阅在 DetachPrintTask。</summary>
    private void AttachPrintTask(IntPtr hwnd)
    {
        _printManager = Windows.Graphics.Printing.PrintManagerInterop.GetForWindow(hwnd);
        _printTaskRequested = (_, args) =>
        {
            var title = NFStudio.App.Core.PrintPaginator.TaskTitle(DocTitleLabel());
            args.Request.CreatePrintTask(title, source => source.SetSource(_printSource));
        };
        _printManager.PrintTaskRequested += _printTaskRequested;
    }

    private void DetachPrintTask()
    {
        if (_printManager is not null && _printTaskRequested is not null)
            _printManager.PrintTaskRequested -= _printTaskRequested;
        _printManager = null;
        _printTaskRequested = null;
    }

    /// <summary>打印管线轨迹：给 UIA 冒烟留可核对的证据（写 NFSTUDIO_HOME）。</summary>
    private static void PrintTrace(string message)
    {
        try
        {
            System.IO.File.AppendAllText(
                System.IO.Path.Combine(NFStudio.App.Core.HomePaths.DataHome(), "print-trace.log"),
                DateTimeOffset.Now.ToString("O") + " " + message + Environment.NewLine);
        }
        catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
    }

    private string DocTitleLabel()
    {
        if (!_svc.Ensure()) return "";
        return _svc.Workbench?.Title ?? "";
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
        PrintNote.Text = UxText.Format("UxCode_Reader_PrintPreviewFormat", layout.ContentWidthMm, layout.ContentWidthDips, layout.FitScale);
        PrintNote.Visibility = Visibility.Visible;
        PrintButton.Content = "Exit print";
    }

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
