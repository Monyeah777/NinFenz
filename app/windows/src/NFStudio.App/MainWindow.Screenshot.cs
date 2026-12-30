using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using NFStudio.App.Core;
using NFStudio.App.Core.Sharing;

namespace NFStudio.App;

/// <summary>
/// UX P2-4 可分享截图模式（partial）：
/// - 壳层开关 AppSettings.ScreenshotMode（默认关，settings.json 持久化，Changed 驱动重排）；
/// - 开启时隐藏版本 / ABI / 专家工作台入口，状态文字经 ShareSafeText 脱敏；
/// - 仅 ScreenshotPolicy 白名单里的日常编辑/阅读页照常显示；其余页面内容帧折叠并显示遮罩，
///   退出模式即刻恢复（不删数据、不改核心对象、不改变默认模式行为）。
/// </summary>
public sealed partial class MainWindow
{
    private bool _screenshotMaskBuilt;

    private void OnScreenshotModeClick(object sender, RoutedEventArgs e)
        => AppSettings.ToggleScreenshotMode();

    private void OnScreenshotMaskExitClick(object sender, RoutedEventArgs e)
        => AppSettings.SetScreenshotMode(false);

    /// <summary>由 ApplyMode / 页面导航调用：把截图模式的壳层与内容遮罩同步到当前状态（幂等）。</summary>
    private void ApplyScreenshotMode()
    {
        var on = AppSettings.ScreenshotMode;
        ScreenshotModeLink.Content = on ? UxText.Get("UxCode_MainWindowShot_ExitLabel") : UxText.Get("UxCode_MainWindowShot_EnterLabel");
        AutomationProperties.SetName(ScreenshotModeLink, on
            ? UxText.Get("UxCode_MainWindowShot_ExitAutomation")
            : UxText.Get("UxCode_MainWindowShot_EnterAutomation"));
        ScreenshotModeBadge.Visibility = on ? Visibility.Visible : Visibility.Collapsed;
        VersionText.Visibility = on ? Visibility.Collapsed : Visibility.Visible;
        ExpertWorkbenchToggle.Visibility = on ? Visibility.Collapsed : Visibility.Visible;
        SetPrimaryExpertEntryVisible(!on);
        if (on)
        {
            ResetReview();
            CloseOverlays();
            GlobalSearchBox.Text = ExpertFilterBox.Text = "";
            GlobalSearchList.Items.Clear();
            _paletteRows.Clear();
            _pickedResult = false;
            ScreenshotModeBadge.Text = UxText.Get("UxCode_Polish_Mask");
        }
        RenderRecent();
        ReviewLink.Visibility = on ? Visibility.Collapsed : Visibility.Visible;
        Title = "NF Studio · " + ShellContextText.Text + (on || _targetPath.Length == 0 ? "" : " · " + _targetPath);
        ToolTipService.SetToolTip(ScreenshotModeLink, on ? ScreenshotModeBadge.Text : AutomationProperties.GetName(ScreenshotModeLink));
        ApplyScreenshotPrivacy(on);
        RenderActionHistory();
    }

    /// <summary>主导航里代码生成的「专家工作台」按钮：截图模式隐藏，退出后恢复。</summary>
    private void SetPrimaryExpertEntryVisible(bool visible)
    {
        foreach (var child in PrimaryNavPanel.Children.OfType<Button>())
        {
            if (string.Equals(child.Tag as string, AppNavigation.ExpertWorkbenchId, StringComparison.Ordinal))
                child.Visibility = visible ? Visibility.Visible : Visibility.Collapsed;
        }
    }

    /// <summary>非白名单页面在截图模式下折叠内容帧（不进入可截图画面）；离开模式恢复可见。</summary>
    private void ApplyScreenshotPrivacy(bool on)
    {
        var masked = on && !ScreenshotPolicy.IsShareSafe(_currentPageKey);
        if (masked)
        {
            EnsureScreenshotPrivacyMask();
            ContentFrame.Visibility = Visibility.Collapsed;
            ScreenshotPrivacyMask.Visibility = Visibility.Visible;
            return;
        }
        ContentFrame.Visibility = Visibility.Visible;
        ScreenshotPrivacyMask.Visibility = Visibility.Collapsed;
    }

    private void EnsureScreenshotPrivacyMask()
    {
        if (_screenshotMaskBuilt) return;
        _screenshotMaskBuilt = true;
        ScreenshotPrivacyPanel.Children.Clear();
        var title = PrivacyLine(UxText.Get("UxCode_MainWindowShot_MaskTitle"), 22, true);
        AutomationProperties.SetName(title, UxText.Get("UxCode_MainWindowShot_MaskAutomation"));
        ScreenshotPrivacyPanel.Children.Add(title);
        ScreenshotPrivacyPanel.Children.Add(PrivacyLine(UxText.Get("UxCode_MainWindowShot_MaskBody"), 14, false));
        var exit = new HyperlinkButton { Content = UxText.Get("UxCode_MainWindowShot_MaskExitLabel") };
        AutomationProperties.SetName(exit, UxText.Get("UxCode_MainWindowShot_MaskExitAutomation"));
        exit.Click += OnScreenshotMaskExitClick;
        ScreenshotPrivacyPanel.Children.Add(exit);
        ScreenshotPrivacyPanel.Children.Add(PrivacyLine(UxText.Get("UxCode_MainWindowShot_MaskHint"), 12, false));
    }

    private static TextBlock PrivacyLine(string text, double size, bool bold) => new()
    {
        Text = text,
        FontSize = size,
        TextWrapping = TextWrapping.Wrap,
        FontWeight = bold ? Microsoft.UI.Text.FontWeights.SemiBold : Microsoft.UI.Text.FontWeights.Normal,
    };
}
