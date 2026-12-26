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
        SummaryText.Text = UxText.Format("UxCode_Blocks_SummaryFormat", counts.Headings, counts.Lists, counts.Paragraphs);
    }
}
