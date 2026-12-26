using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.Ui;

namespace NFStudio.App.Pages;

public sealed partial class SearchPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private readonly SearchService _search = new();

    public SearchPage()
    {
        InitializeComponent();
        PageTitleText.Text = PageCopy.SearchTitle;
        ShowEmpty(PageStates.SearchInitial());
    }

    private void OnQuery(AutoSuggestBox sender, AutoSuggestBoxQuerySubmittedEventArgs args)
    {
        var hits = _search.Search(args.QueryText);
        ResultList.Items.Clear();
        foreach (var hit in hits) ResultList.Items.Add(hit.Kind + " · " + hit.Title + " · " + hit.Id);
        if (hits.Count == 0)
        {
            ShowEmpty(PageStates.SearchNoHits());
        }
        else
        {
            EmptyState.Hide();
            ResultList.Visibility = Visibility.Visible;
        }
        StatusText.Text = UxText.Format("UxCode_Search_ResultCountFormat", hits.Count);
    }

    private void ShowEmpty(PageStateView state)
    {
        ResultList.Visibility = Visibility.Collapsed;
        EmptyState.Show(state);
    }

    private void OnEmptyAction(object? sender, EventArgs e) => QueryBox.Focus(FocusState.Programmatic);
}
