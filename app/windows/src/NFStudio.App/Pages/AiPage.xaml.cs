using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core;

namespace NFStudio.App.Pages;

public sealed partial class AiPage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    private (string Title, string Body, string Request)? _origin;
    public AiPage()
    {
        InitializeComponent();
        StatusText.Text = _svc.AiConfig.IsConfigured
            ? UxText.Get("UxCode_Ai_ConfiguredStatus")
            : UxText.Get("UxCode_Ai_OfflineStatus");
    }

    private async void OnGenerate(object sender, RoutedEventArgs e)
    {
        try
        {
            if (!_svc.Ensure()) { StatusText.Text = _svc.Error; return; }
            if (InstructionBox.Text.Trim().Length == 0) { StatusText.Text = UxText.Get("UxCode_Ai_InstructionRequired"); return; }
            GenerateButton.IsEnabled = false;
            StatusText.Text = UxText.Get("UxCode_Ai_GeneratingStatus");
            var lease = PageOps.Begin();
            _origin = null;
            ResultBox.Text = "";
            try
            {
                IAiProvider provider = _svc.AiConfig.IsConfigured
                    ? new OpenAiCompatibleProvider(_svc.AiConfig)
                    : new OfflineAiProvider();
                var workbench = _svc.Workbench.Require();
                var context = workbench.Text;
                var origin = (workbench.Title, context, InstructionBox.Text);
                SourcePreview.Text = context[..Math.Min(context.Length, 6000)];
                SourcePreview.Header = UxText.Format("UxCode_Polish_Original", workbench.Title, SourcePreview.Text.Length, context.Length);
                var prompt = UxText.Format("UxCode_Ai_PromptFormat", workbench.Title,
                    context[..Math.Min(context.Length, 6000)], InstructionBox.Text);
                // SR-10：把 Scan 接到真实外发入口——外部正文/指令命中提示注入特征时不发送。
                var scan = new SecurityService().Scan(context + "\n" + InstructionBox.Text);
                if (!scan.Safe) { StatusText.Text = UxText.Format("UxCode_Ai_BlockedSendFormat", string.Join("；", scan.Issues)); return; }
                var result = await provider.CompleteAsync(UxText.Get("UxCode_Ai_SystemPrompt"), prompt);
                if (!PageOps.IsCurrent(lease)) return;
                // SR-10：模型返回也按外部文本扫描；命中可疑特征则不展示、不可应用。
                var outputScan = new SecurityService().Scan(result.Text);
                if (!outputScan.Safe) { ResultBox.Text = ""; StatusText.Text = UxText.Format("UxCode_Ai_SuspiciousOutputDiscardedFormat", string.Join("；", outputScan.Issues)); return; }
                if (result.Ok) _origin = origin;
                ResultBox.Text = result.Ok ? result.Text : "";
                if (result.Ok && origin != (workbench.Title, workbench.Text, InstructionBox.Text))
                { StatusText.Text = UxText.Get("UxCode_Polish_Stale"); return; }
                StatusText.Text = result.Ok ? UxText.Get("UxCode_Ai_SuggestionReady") : result.Error;
            }
            finally
            {
                GenerateButton.IsEnabled = true;
            }
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnGenerate"); }
    }

    private async void OnApply(object sender, RoutedEventArgs e)
    {
        try
        {
            if (!_svc.Ensure()) return;
            if (ResultBox.Text.Length == 0) { StatusText.Text = UxText.Get("UxCode_Ai_NoSuggestionToApply"); return; }
            var applyScan = new SecurityService().Scan(ResultBox.Text);
            if (!applyScan.Safe) { StatusText.Text = UxText.Format("UxCode_Ai_BlockedApplyFormat", string.Join("；", applyScan.Issues)); return; }
            var workbench = _svc.Workbench.Require();
            if (_origin is not { } captured || captured != (workbench.Title, workbench.Text, InstructionBox.Text))
            { StatusText.Text = UxText.Get("UxCode_Polish_Stale"); return; }
            var dialog = new ContentDialog
            {
                XamlRoot = XamlRoot,
                Title = UxText.Get("UxCode_Ai_ApplyDialogTitle"),
                Content = new TextBlock { Text = UxText.Get("UxCode_Ai_ApplyDialogBody"), TextWrapping = TextWrapping.Wrap },
                PrimaryButtonText = UxText.Get("UxCode_Ai_ApplyDialogPrimary"),
                CloseButtonText = UxText.Get("UxCode_Ai_ApplyDialogCancel"),
                DefaultButton = ContentDialogButton.Close
            };
            if (await dialog.ShowAsync() != ContentDialogResult.Primary) return;
            workbench.SetText(workbench.Text + "\n\n" + ResultBox.Text);
            _origin = null;
            StatusText.Text = UxText.Get("UxCode_Ai_AppliedToBody");
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "Ai.Apply"); }
    }
}
