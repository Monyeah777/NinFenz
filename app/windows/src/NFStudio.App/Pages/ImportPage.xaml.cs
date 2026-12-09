using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;

namespace NFStudio.App.Pages;

public sealed partial class ImportPage : Page
{
    public ImportPage()
    {
        InitializeComponent();
    }

    private void OnDragOver(object sender, DragEventArgs e)
    {
        e.AcceptedOperation = Windows.ApplicationModel.DataTransfer.DataPackageOperation.Copy;
    }

    private async void OnDrop(object sender, DragEventArgs e)
    {
        if (!e.DataView.Contains(Windows.ApplicationModel.DataTransfer.StandardDataFormats.StorageItems)) return;
        var items = await e.DataView.GetStorageItemsAsync();
        var file = items.OfType<Windows.Storage.StorageFile>().FirstOrDefault();
        if (file is null) return;
        PathBox.Text = file.Path;
        if (AppServices.Ensure())
        {
            var ok = AppServices.Workbench!.Import(file.Path);
            StatusText.Text = ok ? AppServices.Workbench.Message : AppServices.Workbench.Error;
        }
    }

    private async void OnBrowse(object sender, RoutedEventArgs e)
    {
        var picker = new Windows.Storage.Pickers.FileOpenPicker();
        picker.FileTypeFilter.Add(".md");
        picker.FileTypeFilter.Add(".txt");
        picker.FileTypeFilter.Add(".json");
        picker.FileTypeFilter.Add(".pdf");
        picker.FileTypeFilter.Add(".docx");
        if (App.MainWindow is not null)
        {
            WinRT.Interop.InitializeWithWindow.Initialize(picker, WinRT.Interop.WindowNative.GetWindowHandle(App.MainWindow));
        }
        var file = await picker.PickSingleFileAsync();
        if (file is null) return;
        PathBox.Text = file.Path;
        StatusText.Text = "已选择 " + file.Name;
    }

    private void OnSample(object sender, RoutedEventArgs e)
    {
        if (!AppServices.Ensure()) { StatusText.Text = AppServices.Error; return; }
        var sample = Path.Combine(AppContext.BaseDirectory, "sample.md");
        File.WriteAllText(sample, "# 示例\n\n这是一份 P0 示例正文。\n", System.Text.Encoding.UTF8);
        var ok = AppServices.Workbench!.Import(sample);
        StatusText.Text = ok ? AppServices.Workbench.Message : AppServices.Workbench.Error;
    }

    private void OnImport(object sender, RoutedEventArgs e)
    {
        if (!AppServices.Ensure())
        {
            StatusText.Text = AppServices.Error;
            return;
        }
        var ok = AppServices.Workbench!.Import(PathBox.Text.Trim());
        StatusText.Text = ok ? AppServices.Workbench.Message : AppServices.Workbench.Error;
    }
}
