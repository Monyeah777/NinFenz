using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using NFStudio.App.Core;
using Windows.System;

namespace NFStudio.App;

/// <summary>
/// UX P2-2：壳层「帮助与快速说明」覆盖层（F1 / 工具条「帮助」）。
/// 内容全部来自 Core.HelpCenter；重看导览只投递 HomeTourReplay 请求并回到主页（复用既有 3 步导览，不清完成标记）；
/// 更新日志预览读随应用复制的 CHANGELOG.md，完整文件打不开时回退仓库链接。
/// 不新增 Page / XAML Button / x:Uid；内容在代码里构建，焦点陷阱复用 OnOverlayPreviewKeyDown。
/// </summary>
public sealed partial class MainWindow
{
    private bool _helpBuilt;

    /// <summary>窗口构造时调用：先把工具条「帮助」链接的文案/读屏名填上（英文模式同步）。</summary>
    private void InitializeHelp() => ApplyHelpCopy();

    private void OnHelpClick(object sender, RoutedEventArgs e) => OpenHelp();

    private void OnHelpAccelerator(KeyboardAccelerator sender, KeyboardAcceleratorInvokedEventArgs args)
    {
        if (IsFocusOutsideRootForShortcut()) return;
        OpenHelp();
        args.Handled = true;
    }

    private void OnHelpCloseClick(object sender, RoutedEventArgs e) => CloseOverlays(restoreFocus: true);

    private void OnHelpOverlayKeyDown(object sender, KeyRoutedEventArgs e)
    {
        if (e.Key != VirtualKey.Escape) return;
        CloseOverlays(restoreFocus: true);
        e.Handled = true;
    }

    private void OpenHelp()
    {
        HideReview(false);
        RememberOverlayOpener();
        ExpertWorkbenchPanel.Visibility = Visibility.Collapsed;
        CommandSearchOverlay.Visibility = Visibility.Collapsed;
        CloseNavDrawer();
        BuildHelpOnce();
        HelpTitle.Text = HelpCenter.Title() + " · " + ShellContextText.Text;
        HelpStatusText.Text = UxText.Get("UxCode_Polish_ScopeHint") + " " + HelpCenter.TourHint();
        HelpOverlay.Visibility = Visibility.Visible;
        PlayOverlayEntrance(HelpOverlay);
        ApplyFontScaleToTree(HelpOverlay);
        HelpCloseLink.Focus(FocusState.Programmatic);
    }

    /// <summary>复用既有 onboarding：只投递一次性请求，随后回到 ImportPage（主页）从头展示 3 步。</summary>
    private void OnHelpReplayTourClick(object sender, RoutedEventArgs e)
    {
        HomeTourReplay.Request();
        CloseOverlays();
        ContentFrame.Navigate(typeof(Pages.ImportPage), _svc);
    }

    private async void OnHelpChangelogClick(object sender, RoutedEventArgs e)
    {
        try
        {
            var path = HelpChangelog.Locate();
            if (path is not null && TryOpenWithShell(path))
            {
                HelpStatusText.Text = HelpCenter.ChangelogOpened();
                return;
            }
            var opened = await Launcher.LaunchUriAsync(new Uri(HelpChangelog.RepositoryUrl));
            HelpStatusText.Text = opened ? HelpCenter.ChangelogOpened() : HelpCenter.ChangelogLinkFailed();
        }
        catch (Exception uiEx)
        {
            App.ReportUiException(uiEx, "OnHelpChangelogClick");
            HelpStatusText.Text = HelpCenter.ChangelogLinkFailed();
        }
    }

    private static bool TryOpenWithShell(string path)
    {
        try
        {
            System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo(path) { UseShellExecute = true });
            return true;
        }
        catch (System.ComponentModel.Win32Exception) { return false; }
        catch (InvalidOperationException) { return false; }
    }

    private void BuildHelpOnce()
    {
        if (_helpBuilt) return;
        _helpBuilt = true;
        ApplyHelpCopy();
        HelpContent.Children.Clear();
        HelpContent.Children.Add(BuildHelpTopicsSection());
        HelpContent.Children.Add(BuildHelpShortcutsSection());
        HelpContent.Children.Add(BuildHelpChangelogSection());
    }

    private void ApplyHelpCopy()
    {
        HelpTitle.Text = HelpCenter.Title();
        HelpIntro.Text = HelpCenter.Intro();
        HelpCloseLink.Content = HelpCenter.CloseText();
        AutomationProperties.SetName(HelpCloseLink, HelpCenter.CloseText());
        HelpReplayTourLink.Content = HelpCenter.TourReplayText();
        AutomationProperties.SetName(HelpReplayTourLink, HelpCenter.TourReplayText());
        HelpChangelogLink.Content = HelpCenter.ChangelogLinkText();
        AutomationProperties.SetName(HelpChangelogLink, HelpCenter.ChangelogLinkText());
        HelpStatusText.Text = HelpCenter.TourHint();
        HelpLink.Content = HelpCenter.ShellLinkText();
        // UxCode_* is resolvable by ResourceLoader; the dotted help.shell_link_tip key was
        // observed in UIA as a raw key at startup (Windows App SDK dotted-key issue).
        var helpLinkTip = UxText.Get("UxCode_HelpLinkTip");
        AutomationProperties.SetName(HelpLink, helpLinkTip);
        ToolTipService.SetToolTip(HelpLink, helpLinkTip);
    }

    private static StackPanel BuildHelpTopicsSection()
    {
        var panel = new StackPanel { Spacing = 8 };
        panel.Children.Add(HelpLine(HelpCenter.QuickHeading(), 16, true));
        foreach (var topic in HelpCenter.Topics())
        {
            var block = new StackPanel { Spacing = 2 };
            block.Children.Add(HelpLine(topic.Title, 14, true));
            block.Children.Add(HelpLine(topic.Body, 13));
            panel.Children.Add(block);
        }
        return panel;
    }

    private static StackPanel BuildHelpShortcutsSection()
    {
        var panel = new StackPanel { Spacing = 4 };
        panel.Children.Add(HelpLine(HelpCenter.ShortcutsHeading(), 16, true));
        foreach (var shortcut in HelpCenter.Shortcuts())
            panel.Children.Add(HelpLine(shortcut.Keys + "   ·   " + shortcut.Action, 13));
        return panel;
    }

    private static StackPanel BuildHelpChangelogSection()
    {
        var panel = new StackPanel { Spacing = 4 };
        panel.Children.Add(HelpLine(HelpCenter.ChangelogHeading(), 16, true));
        var release = HelpChangelog.Latest(HelpChangelog.ReadBundled());
        if (release is null)
        {
            panel.Children.Add(HelpLine(HelpCenter.ChangelogMissing(), 13));
            return panel;
        }
        panel.Children.Add(HelpLine(HelpCenter.ChangelogSource(), 12));
        panel.Children.Add(HelpLine(release.Heading, 14, true));
        foreach (var highlight in release.Highlights)
            panel.Children.Add(HelpLine("•  " + highlight, 13));
        return panel;
    }

    private static TextBlock HelpLine(string text, double size, bool bold = false) => new()
    {
        Text = text,
        FontSize = size,
        TextWrapping = TextWrapping.Wrap,
        FontWeight = bold ? Microsoft.UI.Text.FontWeights.SemiBold : Microsoft.UI.Text.FontWeights.Normal,
    };
}
