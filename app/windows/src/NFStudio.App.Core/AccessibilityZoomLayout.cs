namespace NFStudio.App.Core;

/// <summary>
/// WCAG 1.4.4（文本 200%）/ 1.4.10（缩放到小视口仍可用）的可计算约束。
/// 纯几何，不引用 WinUI；文本缩放上限仍由 AppearanceOptions.MaxFontScalePercent 定义。
/// </summary>
public static class AccessibilityZoomLayout
{
    /// <summary>WCAG 1.4.4：文本可放大到 200% 而不丢内容。</summary>
    public const int RequiredTextScalePercent = 200;

    /// <summary>WinUI Segoe UI 默认行高约为字号的 1.33–1.4 倍；约束取保守的 1.4 倍。</summary>
    public const double LineHeightFactor = 1.4;

    /// <summary>缩放后一行文字需要的 DIP 高度（向上取整）。</summary>
    public static double RequiredLineHeight(double fontSize, int zoomPercent)
    {
        if (double.IsNaN(fontSize) || double.IsInfinity(fontSize) || fontSize <= 0) return 0;
        if (zoomPercent <= 0) zoomPercent = 100;
        return Math.Ceiling(fontSize * LineHeightFactor * zoomPercent / 100.0);
    }

    /// <summary>固定高度的容器能否容纳一行放大后的文本（不含 Padding）。</summary>
    public static bool FixedHeightFits(double fixedHeight, double fontSize, int zoomPercent = RequiredTextScalePercent)
        => fixedHeight >= RequiredLineHeight(fontSize, zoomPercent);

    /// <summary>显示缩放（100/150/200%）下的有效视口（DIP）：窗口 DIP ÷ 缩放比例。</summary>
    public static (double Width, double Height) EffectiveViewport(double windowWidth, double windowHeight, int displayZoomPercent)
    {
        var z = displayZoomPercent <= 0 ? 1.0 : displayZoomPercent / 100.0;
        return (Math.Max(0, windowWidth) / z, Math.Max(0, windowHeight) / z);
    }

    /// <summary>显示缩放到给定比例时，还能走停靠导航的最小窗口宽（DIP）。</summary>
    public static double DockedMinWindowWidthAtZoom(int displayZoomPercent)
        => ShellLayout.DockedMinWidth * (displayZoomPercent <= 0 ? 100 : displayZoomPercent) / 100.0;

    /// <summary>窗口 + 显示缩放下的导航模式（复用 ShellLayout 的宽度分档）。</summary>
    public static ShellNavMode ModeAtZoom(double windowWidth, int displayZoomPercent)
        => ShellLayout.ModeFor(EffectiveViewport(windowWidth, ShellLayout.DesignHeight, displayZoomPercent).Width);

    /// <summary>窗口 + 显示缩放下，内容区是否仍达到 ShellLayout 的可用底线（880×600）。</summary>
    public static bool IsUsableAtZoom(double windowWidth, double windowHeight, int displayZoomPercent)
    {
        var (w, h) = EffectiveViewport(windowWidth, windowHeight, displayZoomPercent);
        return ShellLayout.IsUsableAt(w, h);
    }
}