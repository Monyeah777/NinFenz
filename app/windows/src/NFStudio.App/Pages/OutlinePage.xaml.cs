using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core;

namespace NFStudio.App.Pages;

public sealed partial class OutlinePage : Page
{
    private readonly OutlineService _service = new();

    public OutlinePage()
    {
        InitializeComponent();
        Refresh();
    }

    private void Refresh()
    {
        var markdown = AppServices.Ensure() ? AppServices.Workbench!.Markdown : "";
        var headings = _service.Headings(markdown);
        OutlineList.Items.Clear();
        foreach (var heading in headings) OutlineList.Items.Add(heading);
        StatusText.Text = headings.Count == 0 ? "先装配，再查看大纲。" : headings.Count + " 个标题";
    }

    private void Apply(Func<string, string> action)
    {
        if (!AppServices.Ensure()) return;
        AppServices.Workbench!.SetText(action(AppServices.Workbench.Markdown));
        Refresh();
    }

    private void OnReorder(object sender, DragItemsCompletedEventArgs e)
    {
        var order = OutlineList.Items.Select(i => i?.ToString() ?? "").ToList();
        Apply(md => _service.Reorder(md, order));
    }

    private void OnAdd(object sender, RoutedEventArgs e) => Apply(md => _service.AddSection(md, TitleBox.Text));
    private void OnDelete(object sender, RoutedEventArgs e) => Apply(md => _service.DeleteSection(md, OutlineList.SelectedIndex));
    private void OnUp(object sender, RoutedEventArgs e) => Apply(md => _service.MoveSection(md, OutlineList.SelectedIndex, -1));
    private void OnDown(object sender, RoutedEventArgs e) => Apply(md => _service.MoveSection(md, OutlineList.SelectedIndex, 1));
    private void OnMerge(object sender, RoutedEventArgs e) => Apply(md => _service.MergeWithNext(md, OutlineList.SelectedIndex));
}
