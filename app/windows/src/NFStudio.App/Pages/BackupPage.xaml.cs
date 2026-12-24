using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.Ui;

namespace NFStudio.App.Pages;

public sealed partial class BackupPage : Page
{
    private ServiceGraph _svc = ServiceGraph.Current;
    public BackupPage()
    {
        InitializeComponent();
        PageTitleText.Text = PageCopy.BackupTitle;
    }

    private async void OnRestore(object sender, RoutedEventArgs e)
    {
        try
        {
            var picker = new Windows.Storage.Pickers.FileOpenPicker();
            picker.FileTypeFilter.Add(".zip");
            WindowInterop.InitializePicker(picker, this);
            var file = await picker.PickSingleFileAsync();
            if (file is null) return;
            try
            {
                var dest = await BackgroundWork.Run(() => new BackupService().Restore(file.Path));
                StatusText.Text = "已恢复到：" + dest;
            }
            catch (Exception ex)
            {
                StatusText.Text = "恢复失败：" + ex.Message;
            }
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnRestore"); }
    }

    private void OnCreate(object sender, RoutedEventArgs e) => _ = CreateAsync();

    // SR-17：整根 zip 放后台，不冻结 UI。
    private async Task CreateAsync()
    {
        try
        {
            StatusText.Text = "备份中…（后台执行）";
            var path = await BackgroundWork.Run(() => new BackupService().Create(HomePaths.DataHome()));
            StatusText.Text = "已备份：" + path;
        }
        catch (Exception ex)
        {
            StatusText.Text = "备份失败：" + ex.Message;
        }
    }
}
