using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core;

namespace NFStudio.App.Pages;

public sealed partial class BlocksPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    public BlocksPage()
    {
        InitializeComponent();
        var markdown = _svc.Ensure() ? _svc.Workbench.Require().Markdown : "";
        var counts = new BlockStore().Count(markdown);
        SummaryText.Text = $"标题 {counts.Headings} · 列表 {counts.Lists} · 段落 {counts.Paragraphs}";
    }
}
