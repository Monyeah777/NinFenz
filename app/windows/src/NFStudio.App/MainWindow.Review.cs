using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Media;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.Ui;
using NFStudio.App.Core.Domain.Orders;
using Windows.ApplicationModel.DataTransfer;
using Windows.System;

namespace NFStudio.App;

public sealed partial class MainWindow
{
    private sealed record SurfaceField(FrameworkElement Target, string Label)
    {
        public override string ToString() => Label;
    }

    private sealed record PinnedField(string Name, string Label, string Stamp, string Text)
    {
        public override string ToString() => Stamp + " · " + Label;
    }

    private readonly List<PinnedField> _pins = new();
    private readonly Dictionary<(string Name, string Path, string Text), bool> _marks = new();
    private IReadOnlyList<ReviewLine> _lines = Array.Empty<ReviewLine>();
    private string _reviewText = "";
    private bool _refreshingReview;
    private SurfaceField? Field => ReviewField.SelectedItem as SurfaceField;
    private ReviewLine? Line => ReviewRows.SelectedItem as ReviewLine;

    private void InitializeReview()
    {
        ReviewLink.Content = UxText.Get("UxCode_Polish_ReviewLink");
        ReviewPin.Content = UxText.Get("UxCode_Polish_ReviewPin");
        ReviewSeen.Content = UxText.Get("UxCode_Polish_ReviewSeen");
        ReviewLater.Content = UxText.Get("UxCode_Polish_ReviewLater");
        ReviewJump.Content = UxText.Get("UxCode_Polish_ReviewJump");
        ReviewValue.Content = UxText.Get("UxCode_Polish_ReviewValue");
        ReviewPath.Content = UxText.Get("UxCode_Polish_ReviewPath");
        ReviewClear.Content = UxText.Get("UxCode_Polish_ReviewClear");
        ReviewRefresh.Content = UxText.Get("UxCode_Polish_ReviewRefresh");
        ReviewClose.Content = UxText.Get("UxCode_Polish_ReviewClose");
        ReviewJson.Content = UxText.Get("UxCode_Polish_ReviewJson");
        ReviewChanged.Content = UxText.Get("UxCode_Polish_ReviewChanged");
        ReviewDeferred.Content = UxText.Get("UxCode_Polish_OnlyLater");
        ReviewTrial.Header = UxText.Get("UxCode_Polish_Trial");
        TakeSample.Content = UxText.Get("UxCode_Polish_Take");
        SampleInput.Header = UxText.Get("UxCode_Polish_Sample");
        TrimResult.Header = UxText.Get("UxCode_Polish_Trim");
        foreach (var control in new ContentControl[] { ReviewLink, ReviewPin, ReviewSeen, ReviewLater, ReviewJump, ReviewValue, ReviewPath, ReviewClear, ReviewRefresh, ReviewClose, ReviewJson, ReviewChanged })
            LabelReview(control, (string)control.Content);
        ReviewQuery.PlaceholderText = UxText.Get("UxCode_Polish_Find");
        AutomationProperties.SetName(ReviewQuery, ReviewQuery.PlaceholderText);
        AutomationProperties.SetName(ReviewField, UxText.Get("UxCode_Polish_Area"));
        AutomationProperties.SetName(ReviewRows, UxText.Get("UxCode_Polish_Lines"));
        AutomationProperties.SetName(ReviewPins, UxText.Get("UxCode_Polish_Pins"));
        ReviewContext.Header = UxText.Get("UxCode_Polish_Context");
        AutomationProperties.SetName(ReviewContext, (string)ReviewContext.Header);
        AutomationProperties.SetName(ReviewBaseline, UxText.Get("UxCode_Polish_Pins"));
    }

    private static void LabelReview(ContentControl control, string label)
    {
        AutomationProperties.SetName(control, label);
        ToolTipService.SetToolTip(control, label);
    }

    private static string ReadValue(FrameworkElement target) => target switch
    {
        TextBox box => box.Text,
        TextBlock block => block.Text,
        ItemsControl list => string.Join("\n", list.Items.Cast<object>().Take(ReviewLines.Limit).Select(ItemLabel)),
        _ => ""
    };

    private static string ItemLabel(object item) => item switch
    {
        OrderListRow order => order.AutomationName,
        FindReplaceService.Edit edit => edit.ToString(),
        TextBlock block => block.Text,
        string text => text,
        ContentControl row when row.Content is string title => title,
        _ => "…"
    };

