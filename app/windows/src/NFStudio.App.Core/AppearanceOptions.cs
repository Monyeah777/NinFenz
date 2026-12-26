namespace NFStudio.App.Core;

/// <summary>
/// UX P2-1 外观偏好的纯逻辑（可脱离 WinUI 单测）：主题三档、壳层密度、
/// 界面字体缩放 90-200%（WCAG 1.4.4：文本可放大到 200%）、动效偏好（跟随系统 / 减少 / 允许）。
/// 只做归一化与计算，不读写盘；AppSettings 负责持久化，App 层负责套用。
/// </summary>
public static class AppearanceOptions
{
    public const string ThemeSystem = "System";
    public const string ThemeLight = "Light";
    public const string ThemeDark = "Dark";
    public const string DensityComfortable = "Comfortable";
    public const string DensityCompact = "Compact";
    public const string MotionSystem = "System";
    public const string MotionReduce = "Reduce";
    public const string MotionAllow = "Allow";
    public const int DefaultFontScalePercent = 100;
    public const int MinFontScalePercent = 90;
    public const int MaxFontScalePercent = 200;
    public const int FontScaleStepPercent = 10;
    public const int DenseFontScaleCutoffPercent = 130;
    public const double OverlayRevealDurationMs = 150;

    public static string NormalizeTheme(string? value) => FirstOr(value, ThemeSystem, ThemeLight, ThemeDark);

    public static string NormalizeDensity(string? value) => FirstOr(value, DensityComfortable, DensityCompact);

    public static string NormalizeMotion(string? value) => FirstOr(value, MotionSystem, MotionReduce, MotionAllow);

    private static string FirstOr(string? value, params string[] allowed)
    {
        foreach (var option in allowed)
            if (string.Equals(option, (value ?? "").Trim(), StringComparison.OrdinalIgnoreCase)) return option;
        return allowed[0];
    }

    public static int NormalizeFontScalePercent(int value) => Math.Clamp(value, MinFontScalePercent, MaxFontScalePercent);

    public static int NextFontScalePercent(int value) =>
        Math.Min(MaxFontScalePercent, NormalizeFontScalePercent(value) + FontScaleStepPercent);

    public static int PreviousFontScalePercent(int value) =>
        Math.Max(MinFontScalePercent, NormalizeFontScalePercent(value) - FontScaleStepPercent);

    public static double FontScaleFactor(int percent) => NormalizeFontScalePercent(percent) / 100.0;

    /// <summary>把基线字号按百分比缩放，保留两位小数；非法基线原样返回（不让 0/NaN 破坏布局）。</summary>
    public static double ScaleFontSize(double baseSize, int percent)
    {
        if (double.IsNaN(baseSize) || double.IsInfinity(baseSize) || baseSize <= 0) return baseSize;
        return Math.Round(baseSize * FontScaleFactor(percent), 2);
    }

    /// <summary>设计规则（VISUAL_SYSTEM_V2 §6）：字体缩放达到 130% 时密度回到舒适，避免大字继续压缩。</summary>
    public static string EffectiveDensityForFontScale(string? density, int fontScalePercent) =>
        NormalizeFontScalePercent(fontScalePercent) >= DenseFontScaleCutoffPercent
            ? DensityComfortable
            : NormalizeDensity(density);

    /// <summary>跟随 Windows「显示动画」；Reduce 始终减少，Allow 始终允许。</summary>
    public static bool EffectiveReducedMotion(string? motion, bool systemAnimationsEnabled) => NormalizeMotion(motion) switch
    {
        MotionReduce => true,
        MotionAllow => false,
        _ => !systemAnimationsEnabled,
    };

    public static double MotionDurationMs(double baseMilliseconds, bool reducedMotion) =>
        reducedMotion || double.IsNaN(baseMilliseconds) || baseMilliseconds <= 0 ? 0 : baseMilliseconds;

    public static bool ShouldAnimate(double baseMilliseconds, bool reducedMotion) =>
        MotionDurationMs(baseMilliseconds, reducedMotion) > 0;
}
