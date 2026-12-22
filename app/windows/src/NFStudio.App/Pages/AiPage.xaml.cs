using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core;

namespace NFStudio.App.Pages;

public sealed partial class AiPage : Page
{
    private ServiceGraph _svc = ServiceGraph.Current;
    public AiPage()
    {
        InitializeComponent();
        StatusText.Text = _svc.AiConfig.IsConfigured
            ? "AI 已配置；请求会显式联网。"
            : "离线模式：未配置 API，不会生成建议。";
    }

    private async void OnGenerate(object sender, RoutedEventArgs e)
    {
        try
        {
            if (!_svc.Ensure()) { StatusText.Text = _svc.Error; return; }
            if (InstructionBox.Text.Trim().Length == 0) { StatusText.Text = "先写指令。"; return; }
            GenerateButton.IsEnabled = false;
            try
            {
                IAiProvider provider = _svc.AiConfig.IsConfigured
                    ? new OpenAiCompatibleProvider(_svc.AiConfig)
                    : new OfflineAiProvider();
                var context = _svc.Workbench!.Text;
                var prompt = "标题：" + _svc.Workbench.Title + "\n\n正文：\n" + context[..Math.Min(context.Length, 6000)] + "\n\n指令：" + InstructionBox.Text;
                var result = await provider.CompleteAsync("你是写作助手；只返回建议文本，不执行工具。", prompt);
                ResultBox.Text = result.Text;
                StatusText.Text = result.Ok ? "已生成建议（未自动写入正文）" : result.Error;
            }
            finally
            {
                GenerateButton.IsEnabled = true;
            }
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnGenerate"); }
    }

    private void OnApply(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) return;
        if (ResultBox.Text.Length == 0) { StatusText.Text = "没有可应用的建议。"; return; }
        _svc.Workbench!.SetText(_svc.Workbench.Text + "\n\n" + ResultBox.Text);
        StatusText.Text = "已追加到正文；可回 Editor 继续编辑。";
    }
}
