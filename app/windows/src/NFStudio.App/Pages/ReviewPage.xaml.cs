using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;

namespace NFStudio.App.Pages;

public sealed partial class ReviewPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private string _path = "";
    private string? _version;

    public ReviewPage()
    {
        InitializeComponent();
        ReadLatest.Content = UxText.Get("UxCode_Polish_ReviewRefresh");
    }

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        _svc = e.Parameter as ServiceGraph ?? _svc;
        base.OnNavigatedTo(e);
        _path = e.Parameter as string ?? "";
        LoadReview();
    }

    private void OnReadLatest(object sender, RoutedEventArgs e) => LoadReview();

    private void LoadReview()
    {
        _version = null;
        ReviewHistory.Text = StatusText.Text = "";
        try
        {
            var store = new ProjectStore();
            var version = File.ReadAllText(_path);
            var project = store.Read(_path);
            if (project == null) { TitleText.Text = UxText.Get("UxCode_PageUi_ProjectReadFailed"); return; }
            TitleText.Text = project.Title + " · " + project.Status + "\n" + _path;
            ReviewHistory.Text = string.Join("\n", store.History(_path).TakeLast(5).Reverse().Select(row =>
                row.At + " · " + row.Op + " · " + row.Digest));
            if (File.ReadAllText(_path) == version) _version = version;
            else StatusText.Text = UxText.Get("UxCode_Polish_Reload");
        }
        catch (Exception) { TitleText.Text = UxText.Get("UxCode_PageUi_ProjectReadFailed"); }
    }

    private bool IsSameVersion()
    {
        try { return _version != null && File.ReadAllText(_path) == _version; }
        catch (Exception) { return false; }
    }

    private void OnApprove(object sender, RoutedEventArgs e) => Save(true);
    private void OnReject(object sender, RoutedEventArgs e) => Save(false);

    private void Save(bool approve)
    {
        if (!_svc.Ensure())
        {
            StatusText.Text = _svc.Error;
            return;
        }
        if (!IsSameVersion()) { StatusText.Text = UxText.Get("UxCode_Polish_Reload"); return; }
        var response = _svc.ProjectEditor.Require().Review(_path, approve, ReviewerBox.Text.Trim(), NoteBox.Text.Trim());
        if (response.Ok) _version = null;
        StatusText.Text = response.Ok ? (approve ? UxText.Get("UxCode_Review_Approved") : UxText.Get("UxCode_Review_Rejected")) : (UxText.ErrorStatus(response.Error?.Code, response.Error?.Message, response.Error?.Fix));
    }
}
