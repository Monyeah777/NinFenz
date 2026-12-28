using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;

namespace NFStudio.App.Pages;

public sealed partial class ReviewPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private string _path = "";

    public ReviewPage()
    {
        InitializeComponent();
    }

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        _svc = e.Parameter as ServiceGraph ?? _svc;
        base.OnNavigatedTo(e);
        _path = e.Parameter as string ?? "";
        var project = new ProjectStore().Read(_path);
        TitleText.Text = project is null ? UxText.Get("UxCode_PageUi_ProjectReadFailed") : project.Title + " · " + project.Status;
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
        var response = _svc.ProjectEditor.Require().Review(_path, approve, ReviewerBox.Text.Trim(), NoteBox.Text.Trim());
        StatusText.Text = response.Ok ? (approve ? UxText.Get("UxCode_Review_Approved") : UxText.Get("UxCode_Review_Rejected")) : (UxText.ErrorStatus(response.Error?.Code, response.Error?.Message, response.Error?.Fix));
    }
}