    private static bool IsShown(FrameworkElement target)
    {
        if (!target.IsLoaded) return false;
        for (DependencyObject? node = target; node != null; node = VisualTreeHelper.GetParent(node))
            if (node is UIElement { Visibility: Visibility.Collapsed }) return false;
        return true;
    }

    private static string Describe(FrameworkElement target)
    {
        var label = target is TextBox { Header: string header } ? header : AutomationProperties.GetName(target);
        if (string.IsNullOrWhiteSpace(label) && target is TextBlock block)
            label = block.Text.Split('\n', 2)[0];
        if (string.IsNullOrWhiteSpace(label)) label = target.Name;
        return label.Length > 64 ? label[..64] + "…" : label;
    }

    private void OnOpenReview(object sender, RoutedEventArgs e)
    {
        if (AppSettings.ScreenshotMode || ContentFrame.Content is not Page) return;
        if (ReviewPane.Visibility == Visibility.Visible) { HideReview(true); return; }
        CloseOverlays();
        ReviewPane.Visibility = Visibility.Visible;
        ReviewHeading.Text = ShellContextText.Text + " · " + UxText.Get("UxCode_Polish_ReadOnly");
        OnRefreshReview(sender, e);
        ReviewQuery.Focus(FocusState.Programmatic);
    }

    private void OnRefreshReview(object sender, RoutedEventArgs e)
    {
        if (ContentFrame.Content is not Page page || AppSettings.ScreenshotMode) return;
        var previous = Field?.Target.Name;
        var fields = new List<SurfaceField>();
        foreach (var name in Pages.ReviewTargets.For(page.GetType().Name))
        {
            if (page.FindName(name) is not FrameworkElement target || !IsShown(target)) continue;
            var count = target is ItemsControl list ? " · " + list.Items.Count : "";
            fields.Add(new SurfaceField(target, Describe(target) + count));
        }
        _refreshingReview = true;
        ReviewField.ItemsSource = fields;
        ReviewField.SelectedItem = fields.FirstOrDefault(f => f.Target.Name == previous)
            ?? fields.FirstOrDefault(f => f.Target is ItemsControl list ? list.Items.Count > 0 : ReadValue(f.Target).Length > 0)
            ?? fields.FirstOrDefault();
        _refreshingReview = false;
        ReadReview();
    }

    private void HideReview(bool focus)
    {
        if (ReviewPane.Visibility != Visibility.Visible) return;
        ReviewPane.Visibility = Visibility.Collapsed;
        if (focus) ReviewLink.Focus(FocusState.Programmatic);
    }

    private void ResetReview()
    {
        HideReview(false);
        _refreshingReview = true;
        _pins.Clear();
        _marks.Clear();
        _lines = Array.Empty<ReviewLine>();
        ReviewRows.ItemsSource = ReviewField.ItemsSource = ReviewPins.ItemsSource = null;
        ReviewQuery.Text = ReviewContext.Text = ReviewBaseline.Text = _reviewText = "";
        ReviewJson.IsChecked = ReviewChanged.IsChecked = false;
        ReviewDeferred.IsChecked = ReviewTrial.IsExpanded = false;
        SampleInput.Text = SampleOrigin.Text = TrimResult.Text = "";
        ReviewMeta.Text = ReviewNotice.Text = ReviewHeading.Text = "";
        ReviewBaseline.Header = "";
        _refreshingReview = false;
    }

