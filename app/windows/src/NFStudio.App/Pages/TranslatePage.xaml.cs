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
        SourceBox.Text = AppServices.Workbench!.Text;
        var memory = new NFStudio.App.Core.TranslationMemory(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), "NFStudio"));
        var hit = memory.Lookup(SourceBox.Text, target);
        if (hit is not null) { ResultBox.Text = hit; StatusText.Text = "命中翻译记忆"; return; }
        using var provider = new OpenAiCompatibleProvider(AppServices.AiConfig);
        var result = await new TranslationService(provider).TranslateAsync(SourceBox.Text, target + new NFStudio.App.Core.Glossary().Prompt(GlossaryBox.Text));
        ResultBox.Text = result.Text;
        if (result.Ok) memory.Remember(SourceBox.Text, result.Text, target);
        ResultBox.FlowDirection = RtlBox.IsChecked == true ? FlowDirection.RightToLeft : FlowDirection.LeftToRight;
        StatusText.Text = result.Ok ? "已生成译文；已写翻译记忆" : result.Error;
    }

    private void OnTranslateBlock(object sender, RoutedEventArgs e) => OnTranslate(sender, e);

    private async void OnBatch(object sender, RoutedEventArgs e)
    {
        if (!AppServices.Ensure()) return;
        if (!AppServices.AiConfig.IsConfigured) { StatusText.Text = "未配置 AI/联网；离线不批量翻译。"; return; }
        var target = (TargetBox.SelectedItem as ComboBoxItem)?.Content?.ToString() ?? "English";
        using var provider = new OpenAiCompatibleProvider(AppServices.AiConfig);
        var result = await new NFStudio.App.Core.BatchTranslationService(provider).TranslateAsync(AppServices.Workbench!.Text, target, GlossaryBox.Text);
        ResultBox.Text = result.Text;
        StatusText.Text = result.Ok ? "已翻译 " + result.Sections.Count + " 节；未自动写回" : result.Error;
    }

    private void OnMemory(object sender, RoutedEventArgs e)
    {
        var memory = new NFStudio.App.Core.TranslationMemory(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), "NFStudio"));
        StatusText.Text = "翻译记忆 " + memory.Count + " 条";
    }
}
