using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.Ui;

namespace NFStudio.App.Pages;

public sealed partial class SearchPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private readonly SearchService _search = new();
    private IReadOnlyList<SearchHit> _results = Array.Empty<SearchHit>();

    public SearchPage()
    {
        InitializeComponent();
        PageTitleText.Text = PageCopy.SearchTitle;
        SearchButton.Content = UxText.Get("UxCode_Search_SubmitButton");
        AutomationProperties.SetName(SearchButton, UxText.Get("UxCode_Search_SubmitButton"));
        ShowEmpty(PageStates.SearchInitial());
        ResultList.SelectionChanged += (_, _) =>
        {
            var index = ResultList.SelectedIndex;
            if (index < 0 || index >= _results.Count) return;
            var hit = _results[index];
            StatusText.Text = $"{index + 1}/{_results.Count} · {hit.Title}\n{hit.Path}";
        };
        ResultList.DoubleTapped += (_, _) => OpenSelectedProject();
        ResultList.KeyDown += (_, args) =>
        {
            if (args.Key != Windows.System.VirtualKey.Enter) return;
            args.Handled = OpenSelectedProject();
        };
    }

    private bool OpenSelectedProject()
    {
        var index = ResultList.SelectedIndex;
        return index >= 0 && index < _results.Count && _results[index].Kind == "project" &&
            Frame.Navigate(typeof(ProjectDetailPage), _results[index].Path);
    }

    private void OnQuery(AutoSuggestBox sender, AutoSuggestBoxQuerySubmittedEventArgs args) => RunSearch(args.QueryText);

    private void OnSearchClick(object sender, RoutedEventArgs e) => RunSearch(QueryBox.Text);

    private void RunSearch(string query)
    {
        if (string.IsNullOrWhiteSpace(query)) { ShowEmpty(PageStates.SearchInitial()); StatusText.Text = ""; return; }
        var previous = ResultList.SelectedItem;
        var hits = _results = _search.Search(query);
        ResultList.Items.Clear();
        foreach (var hit in hits) ResultList.Items.Add(hit.Kind + " · " + hit.Title + " · " + hit.Id + "\n" + hit.Path);
        if (previous != null && ResultList.Items.Contains(previous)) ResultList.SelectedItem = previous;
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
