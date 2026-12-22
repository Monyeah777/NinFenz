using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core;

namespace NFStudio.App.Pages;

public sealed partial class SearchPage : Page
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private readonly SearchService _search = new();

    public SearchPage()
    {
        InitializeComponent();
    }

    private void OnQuery(AutoSuggestBox sender, AutoSuggestBoxQuerySubmittedEventArgs args)
    {
        var hits = _search.Search(args.QueryText);
        ResultList.Items.Clear();
        foreach (var hit in hits) ResultList.Items.Add(hit.Kind + " · " + hit.Title + " · " + hit.Id);
        StatusText.Text = hits.Count + " 条结果（本机）";
    }
}
