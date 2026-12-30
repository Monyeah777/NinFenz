using NFStudio.App.Core;
using NFStudio.App.Core.Domain.Ui;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;

namespace NFStudio.App.Pages;

public sealed partial class MergePage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private (string Left, string Right, string Target, string? Previous, string Output)? _preview;
    public MergePage()
    {
        InitializeComponent();
        PageTitleText.Text = PageCopy.MergeTitle;
        PreviewMerge.Content = UxText.Get("UxCode_Polish_PreviewMerge");
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(PreviewMerge, (string)PreviewMerge.Content);
        MergePreview.Header = UxText.Get("UxCode_Polish_Conflict");
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(MergePreview, (string)MergePreview.Header);
        foreach (var box in new[] { LeftBox, RightBox, OutBox })
            box.RegisterPropertyChangedCallback(TextBox.TextProperty, (_, _) => Invalidate());
    }

    private void Invalidate()
    {
        if (_preview == null) return;
        _preview = null;
        WriteResult.Visibility = Visibility.Collapsed;
        StatusText.Text = UxText.Get("UxCode_Polish_Stale");
    }

    private (string Left, string Right, string Target, string? Previous) ReadInputs()
    {
        var left = Path.GetFullPath(LeftBox.Text.Trim());
        var right = Path.GetFullPath(RightBox.Text.Trim());
        var target = Path.GetFullPath(OutBox.Text.Trim());
        if (string.Equals(target, left, StringComparison.OrdinalIgnoreCase) ||
            string.Equals(target, right, StringComparison.OrdinalIgnoreCase))
            throw new IOException(UxText.Get("UxCode_Polish_Collision"));
        return (File.ReadAllText(left), File.ReadAllText(right), target, File.Exists(target) ? File.ReadAllText(target) : null);
    }

    private void OnWrite(object sender, RoutedEventArgs e)
    {
        if (_preview is not { } p) return;
        try
        {
            if (ReadInputs() != (p.Left, p.Right, p.Target, p.Previous)) { Invalidate(); return; }
            AtomicFile.WriteAllText(p.Target, p.Output);
            Invalidate();
            StatusText.Text = UxText.Format("UxCode_Merge_MergedToFormat", p.Target);
        }
        catch (Exception ex) { StatusText.Text = UxText.Format("UxCode_Merge_FailedFormat", ex.Message); }
    }

    private void OnMerge(object sender, RoutedEventArgs e)
    {
        try
        {
            Invalidate();
            var (left, right, target, previous) = ReadInputs();
            var merged = new NFStudio.App.Core.MergeService().Merge(left, right);
            _preview = (left, right, target, previous, merged);
            MergePreview.Text = merged;
            WriteResult.Content = previous == null ? UxText.Get("UxCode_Polish_SaveNew") : UxText.Get("UxCode_Polish_Overwrite");
            Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(WriteResult, (string)WriteResult.Content);
            WriteResult.Visibility = MergePreview.Visibility = Visibility.Visible;
            StatusText.Text = LeftBox.Text + " + " + RightBox.Text + " → " + target + "\n" + WriteResult.Content;
            var conflict = MergePreview.Text.IndexOf("<<<<<<< left", StringComparison.Ordinal);
            MergePreview.Focus(FocusState.Programmatic);
            if (conflict >= 0) MergePreview.Select(conflict, 12);
        }
        catch (Exception ex)
        {
            StatusText.Text = UxText.Format("UxCode_Merge_FailedFormat", ex.Message);
        }
    }
}
