using NFStudio.App.Core;

namespace NFStudio.App.Core.Tests;

/// <summary>UX P2-1：外观偏好归一化 / AppSettings 持久化 / reduced-motion 与字体缩放纯逻辑。</summary>
internal static class AppearanceSettingsTests
{
    public static void Run(Action<bool, string> check)
    {
        var dir = Path.Combine(AppContext.BaseDirectory, "appearance-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(dir);
        try
        {
            Options(check);
            Defaults(check, dir);
            Persistence(check, dir);
            LegacyAndInvalid(check, dir);
        }
        catch (Exception ex)
        {
            check(false, "AppearanceSettingsTests crashed: " + ex.Message);
        }
        finally
        {
            AppSettings.ResetForTests(Path.Combine(dir, "after.json"));
            try { Directory.Delete(dir, true); } catch { }
        }
    }

    private static void Options(Action<bool, string> check)
    {
        check(AppearanceOptions.NormalizeTheme(null) == AppearanceOptions.ThemeSystem, "appearance: null theme falls back to system");
        check(AppearanceOptions.NormalizeTheme("dark") == AppearanceOptions.ThemeDark, "appearance: theme is case-insensitive");
        check(AppearanceOptions.NormalizeTheme("neon") == AppearanceOptions.ThemeSystem, "appearance: unknown theme falls back to system");
        check(AppearanceOptions.NormalizeDensity("compact") == AppearanceOptions.DensityCompact, "appearance: density compact");
        check(AppearanceOptions.NormalizeDensity("huge") == AppearanceOptions.DensityComfortable, "appearance: unknown density falls back to comfortable");
        check(AppearanceOptions.NormalizeMotion("reduce") == AppearanceOptions.MotionReduce, "appearance: motion reduce");
        check(AppearanceOptions.NormalizeMotion("allow") == AppearanceOptions.MotionAllow, "appearance: motion allow");
        check(AppearanceOptions.NormalizeMotion("warp") == AppearanceOptions.MotionSystem, "appearance: unknown motion follows system");
        check(AppearanceOptions.NormalizeFontScalePercent(10) == AppearanceOptions.MinFontScalePercent, "appearance: font scale clamps low at 90");
        check(AppearanceOptions.NormalizeFontScalePercent(999) == AppearanceOptions.MaxFontScalePercent, "appearance: font scale clamps high at MaxFontScalePercent");
        check(AppearanceOptions.NormalizeFontScalePercent(125) == 125, "appearance: in-range font scale is kept");
        check(AppearanceOptions.PreviousFontScalePercent(100) == 90, "appearance: font scale step down");
        check(AppearanceOptions.PreviousFontScalePercent(90) == 90, "appearance: font scale floor");
        check(AppearanceOptions.NextFontScalePercent(100) == 110, "appearance: font scale step up");
        check(AppearanceOptions.NextFontScalePercent(150) == 160, "appearance: 150 percent can still grow toward 200");
        check(AppearanceOptions.NextFontScalePercent(200) == 200, "appearance: font scale ceiling is 200 percent");
        check(Math.Abs(AppearanceOptions.FontScaleFactor(120) - 1.2) < 0.0001, "appearance: font scale factor 120 percent");
        check(Math.Abs(AppearanceOptions.ScaleFontSize(14, 120) - 16.8) < 0.0001, "appearance: 14 at 120 percent is 16.8");
        check(Math.Abs(AppearanceOptions.ScaleFontSize(14, 100) - 14) < 0.0001, "appearance: 100 percent is identity");
        check(AppearanceOptions.ScaleFontSize(0, 120) == 0, "appearance: zero baseline is not scaled");
        check(double.IsNaN(AppearanceOptions.ScaleFontSize(double.NaN, 120)), "appearance: NaN baseline is kept");
        check(AppearanceOptions.EffectiveDensityForFontScale("Compact", 120) == AppearanceOptions.DensityCompact, "appearance: compact stays at 120 percent");
        check(AppearanceOptions.EffectiveDensityForFontScale("Compact", 130) == AppearanceOptions.DensityComfortable, "appearance: 130 percent resets density to comfortable");
        check(AppearanceOptions.EffectiveReducedMotion("System", false), "appearance: system animations off reduces motion");
        check(!AppearanceOptions.EffectiveReducedMotion("System", true), "appearance: system animations on allows motion");
        check(AppearanceOptions.EffectiveReducedMotion("Reduce", true), "appearance: explicit reduce wins over system on");
        check(!AppearanceOptions.EffectiveReducedMotion("Allow", false), "appearance: explicit allow wins over system off");
        check(AppearanceOptions.MotionDurationMs(150, true) == 0, "appearance: reduced motion zeroes the duration");
        check(AppearanceOptions.MotionDurationMs(150, false) == 150, "appearance: motion duration kept when allowed");
        check(!AppearanceOptions.ShouldAnimate(150, true) && AppearanceOptions.ShouldAnimate(150, false), "appearance: should animate follows reduced motion");
    }

    private static void Defaults(Action<bool, string> check, string dir)
    {
        AppSettings.ResetForTests(Path.Combine(dir, "fresh.json"));
        check(AppSettings.Theme == AppearanceOptions.ThemeSystem, "appearance: fresh theme is system");
        check(AppSettings.InterfaceDensity == AppearanceOptions.DensityComfortable, "appearance: fresh density is comfortable");
        check(AppSettings.FontScalePercent == AppearanceOptions.DefaultFontScalePercent, "appearance: fresh font scale is 100");
        check(AppSettings.Motion == AppearanceOptions.MotionSystem, "appearance: fresh motion follows system");
        check(!AppSettings.ScreenshotMode && !AppSettings.ShowAuditSurface, "appearance: other boolean defaults unchanged");
    }

    private static void Persistence(Action<bool, string> check, string dir)
    {
        var path = Path.Combine(dir, "prefs.json");
        AppSettings.ResetForTests(path);
        var changes = 0;
        Action onChange = () => changes++;
        AppSettings.Changed += onChange;
        try
        {
            AppSettings.SetTheme("dark");
            check(AppSettings.Theme == AppearanceOptions.ThemeDark && changes == 1, "appearance: set theme persists and notifies once");
            AppSettings.SetTheme("Dark");
            check(changes == 1, "appearance: same theme is a no-op");
            AppSettings.SetInterfaceDensity("compact");
            AppSettings.SetFontScalePercent(120);
            AppSettings.SetMotion("reduce");
            AppSettings.SetShowAuditSurface(true);
            check(changes == 5, "appearance: each real change notifies once");
            var json = File.ReadAllText(path);
            check(json.Contains("\"Theme\": \"Dark\"", StringComparison.Ordinal), "appearance: theme written to settings.json");
            check(json.Contains("\"Density\": \"Compact\"", StringComparison.Ordinal), "appearance: density written to settings.json");
            check(json.Contains("\"FontScalePercent\": 120", StringComparison.Ordinal), "appearance: font scale written to settings.json");
            check(json.Contains("\"Motion\": \"Reduce\"", StringComparison.Ordinal), "appearance: motion written to settings.json");
            check(json.Contains("\"ScreenshotMode\": false", StringComparison.Ordinal), "appearance: save keeps screenshot mode field");
            AppSettings.ResetForTests(path);
            check(AppSettings.Theme == AppearanceOptions.ThemeDark, "appearance: theme survives reload");
            check(AppSettings.InterfaceDensity == AppearanceOptions.DensityCompact, "appearance: density survives reload");
            check(AppSettings.FontScalePercent == 120, "appearance: font scale survives reload");
            check(AppSettings.Motion == AppearanceOptions.MotionReduce, "appearance: motion survives reload");
            check(AppSettings.ShowAuditSurface, "appearance: unrelated audit setting survives reload");
        }
        finally
        {
            AppSettings.Changed -= onChange;
        }
    }

    private static void LegacyAndInvalid(Action<bool, string> check, string dir)
    {
        var legacy = Path.Combine(dir, "legacy.json");
        File.WriteAllText(legacy, "{\"ShowAuditSurface\":true,\"RecentPages\":[\"OrdersPage\"],\"HomeOnboardingDone\":true}");
        AppSettings.ResetForTests(legacy);
        check(AppSettings.Theme == AppearanceOptions.ThemeSystem && AppSettings.FontScalePercent == 100, "appearance: legacy settings get appearance defaults");
        check(AppSettings.ShowAuditSurface && AppSettings.HomeOnboardingDone && AppSettings.RecentPages.Contains("OrdersPage"), "appearance: legacy fields still load");
        var invalid = Path.Combine(dir, "invalid.json");
        File.WriteAllText(invalid, "{\"Theme\":\"Neon\",\"Density\":\"Ultra\",\"FontScalePercent\":999,\"Motion\":\"Warp\",\"ScreenshotMode\":true}");
        AppSettings.ResetForTests(invalid);
        check(AppSettings.Theme == AppearanceOptions.ThemeSystem, "appearance: invalid theme normalizes to system");
        check(AppSettings.InterfaceDensity == AppearanceOptions.DensityComfortable, "appearance: invalid density normalizes to comfortable");
        check(AppSettings.FontScalePercent == AppearanceOptions.MaxFontScalePercent, "appearance: oversized font scale clamps to MaxFontScalePercent");
        check(AppSettings.Motion == AppearanceOptions.MotionSystem, "appearance: invalid motion normalizes to system");
        check(AppSettings.ScreenshotMode, "appearance: screenshot mode still loads when appearance is invalid");
        var corrupt = Path.Combine(dir, "corrupt.json");
        File.WriteAllText(corrupt, "{bad");
        AppSettings.ResetForTests(corrupt);
        check(AppSettings.Theme == AppearanceOptions.ThemeSystem && AppSettings.FontScalePercent == 100 && AppSettings.Motion == AppearanceOptions.MotionSystem, "appearance: corrupt file falls back to defaults");
    }
}
