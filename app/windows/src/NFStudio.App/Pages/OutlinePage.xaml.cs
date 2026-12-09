using Microsoft.UI.Xaml.Controls;

namespace NFStudio.App.Pages;

public sealed partial class OutlinePage : Page
{
    public OutlinePage()
    {
        InitializeComponent();
        var markdown = AppServices.Ensure() ? AppServices.Workbench!.Markdown : "";
        var headings = markdown.Split('\n').Where(line => line.TrimStart().StartsWith("#")).ToList();
        foreach (var heading in headings) OutlineList.Items.Add(heading.Trim());
        StatusText.Text = headings.Count == 0 ? "先装配，再查看大纲。" : headings.Count + " 个标题";
    }
}
