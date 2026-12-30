using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core;

namespace NFStudio.App.Pages;

/// <summary>Measure authored rows only. Leave template internals and canvas geometry alone.</summary>
internal static class PageRows
{
    public static void Attach(Page page)
    {
        if (page is WorkbenchPage) return;
        if (page.Content is FrameworkElement content) Visit(content);
    }

    private static void Visit(FrameworkElement element)
    {
        if (element is Control control) ShortenLabel(control);
        switch (element)
        {
            case Panel panel:
                if (panel is StackPanel { Orientation: Orientation.Horizontal } row
                    && row.Children.Count > 1 && row.Children.OfType<Control>().Any())
                    Fit(row);
                foreach (var child in panel.Children.OfType<FrameworkElement>()) Visit(child);
                break;
            case ScrollViewer { Content: FrameworkElement body }: Visit(body); break;
            case Border { Child: FrameworkElement inner }: Visit(inner); break;
            case Expander { Content: FrameworkElement more }: Visit(more); break;
        }
    }

    private static void ShortenLabel(Control control)
    {
        var full = AutomationProperties.GetName(control);
        if (full.Length <= 60 || AutomationProperties.GetHelpText(control).Length > 0) return;
        var lead = full.Split(new[] { '：', '。', '；', '\n' }, 2)[0].Trim();
        if (lead.Length is < 3 or > 54) return;
        if (control is ContentControl { Content: string title } && !lead.Contains(title)) return;
        AutomationProperties.SetHelpText(control, full);
        AutomationProperties.SetName(control, lead);
    }

    private static void Fit(StackPanel row)
    {
        var requiredWidth = 0.0;
        var scale = AppSettings.FontScalePercent;
        void Arrange()
        {
            if (!row.IsLoaded || row.ActualWidth <= 0) return;
            if (row.Orientation == Orientation.Horizontal)
            {
                var visible = row.Children.Where(c => c.Visibility == Visibility.Visible).ToList();
                if (visible.Count == 0) return;
                requiredWidth = visible.Sum(c => c.DesiredSize.Width) + (visible.Count - 1) * row.Spacing;
                scale = AppSettings.FontScalePercent;
            }
            var width = requiredWidth * AppSettings.FontScalePercent / Math.Max(1, scale);
            if (width > row.ActualWidth + 1) row.Orientation = Orientation.Vertical;
            else if (width + 8 <= row.ActualWidth) row.Orientation = Orientation.Horizontal;
        }
        row.Loaded += (_, _) => Arrange();
        row.SizeChanged += (_, _) => Arrange();
        if (row.IsLoaded) Arrange();
    }
}
