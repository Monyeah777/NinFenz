using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core;

namespace NFStudio.App.Pages;

public sealed partial class BackupPage : Page
{
    public BackupPage()
    {
        InitializeComponent();
    }

    private void OnCreate(object sender, RoutedEventArgs e)
    {
        try
        {
            var home = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
            var path = new BackupService().Create(Path.Combine(home, "NFStudio"));
            StatusText.Text = "已备份：" + path;
        }
        catch (Exception ex)
        {
            StatusText.Text = "备份失败：" + ex.Message;
        }
    }
}
