using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;

namespace NFStudio.App.Pages;

public sealed partial class ReviewPage : Page
{
    private string _path = "";

    public ReviewPage()
    {
        InitializeComponent();
    }

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        base.OnNavigatedTo(e);
        _path = e.Parameter as string ?? "";
        var project = new ProjectStore().Read(_path);
        TitleText.Text = project is null ? "项目读取失败" : project.Title + " · " + project.Status;
    }

    private void OnApprove(object sender, RoutedEventArgs e) => Save(true);
    private void OnReject(object sender, RoutedEventArgs e) => Save(false);

    private void Save(bool approve)
    {
        if (!AppServices.Ensure())
        {
            StatusText.Text = AppServices.Error;
            return;
        }
        var response = AppServices.ProjectEditor!.Review(_path, approve, ReviewerBox.Text.Trim(), NoteBox.Text.Trim());
        StatusText.Text = response.Ok ? (approve ? "已通过并写回" : "已驳回并写回") : (response.Error?.Code + ": " + response.Error?.Message);
    }
}
