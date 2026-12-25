using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core;

namespace NFStudio.App.Pages;

public sealed partial class StylePage : CancellablePage
{
    private ServiceGraph _svc = ServiceGraph.Current;
    public StylePage()
    {
        InitializeComponent();
        FontSlider.Value = StyleSettings.ReaderFontSize;
    }

    private NFStudio.App.Core.StyleProfile? _profile;

    private void OnExtract(object sender, RoutedEventArgs e)
    {
        if (!_svc.Ensure()) return;
        _profile = new NFStudio.App.Core.StyleProfileService().Extract(_svc.Workbench.Require().Markdown, NameBox.Text.Trim());
        _profile = _profile with
        {
            Terms = TermsBox.Text.Split(',', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries),
            Banned = BannedBox.Text.Split(',', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries)
        };
        StatusText.Text = "已提取：" + _profile.Fingerprint;
    }

    private void OnSave(object sender, RoutedEventArgs e)
    {
        if (_profile is null) { StatusText.Text = "先提取档案"; return; }
        new NFStudio.App.Core.StyleProfileService().Save(_profile, NFStudio.App.Core.HomePaths.DataHome());
        StatusText.Text = "已保存风格档案";
    }

    private void OnCheck(object sender, RoutedEventArgs e)
    {
        if (_profile is null || !_svc.Ensure()) { StatusText.Text = "先提取档案"; return; }
        var check = new NFStudio.App.Core.StyleProfileService().Check(_svc.Workbench.Require().Markdown, _profile);
        StatusText.Text = "评分 " + check.Score + (check.Issues.Count == 0 ? " · 通过" : " · " + string.Join("；", check.Issues));
    }

    private async void OnTransfer(object sender, RoutedEventArgs e)
    {
        try
        {
            if (_profile is null || !_svc.Ensure()) { StatusText.Text = "先提取档案"; return; }
            if (!_svc.AiConfig.IsConfigured) { StatusText.Text = "未配置 AI/联网；离线不迁移。"; return; }
            using var provider = new OpenAiCompatibleProvider(_svc.AiConfig);
            var result = await new NFStudio.App.Core.StyleProfileService().TransferAsync(provider, _svc.Workbench.Require().Markdown, "English", _profile);
            StatusText.Text = result.Ok ? result.Text : result.Error;
        }
        catch (Exception uiEx) { App.ReportUiException(uiEx, "OnTransfer"); }
    }

    private void OnApply(object sender, RoutedEventArgs e)
    {
        StyleSettings.ReaderFontSize = FontSlider.Value;
        StatusText.Text = "阅读字号：" + FontSlider.Value.ToString("0");
    }
}
