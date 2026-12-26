using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.Ui;

namespace NFStudio.App.Pages;

public sealed partial class LibraryPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private readonly ProjectStore _store = new();

    public LibraryPage()
    {
        InitializeComponent();
        PageTitleText.Text = PageCopy.LibraryTitle;
        RootText.Text = _store.Root;
        Refresh();
    }

    private void OnRefresh(object sender, RoutedEventArgs e) => Refresh();

    private void OnProjectClick(object sender, ItemClickEventArgs e)
    {
        var project = _store.List().FirstOrDefault(p => (p.Title + " · " + p.Status + " · " + p.Id) == e.ClickedItem as string);
        if (project is not null) Frame.Navigate(typeof(ProjectDetailPage), project.Path);
    }

    private void Refresh()
    {
        var projects = _store.List();
        ProjectList.Items.Clear();
        foreach (var project in projects)
        {
            ProjectList.Items.Add(project.Title + " · " + project.Status + " · " + project.Id);
        }
        var empty = projects.Count == 0;
        ProjectList.Visibility = empty ? Visibility.Collapsed : Visibility.Visible;
        if (empty) EmptyState.Show(PageStates.LibraryEmpty());
        else EmptyState.Hide();
        StatusText.Text = projects.Count == 0 ? UxText.Get("UxCode_Library_NoProjects") : UxText.Format("UxCode_Library_ProjectCountFormat", projects.Count);
    }

    private void OnEmptyAction(object? sender, EventArgs e) => Frame.Navigate(typeof(ImportPage));
}
