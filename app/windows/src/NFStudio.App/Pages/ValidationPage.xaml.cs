using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;

namespace NFStudio.App.Pages;

public sealed partial class ValidationPage : Page
{
    public ValidationPage()
    {
        InitializeComponent();
    }

    private void OnAnalyze(object sender, RoutedEventArgs e)
    {
        if (!AppServices.Ensure()) return;
        var report = new NFStudio.App.Core.TextValidationService().Analyze(AppServices.Workbench!.Markdown);
        StatusText.Text = $"评分 {report.Score}\n{string.Join("；", report.Stats)}\n{string.Join("\n", report.Issues)}";
    }

    private void OnFix(object sender, RoutedEventArgs e)
    {
        if (!AppServices.Ensure()) return;
        AppServices.Workbench!.SetMarkdown(new NFStudio.App.Core.TextValidationService().Fix(AppServices.Workbench.Markdown));
        StatusText.Text = "已修复装配结果里的连续空格/多余空行；再次装配会按草稿重算。";
    }

    private async void OnAiReview(object sender, RoutedEventArgs e)
    {
        if (!AppServices.Ensure()) return;
        if (!AppServices.AiConfig.IsConfigured) { StatusText.Text = "未配置 AI/联网；离线不评审。"; return; }
        using var provider = new NFStudio.App.Core.OpenAiCompatibleProvider(AppServices.AiConfig);
        var result = await provider.CompleteAsync("你是编辑；只给问题清单，不执行工具。", "评审以下 Markdown：\n" + AppServices.Workbench!.Markdown);
        StatusText.Text = result.Ok ? result.Text : result.Error;
    }

    private void OnStyle(object sender, RoutedEventArgs e)
    {
        if (!AppServices.Ensure()) return;
        var report = new NFStudio.App.Core.StyleFingerprintService().Analyze(AppServices.Workbench!.Markdown);
        StatusText.Text = report.Fingerprint + "\n" + string.Join("；", report.Stats) + (report.Terms.Count > 0 ? "\n术语变体：" + string.Join("、", report.Terms) : "");
    }

    private void OnValidate(object sender, RoutedEventArgs e)
    {
        if (!AppServices.Ensure()) { StatusText.Text = AppServices.Error; return; }
        var response = AppServices.Validator!.Validate(PathBox.Text.Trim());
        StatusText.Text = response.Ok
            ? "校验通过"
            : (response.Error?.Code + ": " + response.Error?.Message);
    }
}
