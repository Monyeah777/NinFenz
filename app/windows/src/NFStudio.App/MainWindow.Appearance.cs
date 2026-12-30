using System.Runtime.CompilerServices;
using Microsoft.UI.Dispatching;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Media.Animation;
using NFStudio.App.Core;

namespace NFStudio.App;

/// <summary>
/// UX P2-1 外观（partial）：启动与 AppSettings.Changed 时套用主题 / 壳层密度 / 界面字体缩放 / reduced-motion。
/// 不改任何 Page：字体缩放按可视树对 TextBlock / RichTextBlock / Control 的 FontSize 乘以偏好比例，
/// 基线存在 ConditionalWeakTable（每个元素只记一次，反复套用不会叠乘）。
/// 密度只收紧壳层（标题栏、工具条、导航内边距与项高）；页面内容保持自身间距。
/// </summary>
public sealed partial class MainWindow
{
    private sealed class FontScaleBaseline
    {
        public double Size { get; set; }
    }

    private readonly ConditionalWeakTable<DependencyObject, FontScaleBaseline> _fontScaleBases = new();
    private DispatcherQueueTimer? _fontScaleSettleTimer;
    private Storyboard? _overlayReveal;
    private FrameworkElement? _overlayRevealTarget;
    private FrameworkElement? _overlayResumeTarget;
    private double _overlayResumeOpacity;
    private int _appliedFontScalePercent = -1;
    private bool _appearanceReady;
    private bool _reduceMotion;

    /// <summary>窗口构造时调用一次（在 InitializeComponent 之后）：立即套用已持久化的偏好并挂上动态内容补扫。</summary>
    private void InitializeAppearance()
    {
        _appearanceReady = true;
        ApplyAppearance();
        RootGrid.LayoutUpdated += OnRootLayoutUpdated;
    }

    /// <summary>主题 / 密度 / 动效 / 字体缩放一起重新套用（AppSettings.Changed 时也走这里）。</summary>
    private void ApplyAppearance()
    {
        if (!_appearanceReady) return;
        ApplyThemePreference();
        ApplyDensityPreference();
        ApplyMotionPreference();
        ApplyFontScaleToTree(RootGrid);
        if (_shellLayoutReady) ApplyShellLayout(RootGrid.ActualWidth);
    }

    internal static void BindFloatingWindow(Window window)
    {
        if (window.Content is not FrameworkElement body) return;
        var title = window.Title;
        var mask = new TextBlock { Text = UxText.Get("UxCode_Polish_Mask"), TextWrapping = TextWrapping.Wrap, Margin = new Thickness(24) };
        var root = new Grid();
        window.Content = root;
        root.Children.Add(body);
        root.Children.Add(mask);
        void Refresh()
        {
            var on = AppSettings.ScreenshotMode;
            window.Title = on ? "NF Studio" : title;
            body.Visibility = on ? Visibility.Collapsed : Visibility.Visible;
            mask.Visibility = on ? Visibility.Visible : Visibility.Collapsed;
            if (App.MainWindow is MainWindow main)
            {
                root.RequestedTheme = main.RootGrid.RequestedTheme;
                main.ScaleFontTree(root, AppSettings.FontScalePercent);
            }
        }
        AppSettings.Changed += Refresh;
        window.Closed += (_, _) => AppSettings.Changed -= Refresh;
        root.Loaded += (_, _) => Refresh();
        Refresh();
    }

    private void ApplyThemePreference()
    {
        RootGrid.RequestedTheme = AppSettings.Theme switch
        {
            AppearanceOptions.ThemeLight => ElementTheme.Light,
            AppearanceOptions.ThemeDark => ElementTheme.Dark,
            _ => ElementTheme.Default,
        };
    }