    private void OnReviewKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key != VirtualKey.Escape) return;
        HideReview(true);
        e.Handled = true;
    }

    private void OnCloseReview(object sender, RoutedEventArgs e) => HideReview(true);
    private void OnReviewField(object sender, SelectionChangedEventArgs e) => ReadReview();
    private void OnReviewFilter(object sender, TextChangedEventArgs e) => FilterReview();
    private void OnReviewMode(object sender, RoutedEventArgs e) => ReadReview();

    private void ReadReview()
    {
        if (_refreshingReview || ReviewPane.Visibility != Visibility.Visible) return;
        _reviewText = Field is { } field && IsShown(field.Target) ? ReadValue(field.Target) : "";
        _lines = ReviewLines.Read(_reviewText, ReviewJson.IsChecked == true);
        FilterReview();
    }

    private void FilterReview()
    {
        if (_refreshingReview || ReviewPane.Visibility != Visibility.Visible) return;
        var pinned = _pins.FirstOrDefault(p => p.Name == Field?.Target.Name);
        var query = ReviewQuery.Text.Trim();
        var before = ReviewLines.Read(pinned?.Text ?? "", ReviewJson.IsChecked == true);
        var previous = before.Select(row => (row.Path, row.Value)).ToHashSet();
        ReviewChanged.IsEnabled = pinned != null;
        var changed = pinned != null && ReviewChanged.IsChecked == true;
        bool Later(ReviewLine row) => Field != null && _marks.TryGetValue((Field.Target.Name, row.Path, row.Value), out var done) && !done;
        var deferred = ReviewDeferred.IsChecked == true;
        var filtered = _lines.Where(row => (!changed || !previous.Contains((row.Path, row.Value))) &&
            (!deferred || Later(row)) &&
            (row.Value.Contains(query, StringComparison.OrdinalIgnoreCase) || row.Path.Contains(query, StringComparison.OrdinalIgnoreCase))).ToList();
        var count = ReviewLines.Compare(before, _lines);
        var report = pinned == null ? "" : UxText.Format("UxCode_Polish_Compare", count.Same, count.OldOnly, count.NewOnly, count.Ambiguous);
        var capped = _lines.Count >= ReviewLines.Limit || before.Count >= ReviewLines.Limit;
        var read = _lines.Count(row => Field != null && _marks.GetValueOrDefault((Field.Target.Name, row.Path, row.Value)));
        ReviewMeta.Text = UxText.Format("UxCode_Polish_Count", filtered.Count, _lines.Count) + " " +
            UxText.Format("UxCode_Polish_Marks", read, _lines.Count(Later)) + " " + report +
            (capped ? " " + UxText.Get("UxCode_Polish_Limit") : "");
        ReviewBaseline.Visibility = pinned == null ? Visibility.Collapsed : Visibility.Visible;
        ReviewBaseline.Header = pinned?.ToString() ?? "";
        ReviewBaseline.Text = pinned?.Text ?? "";
        ReviewClear.IsEnabled = pinned != null;
        ReviewPin.IsEnabled = _reviewText.Length > 0;
        ReviewRows.ItemsSource = filtered;
        if (filtered.Count > 0) ReviewRows.SelectedIndex = 0;
        if (filtered.Count == 0) ReviewMeta.Text += " " + UxText.Get("UxCode_Polish_EmptyRows");
        RenderReviewRow();
    }

    private void OnReviewRow(object sender, SelectionChangedEventArgs e) => RenderReviewRow();

    private void RenderReviewRow()
    {
        if (_refreshingReview) return;
        var row = Line;
        ReviewJump.IsEnabled = Field != null;
        ReviewValue.IsEnabled = row != null && row.Value.Length > 0;
        TakeSample.IsEnabled = ReviewValue.IsEnabled;
        ReviewPath.IsEnabled = row != null && row.Path.Length > 0;
        ReviewSeen.IsEnabled = ReviewLater.IsEnabled = row != null && row.Value.Length > 0;
        ReviewNotice.Text = ReviewContext.Text = "";
        if (row == null || Field == null) return;
        ReviewContext.Text = string.Join("\n", _lines.Skip(Math.Max(0, row.Index - 1)).Take(row.Index == 0 ? 2 : 3)
            .Select(r => (r.Index == row.Index ? "▶ " : "   ") + r.Path + " " + r.Value));
        if (_marks.TryGetValue((Field.Target.Name, row.Path, row.Value), out var seen))
            ReviewNotice.Text = seen ? UxText.Get("UxCode_Polish_Read") : UxText.Get("UxCode_Polish_Deferred");
    }

    private void OnPinReview(object sender, RoutedEventArgs e)
    {
        if (Field is not { } field || _reviewText.Length == 0) return;
        if (_reviewText.Length > 512000) { ReviewNotice.Text = UxText.Get("UxCode_Polish_TooLong"); return; }
        _pins.RemoveAll(p => p.Name == field.Target.Name);
        if (_pins.Count >= 4) { ReviewNotice.Text = UxText.Get("UxCode_Polish_Four"); return; }
        _pins.Add(new PinnedField(field.Target.Name, field.Label, DateTime.Now.ToString("HH:mm:ss"), _reviewText));
        ReviewPins.ItemsSource = _pins.ToList();
        FilterReview();
    }

    private void OnClearReview(object sender, RoutedEventArgs e)
    {
        _pins.RemoveAll(p => p.Name == Field?.Target.Name);
        ReviewPins.ItemsSource = _pins.ToList();
        FilterReview();
    }

    private void OnReviewPinSelected(object sender, SelectionChangedEventArgs e)
    {
        if (ReviewPins.SelectedItem is not PinnedField pin) return;
        var field = ReviewField.Items.OfType<SurfaceField>().FirstOrDefault(f => f.Target.Name == pin.Name);
        if (field != null) { ReviewField.SelectedItem = field; ReadReview(); }
        else
        {
            ReviewField.SelectedIndex = -1;
            ReviewBaseline.Visibility = Visibility.Visible;
            ReviewBaseline.Header = pin.ToString();
            ReviewBaseline.Text = pin.Text;
            ReviewNotice.Text = UxText.Get("UxCode_Polish_Relocate");
        }
    }

    private void OnMarkRead(object sender, RoutedEventArgs e) => MarkRow(true);
    private void OnMarkLater(object sender, RoutedEventArgs e) => MarkRow(false);

    private void MarkRow(bool seen)
    {
        if (Field == null || Line is not { } line) return;
        if (ReviewLines.Locate(_lines, line) < 0) { ReviewNotice.Text = UxText.Get("UxCode_Polish_Ambiguous"); return; }
        var key = (Field.Target.Name, line.Path, line.Value);
        if (!_marks.TryGetValue(key, out var prior) || prior != seen) _marks[key] = seen;
        else _marks.Remove(key);
        FilterReview();
        if (ReviewRows.Items.Contains(line)) ReviewRows.SelectedItem = line;
    }

    private void OnTakeSample(object sender, RoutedEventArgs e)
    {
        if (Field == null || Line == null || AppSettings.ScreenshotMode) return;
        SampleOrigin.Text = Field.Label + " · " + (Line.Path.Length > 0 ? Line.Path : (Line.Index + 1).ToString())
            + " · " + DateTime.Now.ToString("HH:mm:ss");
        SampleInput.Text = Line.Value;
        SampleInput.Focus(FocusState.Programmatic);
    }

    private void OnSampleChanged(object sender, TextChangedEventArgs e)
    {
        if (TrimResult == null) return;
        TrimResult.Text = string.Join(Environment.NewLine, SampleInput.Text.ReplaceLineEndings("\n").Split('\n').Select(s => s.Trim()));
    }

    private void OnCopyValue(object sender, RoutedEventArgs e) => CopyReview(Line?.Value);
    private void OnCopyPath(object sender, RoutedEventArgs e) => CopyReview(Line?.Path);

    private void CopyReview(string? value)
    {
        if (AppSettings.ScreenshotMode || string.IsNullOrEmpty(value)) return;
        try
        {
            var data = new DataPackage();
            data.SetText(value);
            Clipboard.SetContent(data);
            ReviewNotice.Text = UxText.Get("UxCode_EvidenceDrawer_Copied");
        }
        catch (Exception) { ReviewNotice.Text = UxText.Get("UxCode_Polish_CopyFailed"); }
    }

    private void OnJumpReview(object sender, RoutedEventArgs e)
    {
        if (Field is not { } field || AppSettings.ScreenshotMode) return;
        var target = field.Target;
        var row = Line;
        if (!IsShown(target)) { ReviewNotice.Text = UxText.Get("UxCode_Polish_Relocate"); return; }
        var now = ReadValue(target);
        if (now != _reviewText && row != null)
        {
            var latest = ReviewLines.Read(now, ReviewJson.IsChecked == true);
            int index = ReviewLines.Locate(latest, row);
            if (index < 0) { ReviewNotice.Text = UxText.Get("UxCode_Polish_Relocate"); return; }
            row = latest[index];
        }
        HideReview(false);
        if (target is Control control) control.Focus(FocusState.Programmatic);
        else ReviewLink.Focus(FocusState.Programmatic);
        if (target is TextBox box && row is { Offset: >= 0 }) box.Select(row.Offset, row.Value.Length);
        if (target is ItemsControl list && row is { Offset: >= 0 })
        {
            int remaining = row.Index;
            foreach (var item in list.Items)
            {
                remaining -= ItemLabel(item).Replace("\r\n", "\n").Count(c => c is '\n' or '\r') + 1;
                if (remaining >= 0) continue;
                if (list is ListView view) view.ScrollIntoView(item);
                else if (list is ListBox boxList) boxList.ScrollIntoView(item);
                break;
            }
        }
        target.StartBringIntoView(new BringIntoViewOptions { AnimationDesired = false, VerticalAlignmentRatio = 0.3 });
    }
}
