using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;

namespace NFStudio.App.Pages;

public sealed partial class IadePage : Page
{
    public IadePage()
    {
        InitializeComponent();
    }

    private void OnCreate(object sender, RoutedEventArgs e)
    {
        if (!AppServices.Ensure()) { StatusText.Text = AppServices.Error; return; }
        var response = AppServices.Iade!.Create(SubjectBox.Text.Trim(), OperationBox.Text.Trim(), ActorBox.Text.Trim());
        StatusText.Text = response.Ok ? "已生成本机回执" : (response.Error?.Code + ": " + response.Error?.Message);
    }
}
