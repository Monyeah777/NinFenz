using NFStudio.App.Core;

namespace NFStudio.App.Core.Tests;

/// <summary>I-02：200% 文本/显示缩放的纯约束（可脱离 WinUI 验证）。</summary>
internal static class AccessibilityZoomLayoutTests
{
    public static void Run(Action<bool, string> check)
    {
        check(AppearanceOptions.MaxFontScalePercent == AccessibilityZoomLayout.RequiredTextScalePercent,
            "zoom: font scale ceiling reaches the WCAG 200 percent requirement");
        check(AppearanceOptions.NormalizeFontScalePercent(200) == 200, "zoom: 200 percent is accepted");
        check(AppearanceOptions.NextFontScalePercent(190) == 200, "zoom: stepping reaches 200 percent");
        check(AppearanceOptions.NextFontScalePercent(200) == 200, "zoom: 200 percent is the ceiling");
        check(AppearanceOptions.ScaleFontSize(14, 200) == 28, "zoom: 14px text doubles to 28px at 200 percent");

        check(AccessibilityZoomLayout.RequiredLineHeight(14, 200) == 40, "zoom: 14px at 200 percent needs 40 DIP line");
        check(!AccessibilityZoomLayout.FixedHeightFits(32, 14), "zoom: a 32px fixed bar cannot hold 200 percent 14px text");
        check(AccessibilityZoomLayout.FixedHeightFits(40, 14), "zoom: a 40px bar holds one 200 percent line");
        check(!AccessibilityZoomLayout.FixedHeightFits(36, 14), "zoom: a 36px fixed bar cannot hold 200 percent 14px text");
        check(AccessibilityZoomLayout.RequiredLineHeight(double.NaN, 200) == 0, "zoom: NaN font size is safe");

        var vp = AccessibilityZoomLayout.EffectiveViewport(1366, 768, 200);
        check(vp.Width == 683 && vp.Height == 384, "zoom: 1366x768 at 200 percent is a 683x384 DIP viewport");
        check(AccessibilityZoomLayout.ModeAtZoom(1366, 200) == ShellNavMode.Drawer, "zoom: 1366 wide at 200 percent uses the drawer");
        check(AccessibilityZoomLayout.ModeAtZoom(1920, 200) == ShellNavMode.Drawer, "zoom: 1920 wide at 200 percent still uses the drawer");
        check(AccessibilityZoomLayout.ModeAtZoom(2560, 200) == ShellNavMode.Docked, "zoom: 2560 wide at 200 percent can dock");
        check(AccessibilityZoomLayout.DockedMinWindowWidthAtZoom(200) == 2200, "zoom: 200 percent needs 2200 DIP to dock");
        check(!AccessibilityZoomLayout.IsUsableAtZoom(1366, 768, 200), "zoom: 1366x768 at 200 percent falls below the 880x600 floor -> scrolling path required");
        check(AccessibilityZoomLayout.IsUsableAtZoom(2560, 1440, 200), "zoom: 2560x1440 at 200 percent meets the content floor");
        check(AccessibilityZoomLayout.ModeAtZoom(1366, 100) == ShellNavMode.Docked, "zoom: 100 percent keeps the 1366 docked baseline");
        check(AccessibilityZoomLayout.ModeAtZoom(1000, 0) == ShellNavMode.Drawer, "zoom: invalid zoom falls back to 100 percent semantics");
    }
}