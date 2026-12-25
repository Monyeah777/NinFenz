using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core;

namespace NFStudio.App.Pages;

public sealed partial class TranslatePage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    public TranslatePage()
    {
        InitializeComponent();
        if (_svc.Ensure())
        {
            SectionBox.Items.Add("整篇");
            foreach (var section in BatchTranslationService.SplitSections(_svc.Workbench.Require().Text))
                SectionBox.Items.Add(section.Split('\n')[0].Trim());
            SectionBox.SelectedIndex = 0;
        }
    }

    private async void OnTranslate(object sender, RoutedEventArgs e)
    {
        try
        {
            if (!_svc.Ensure()) { StatusText.Text = _svc.Error; return; }
            if (!_svc.AiConfig.IsConfigured) { StatusText.Text = "未配置 AI/联网；离线模式不翻译。"; return; }
            var target = (TargetBox.SelectedItem as ComboBoxItem)?.Content?.ToString() ?? "English";
            SourceBox.Text = _svc.Workbench.Require().Text;
            var memory = new NFStudio.App.Core.TranslationMemory(NFStudio.App.Core.HomePaths.DataHome());
            var hit = memory.Lookup(SourceBox.Text, target);
            if (hit is not null) { ResultBox.Text = hit; StatusText.Text = "命中翻译记忆"; return; }
            using var provider = new OpenAiCompatibleProvider(_svc.AiConfig);
            var result = await new TranslationService(provider).TranslateAsync(SourceBox.Text, target + new NFStudio.App.Core.Glossary().Prompt(GlossaryBox.Text));
            ResultBox.Text = result.Text;
            if (result.Ok) memory.Remember(SourceBox.Text, result.Text, target);
            ResultBox.FlowDirection = RtlBox.IsChecked == true ? FlowDirection.RightToLeft : FlowDirection.LeftToRight;
            StatusText.Text = result.Ok ? "已生成译文；已写翻译记忆" : result.Error;
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnTranslate"); }
    }

    private async void OnTranslateBlock(object sender, RoutedEventArgs e)
    {
        try
        {
            if (!_svc.Ensure()) { StatusText.Text = _svc.Error; return; }
            if (!_svc.AiConfig.IsConfigured) { StatusText.Text = "未配置 AI/联网；离线模式不翻译。"; return; }
            var sections = BatchTranslationService.SplitSections(_svc.Workbench.Require().Text);
            var index = SectionBox.SelectedIndex - 1;
            if (index < 0 || index >= sections.Count) { OnTranslate(sender, e); return; }
            var target = (TargetBox.SelectedItem as ComboBoxItem)?.Content?.ToString() ?? "English";
            SourceBox.Text = sections[index];
            var memory = new NFStudio.App.Core.TranslationMemory(NFStudio.App.Core.HomePaths.DataHome());
            var hit = memory.Lookup(SourceBox.Text, target);
            if (hit is not null) { ResultBox.Text = hit; StatusText.Text = "命中翻译记忆"; return; }
            using var provider = new OpenAiCompatibleProvider(_svc.AiConfig);
            var result = await new TranslationService(provider).TranslateAsync(SourceBox.Text, target + new NFStudio.App.Core.Glossary().Prompt(GlossaryBox.Text));
            ResultBox.Text = result.Text;
            if (result.Ok) memory.Remember(SourceBox.Text, result.Text, target);
            ResultBox.FlowDirection = RtlBox.IsChecked == true ? FlowDirection.RightToLeft : FlowDirection.LeftToRight;
            StatusText.Text = result.Ok ? "已翻译所选块；已写翻译记忆" : result.Error;
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnTranslateBlock"); }
    }

    private async void OnBatch(object sender, RoutedEventArgs e)
    {
        try
        {
            if (!_svc.Ensure()) return;
            if (!_svc.AiConfig.IsConfigured) { StatusText.Text = "未配置 AI/联网；离线不批量翻译。"; return; }
            var target = (TargetBox.SelectedItem as ComboBoxItem)?.Content?.ToString() ?? "English";
            using var provider = new OpenAiCompatibleProvider(_svc.AiConfig);
            var result = await new NFStudio.App.Core.BatchTranslationService(provider).TranslateAsync(_svc.Workbench.Require().Text, target, GlossaryBox.Text);
            ResultBox.Text = result.Text;
            StatusText.Text = result.Ok ? "已翻译 " + result.Sections.Count + " 节；未自动写回" : result.Error;
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnBatch"); }
    }

    private void OnBilingual(object sender, RoutedEventArgs e)
    {
        var report = new NFStudio.App.Core.BilingualAligner().Analyze(SourceBox.Text, ResultBox.Text, GlossaryBox.Text);
        BilingualText.Text = $"对齐 {report.Pairs.Count} 段 · 风格偏差 {report.StyleDelta:0.00}" +
            (report.GlossaryIssues.Count == 0 ? " · 术语通过" : " · " + string.Join("；", report.GlossaryIssues));
    }

    private void OnMemory(object sender, RoutedEventArgs e)
    {
        var memory = new NFStudio.App.Core.TranslationMemory(NFStudio.App.Core.HomePaths.DataHome());
        StatusText.Text = "翻译记忆 " + memory.Count + " 条";
    }
}