    /// <summary>紧凑 / 舒适只作用于壳层 token；字体缩放达到 130% 时按设计规则回到舒适。</summary>
    private void ApplyDensityPreference()
    {
        var compact = AppearanceOptions.EffectiveDensityForFontScale(AppSettings.InterfaceDensity, AppSettings.FontScalePercent)
            == AppearanceOptions.DensityCompact;
        AppTitleBar.MinHeight = compact ? 28 : 32;
        ShellBar.MinHeight = compact ? 30 : 36;
        NavHeaderPanel.Padding = compact ? new Thickness(10, 10, 10, 4) : new Thickness(16, 16, 16, 8);
        NavHeaderPanel.Spacing = compact ? 4 : 8;
        NavScrollPanel.Padding = compact ? new Thickness(10, 0, 10, 10) : new Thickness(16, 0, 16, 16);
        NavScrollPanel.Spacing = compact ? 4 : 8;
        NavFooterPanel.Padding = compact ? new Thickness(10, 4, 10, 10) : new Thickness(16, 8, 16, 16);
        NavFooterPanel.Spacing = compact ? 2 : 6;
        NavPanel.Padding = compact ? new Thickness(10) : new Thickness(16);
        NavPanel.Spacing = compact ? 4 : 8;
        PrimaryNavPanel.Spacing = compact ? 2 : 4;
        RecentPanel.Spacing = compact ? 1 : 2;
        RecentHeaderText.Margin = compact ? new Thickness(0, 6, 0, 0) : new Thickness(0, 12, 0, 0);
        ApplyNavItemDensity(compact);
    }

    /// <summary>导航项是代码生成的（最近访问还会重建），所以密度单独按当前子项重套。</summary>
    private void ApplyNavItemDensity(bool compact)
    {
        foreach (var child in PrimaryNavPanel.Children)
        {
            if (child is not Button button) continue;
            if (compact) button.MinHeight = 28;
            else button.ClearValue(FrameworkElement.MinHeightProperty);
        }
        foreach (var child in RecentPanel.Children)
        {
            if (child is not HyperlinkButton link) continue;
            if (compact) link.MinHeight = 24;
            else link.ClearValue(FrameworkElement.MinHeightProperty);
        }
    }

    /// <summary>读取 Windows「显示动画」；跟随系统时才用。读不到时按允许动效处理，不阻断外观套用。</summary>
    private static bool SystemAnimationsEnabled()
    {
        try { return new Windows.UI.ViewManagement.UISettings().AnimationsEnabled; }
        catch (Exception swallowedEx)
        {
            StartupDiag.WriteCrash(swallowedEx, "swallowed");
            return true;
        }
    }

    private void ApplyMotionPreference()
    {
        _reduceMotion = AppearanceOptions.EffectiveReducedMotion(AppSettings.Motion, SystemAnimationsEnabled());
        if (!_reduceMotion) return;
        FinishOverlayReveal();
        _overlayResumeTarget = null;
        _overlayResumeOpacity = 0;
        ExpertWorkbenchPanel.Opacity = 1;
        CommandSearchOverlay.Opacity = 1;
        HelpOverlay.Opacity = 1;
    }

    /// <summary>覆盖层显示时的 150ms 淡入；reduced-motion（偏好或系统）直接落到终态，不建 Storyboard。</summary>
    private void PlayOverlayEntrance(FrameworkElement overlay)
    {
        if (!AppearanceOptions.ShouldAnimate(AppearanceOptions.OverlayRevealDurationMs, _reduceMotion))
        {
            FinishOverlayReveal();
            _overlayResumeTarget = null;
            _overlayResumeOpacity = 0;
            overlay.Opacity = 1;
            return;
        }
        // If the same overlay was closed mid-fade, resume from the opacity the user last saw.
        var from = ReferenceEquals(_overlayResumeTarget, overlay)
            ? Math.Clamp(_overlayResumeOpacity, 0, 1)
            : 0;
        _overlayResumeTarget = null;
        _overlayResumeOpacity = 0;
        FinishOverlayReveal(); // cancel any stale hidden reveal before starting another
        if (from >= 1) { overlay.Opacity = 1; return; }
        overlay.Opacity = from;
        var duration = TimeSpan.FromMilliseconds(
            AppearanceOptions.MotionDurationMs(AppearanceOptions.OverlayRevealDurationMs, _reduceMotion));
        var animation = new DoubleAnimation
        {
            From = from,
            To = 1,
            Duration = new Duration(duration),
            EasingFunction = new CubicEase { EasingMode = EasingMode.EaseOut },
        };
        Storyboard.SetTarget(animation, overlay);
        Storyboard.SetTargetProperty(animation, "Opacity");
        var storyboard = new Storyboard();
        storyboard.Children.Add(animation);
        _overlayReveal = storyboard;
        _overlayRevealTarget = overlay;
        storyboard.Completed += (_, _) =>
        {
            if (!ReferenceEquals(_overlayReveal, storyboard)) return;
            _overlayReveal = null;
            _overlayRevealTarget = null;
            overlay.Opacity = 1;
        };
        storyboard.Begin();
    }

