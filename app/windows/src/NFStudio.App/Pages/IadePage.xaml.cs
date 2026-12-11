using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using System.Text.Json.Nodes;

namespace NFStudio.App.Pages;

public sealed partial class IadePage : Page
{
    public IadePage()
    {
        InitializeComponent();
    }

    private async void OnVerify(object sender, RoutedEventArgs e)
    {
        if (!AppServices.Ensure()) { StatusText.Text = AppServices.Error; return; }
        var picker = new Windows.Storage.Pickers.FileOpenPicker();
        picker.FileTypeFilter.Add(".json");
        if (App.MainWindow is not null)
            WinRT.Interop.InitializeWithWindow.Initialize(picker, WinRT.Interop.WindowNative.GetWindowHandle(App.MainWindow));
        var file = await picker.PickSingleFileAsync();
        if (file is null) return;
        try
        {
            var receipt = JsonNode.Parse(await File.ReadAllTextAsync(file.Path)) as JsonObject;
            if (receipt is null) { StatusText.Text = "回执不是 JSON object"; return; }
            var response = AppServices.Iade!.Verify(receipt);
            StatusText.Text = response.Ok ? "验签通过" : (response.Error?.Code + ": " + response.Error?.Message);
        }
        catch (Exception ex)
        {
            StatusText.Text = "读取失败：" + ex.Message;
        }
    }

    private void OnCreate(object sender, RoutedEventArgs e)
    {
        if (!AppServices.Ensure()) { StatusText.Text = AppServices.Error; return; }
        var response = AppServices.Iade!.Create(SubjectBox.Text.Trim(), OperationBox.Text.Trim(), ActorBox.Text.Trim());
        StatusText.Text = response.Ok ? "已生成本机回执" : (response.Error?.Code + ": " + response.Error?.Message);
    }
}
