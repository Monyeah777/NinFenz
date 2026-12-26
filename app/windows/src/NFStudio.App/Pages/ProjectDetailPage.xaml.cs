using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.Ui;

namespace NFStudio.App.Pages;

public sealed partial class ProjectDetailPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    public ProjectDetailPage()
    {
        InitializeComponent();
    }

    private string _path = "";

    private void OnReview(object sender, RoutedEventArgs e)
    {
        if (_path.Length > 0) Frame.Navigate(typeof(ReviewPage), _path);
    }

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        _svc = e.Parameter as ServiceGraph ?? _svc;
        base.OnNavigatedTo(e);
        var path = e.Parameter as string ?? "";
        _path = path;
        var project = new ProjectStore().Read(path);
        if (project is null)
        {
            TitleText.Text = UxText.Get("UxCode_PageUi_ProjectReadFailed");
            StatusText.Text = "";
            PathText.Text = path;
            ErrorState.Show(PageStates.ProjectUnreadable());
            return;
        }
        ErrorState.Hide();
        TitleText.Text = project.Title + " · " + project.Id;
        StatusText.Text = UxText.Format("UxCode_ProjectDetail_StatusFormat", project.Status);
        PathText.Text = project.Path;
        RefsList.Items.Clear();
        foreach (var slot in new ProjectStore().Refs(project.Path))
            RefsList.Items.Add(slot.Slot + " · " + slot.Id + " · " + slot.Version);
        AssetList.Items.Clear();
        foreach (var asset in new AssetStore().List(project.Path))
            AssetList.Items.Add(asset.Name + " · " + asset.Bytes + " B");
        HistoryList.Items.Clear();
        foreach (var entry in new ProjectStore().History(project.Path))
            HistoryList.Items.Add(entry.Op + " · " + entry.At + " · " + entry.Digest[..Math.Min(12, entry.Digest.Length)]);
    }

    private void OnStateAction(object? sender, EventArgs e) => Frame.Navigate(typeof(LibraryPage));
}
