using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;

namespace NFStudio.App.Pages;

public sealed partial class ValidationPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    public ValidationPage()
    {
        InitializeComponent();
    }

    private void OnAnalyze(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) return;
        var report = new NFStudio.App.Core.TextValidationService().Analyze(_svc.Workbench.Require().Markdown);
        var stats = string.Join(UxText.Get("UxCode_PageUi_ListSeparator"), report.Stats);
        StatusText.Text = UxText.Format("UxCode_Validation_ScoreReportFormat", report.Score, stats, string.Join("\n", report.Issues));
    }

    private void OnFix(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) return;
        var workbench = _svc.Workbench.Require();
        workbench.SetMarkdown(new NFStudio.App.Core.TextValidationService().Fix(workbench.Markdown));
        StatusText.Text = UxText.Get("UxCode_Validation_FixedSpacingStatus");
    }

    private async void OnAiReview(object sender, RoutedEventArgs e)
    {
        try
        {
            if (!_svc.Ensure()) return;
            if (!_svc.AiConfig.IsConfigured) { StatusText.Text = UxText.Get("UxCode_Validation_AiNotConfigured"); return; }
            using var provider = new NFStudio.App.Core.OpenAiCompatibleProvider(_svc.AiConfig);
            var result = await provider.CompleteAsync(UxText.Get("UxCode_Validation_SystemPrompt"),
                UxText.Format("UxCode_Validation_ReviewPromptFormat", _svc.Workbench.Require().Markdown));
            StatusText.Text = result.Ok ? result.Text : result.Error;
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnAiReview"); }
    }

    private void OnStyle(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) return;
        var report = new NFStudio.App.Core.StyleFingerprintService().Analyze(_svc.Workbench.Require().Markdown);
        StatusText.Text = report.Fingerprint + "\n" + string.Join(UxText.Get("UxCode_PageUi_ListSeparator"), report.Stats)
            + (report.Terms.Count > 0 ? UxText.Format("UxCode_Validation_TermVariantsFormat", string.Join(UxText.Get("UxCode_Validation_TermSeparator"), report.Terms)) : "");
    }

    private void OnValidate(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) { StatusText.Text = _svc.Error; return; }
        var response = _svc.Validator.Require().Validate(PathBox.Text.Trim());
        StatusText.Text = response.Ok
            ? UxText.Get("UxCode_Validation_Passed")
            : (UxText.ErrorStatus(response.Error?.Code, response.Error?.Message, response.Error?.Fix));
    }
}
