using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;

namespace NFStudio.App.Pages;

public sealed partial class ProjectDetailPage : Page
{
    public ProjectDetailPage()
    {
        InitializeComponent();
    }

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        base.OnNavigatedTo(e);
        var path = e.Parameter as string ?? "";
        var project = new ProjectStore().Read(path);
        if (project is null)
        {
            TitleText.Text = "项目读取失败";
            StatusText.Text = "";
            PathText.Text = path;
            return;
        }
        TitleText.Text = project.Title + " · " + project.Id;
        StatusText.Text = "状态：" + project.Status;
        PathText.Text = project.Path;
    }
}
