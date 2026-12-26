using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.Ui;

namespace NFStudio.App.Pages;

public sealed partial class BackupPage : CancellablePage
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
            var lease = PageOps.Begin();
            try
            {
                await PageOps.RunAsync(lease,
                    ct => BackgroundWork.Run(() => new BackupService().Restore(file.Path, ct), ct),
                    dest => StatusText.Text = UxText.Format("UxCode_Backup_RestoredFormat", dest));
            }
            catch (Exception ex)
            {
                if (PageOps.IsCurrent(lease)) StatusText.Text = UxText.Format("UxCode_Backup_RestoreFailedFormat", ex.Message);
            }
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnRestore"); }
    }

    private void OnCreate(object sender, RoutedEventArgs e) => _ = CreateAsync();

    // SR-17：整根 zip 放后台，不冻结 UI。
    private async Task CreateAsync()
    {
        var lease = PageOps.Begin();
        try
        {
            StatusText.Text = UxText.Get("UxCode_Backup_InProgress");
            await PageOps.RunAsync(lease,
                ct => BackgroundWork.Run(() => new BackupService().Create(HomePaths.DataHome(), ct), ct),
                path => StatusText.Text = UxText.Format("UxCode_Backup_BackedUpFormat", path));
        }
        catch (Exception ex)
        {
            if (PageOps.IsCurrent(lease)) StatusText.Text = UxText.Format("UxCode_Backup_CreateFailedFormat", ex.Message);
        }
    }
}
