using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core;

namespace NFStudio.App.Pages;

public sealed partial class BlocksPage : Page
{
    public BlocksPage()
    {
        InitializeComponent();
        var markdown = AppServices.Ensure() ? AppServices.Workbench!.Markdown : "";
        var counts = new BlockStore().Count(markdown);
        SummaryText.Text = $"标题 {counts.Headings} · 列表 {counts.Lists} · 段落 {counts.Paragraphs}";
    }
}
