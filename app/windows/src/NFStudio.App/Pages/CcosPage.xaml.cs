using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core;

namespace NFStudio.App.Pages;

public sealed partial class CcosPage : Page
{
    public CcosPage()
    {
        InitializeComponent();
    }

    private async void OnImport(object sender, RoutedEventArgs e)
    {
        if (!AppServices.Ensure()) { StatusText.Text = AppServices.Error; return; }
        var picker = new Windows.Storage.Pickers.FileOpenPicker();
        picker.FileTypeFilter.Add(".json");
        if (App.MainWindow is not null)
            WinRT.Interop.InitializeWithWindow.Initialize(picker, WinRT.Interop.WindowNative.GetWindowHandle(App.MainWindow));
        var result = await picker.PickSingleFileAsync();
        if (result is null) return;
        var taskPath = Path.Combine(Path.GetDirectoryName(result.Path)!, "..", "tasks", TaskBox.Text.Trim() + ".json");
        var response = AppServices.Ccos!.ImportResult(taskPath, result.Path);
        StatusText.Text = response.Ok ? "结果校验通过（未执行 agent）" : (response.Error?.Code + ": " + response.Error?.Message);
    }

    private void OnBuild(object sender, RoutedEventArgs e)
    {
        if (!AppServices.Ensure()) { StatusText.Text = AppServices.Error; return; }
        if (!int.TryParse(BudgetBox.Text.Trim(), out var seconds) || seconds <= 0) { StatusText.Text = "max_seconds 非法"; return; }
        var response = AppServices.Ccos!.BuildTask(ProjectBox.Text.Trim(), TaskBox.Text.Trim(), CreatedBox.Text.Trim(), seconds);
        StatusText.Text = response.Ok ? "已生成 CCOS 任务" : (response.Error?.Code + ": " + response.Error?.Message);
    }
}
