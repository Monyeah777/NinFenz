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

    private async void OnRestore(object sender, RoutedEventArgs e)
    {
        var picker = new Windows.Storage.Pickers.FileOpenPicker();
        picker.FileTypeFilter.Add(".zip");
        if (App.MainWindow is not null)
            WinRT.Interop.InitializeWithWindow.Initialize(picker, WinRT.Interop.WindowNative.GetWindowHandle(App.MainWindow));
        var file = await picker.PickSingleFileAsync();
        if (file is null) return;
        try
        {
            var dest = new BackupService().Restore(file.Path);
            StatusText.Text = "已恢复到：" + dest;
        }
        catch (Exception ex)
        {
            StatusText.Text = "恢复失败：" + ex.Message;
        }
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
