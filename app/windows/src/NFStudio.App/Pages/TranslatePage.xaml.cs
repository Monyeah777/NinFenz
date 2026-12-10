using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core;

namespace NFStudio.App.Pages;

public sealed partial class TranslatePage : Page
{
    public TranslatePage()
    {
        InitializeComponent();
    }

    private async void OnTranslate(object sender, RoutedEventArgs e)
    {
        if (!AppServices.Ensure()) { StatusText.Text = AppServices.Error; return; }
        if (!AppServices.AiConfig.IsConfigured) { StatusText.Text = "未配置 AI/联网；离线模式不翻译。"; return; }
        var target = (TargetBox.SelectedItem as ComboBoxItem)?.Content?.ToString() ?? "English";
        using var provider = new OpenAiCompatibleProvider(AppServices.AiConfig);
        var result = await new TranslationService(provider).TranslateAsync(AppServices.Workbench!.Text, target);
        ResultBox.Text = result.Text;
        StatusText.Text = result.Ok ? "已生成译文；未自动写回" : result.Error;
    }
}
