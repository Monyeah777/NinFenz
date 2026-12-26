using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core;

namespace NFStudio.App.Pages;

public sealed partial class BlocksPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    public BlocksPage()
    {
        InitializeComponent();
        RefreshBlocksButton.Content = UxText.Get("UxCode_Blocks_RefreshButton");
        AutomationProperties.SetName(RefreshBlocksButton, UxText.Get("UxCode_Blocks_RefreshButton"));
        RefreshSummary();
    }

    private void OnRefreshBlocks(object sender, RoutedEventArgs e) => RefreshSummary();

    private void RefreshSummary()
    {
        var markdown = _svc.Ensure() ? _svc.Workbench.Require().Markdown : "";
        var counts = new BlockStore().Count(markdown);
        SummaryText.Text = UxText.Format("UxCode_Blocks_SummaryFormat", counts.Headings, counts.Lists, counts.Paragraphs);
    }
}
