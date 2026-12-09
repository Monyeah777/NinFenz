using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core;

namespace NFStudio.App.Pages;

public sealed partial class BoardPage : Page
{
    public BoardPage()
    {
        InitializeComponent();
        var projects = new ProjectStore().List();
        var packs = new PackStore().List();
        SummaryText.Text = projects.Count + " 个项目 · " + packs.Count + " 个 Pack";
        var latest = projects.OrderByDescending(p => File.GetLastWriteTimeUtc(p.Path)).FirstOrDefault();
        LatestText.Text = latest is null ? "没有最近项目。" : "最近：" + latest.Title + " · " + latest.Status;
    }
}
