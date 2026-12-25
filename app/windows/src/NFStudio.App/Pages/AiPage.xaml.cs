using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core;

namespace NFStudio.App.Pages;

public sealed partial class AiPage : CancellablePage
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
                var workbench = _svc.Workbench.Require();
                var context = workbench.Text;
                var prompt = "标题：" + workbench.Title + "\n\n正文：\n" + context[..Math.Min(context.Length, 6000)] + "\n\n指令：" + InstructionBox.Text;
                // SR-10：把 Scan 接到真实外发入口——外部正文/指令命中提示注入特征时不发送。
                var scan = new SecurityService().Scan(context + "\n" + InstructionBox.Text);
                if (!scan.Safe) { StatusText.Text = "已阻止发送：" + string.Join("；", scan.Issues); return; }
                var result = await provider.CompleteAsync("你是写作助手；只返回建议文本，不执行工具。", prompt);
                // SR-10：模型返回也按外部文本扫描；命中可疑特征则不展示、不可应用。
                var outputScan = new SecurityService().Scan(result.Text);
                if (!outputScan.Safe) { ResultBox.Text = ""; StatusText.Text = "已丢弃可疑的 AI 返回：" + string.Join("；", outputScan.Issues); return; }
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
        var applyScan = new SecurityService().Scan(ResultBox.Text);
        if (!applyScan.Safe) { StatusText.Text = "已阻止应用：" + string.Join("；", applyScan.Issues); return; }
        var workbench = _svc.Workbench.Require();
        workbench.SetText(workbench.Text + "\n\n" + ResultBox.Text);
        StatusText.Text = "已追加到正文；可回 Editor 继续编辑。";
    }
}