    /// <summary>Remember a mid-fade visibility so an immediate re-open can continue from the current opacity.</summary>
    private void RememberOverlayRevealForResume()
    {
        if (_overlayReveal is null || _overlayRevealTarget is null) return;
        _overlayResumeTarget = _overlayRevealTarget;
        _overlayResumeOpacity = Math.Clamp(_overlayRevealTarget.Opacity, 0, 1);
    }

    /// <summary>F4: stopping a reveal must land on the final opaque state and drop its target, not leave a hidden animation running.</summary>
    private void FinishOverlayReveal()
    {
        _overlayReveal?.Stop();
        _overlayReveal = null;
        if (_overlayRevealTarget is not null) _overlayRevealTarget.Opacity = 1;
        _overlayRevealTarget = null;
    }

    /// <summary>页面导航 / 打开帮助后调用：立即扫一次，再在低优先级与短暂静置后补扫异步加入的内容。</summary>
    private void ScheduleAppearanceRefresh()
    {
        if (!_appearanceReady) return;
        ApplyNavItemDensity(AppearanceOptions.EffectiveDensityForFontScale(AppSettings.InterfaceDensity, AppSettings.FontScalePercent)
            == AppearanceOptions.DensityCompact);
       ApplyFontScaleToTree(RootGrid);
       DispatcherQueue.TryEnqueue(DispatcherQueuePriority.Low, () => ApplyFontScaleToTree(RootGrid));
        var timer = _fontScaleSettleTimer;
        if (timer is null)
        {
            timer = DispatcherQueue.CreateTimer();
            timer.Tick += OnFontScaleSettleTick;
            _fontScaleSettleTimer = timer;
        }
        timer.Interval = TimeSpan.FromMilliseconds(700);
        timer.IsRepeating = false;
        if (timer.IsRunning) timer.Stop();
        if (_appliedFontScalePercent != AppearanceOptions.DefaultFontScalePercent) timer.Start();
    }

    private void OnFontScaleSettleTick(DispatcherQueueTimer sender, object args) => ApplyFontScaleToTree(RootGrid);

    private void OnRootLayoutUpdated(object? sender, object e)
    {
        if (_appliedFontScalePercent == AppearanceOptions.DefaultFontScalePercent) return;
        var now = DateTime.UtcNow;
        if ((now - _lastFontScaleWalkUtc).TotalMilliseconds < 750) return;
        _lastFontScaleWalkUtc = now;
        ApplyFontScaleToTree(RootGrid);
    }

    private DateTime _lastFontScaleWalkUtc;

    private void ApplyFontScaleToTree(DependencyObject root)
    {
        var percent = AppSettings.FontScalePercent;
        if (percent == AppearanceOptions.DefaultFontScalePercent && _appliedFontScalePercent == percent) return;
        ScaleFontTree(root, percent);
        _appliedFontScalePercent = percent;
    }

    private void ScaleFontTree(DependencyObject node, int percent)
    {
        ScaleFontNode(node, percent);
        var count = VisualTreeHelper.GetChildrenCount(node);
        for (var i = 0; i < count; i++)
        {
            var child = VisualTreeHelper.GetChild(node, i);
            if (child is not null) ScaleFontTree(child, percent);
        }
    }

    private void ScaleFontNode(DependencyObject node, int percent)
    {
        switch (node)
        {
            case TextBlock text:
                text.FontSize = ScaleFontValue(text, text.FontSize, percent);
                break;
            case RichTextBlock rich:
                rich.FontSize = ScaleFontValue(rich, rich.FontSize, percent);
                break;
            case Control control:
                control.FontSize = ScaleFontValue(control, control.FontSize, percent);
                break;
        }
    }

    private double ScaleFontValue(DependencyObject node, double current, int percent)
    {
        if (double.IsNaN(current) || double.IsInfinity(current) || current <= 0) return current;
        if (_fontScaleBases.TryGetValue(node, out var baseline) && baseline is not null)
            return AppearanceOptions.ScaleFontSize(baseline.Size, percent);
        var saved = new FontScaleBaseline { Size = current };
        _fontScaleBases.Add(node, saved);
        return AppearanceOptions.ScaleFontSize(saved.Size, percent);
    }
}
