using NFStudio.App.Core;

namespace NFStudio.App.Core.Tests;

/// <summary>P1-3 无障碍纯逻辑单测：焦点环、标题层级、WCAG 对比度。</summary>
internal static class AccessibilityTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            Focus(check);
            Headings(check);
            Contrast(check);
        }
        catch (Exception ex)
        {
            check(false, "AccessibilityTests crashed: " + ex.Message);
        }
    }

    private static void Focus(Action<bool, string> check)
    {
        check(FocusTrapPolicy.ShouldWrap(true, false), "a11y: tab at last focusable wraps inside scope");
        check(!FocusTrapPolicy.ShouldWrap(true, true), "a11y: tab inside scope is left to the platform");
        check(!FocusTrapPolicy.ShouldWrap(false, false), "a11y: wrap requires current focus inside scope");
        check(FocusTrapPolicy.ShouldEnterScope(false) && !FocusTrapPolicy.ShouldEnterScope(true), "a11y: focus outside enters scope");
        check(FocusTrapPolicy.NextIndex(0, 0, false) == -1, "a11y: empty focus ring");
        check(FocusTrapPolicy.NextIndex(3, 0, false) == 1 && FocusTrapPolicy.NextIndex(3, 2, false) == 0, "a11y: forward ring wraps");
        check(FocusTrapPolicy.NextIndex(3, 0, true) == 2 && FocusTrapPolicy.NextIndex(3, 1, true) == 0, "a11y: reverse ring wraps");
        check(FocusTrapPolicy.NextIndex(3, -1, true) == 2 && FocusTrapPolicy.NextIndex(3, 99, false) == 0, "a11y: out-of-range goes to edge");
    }

    private static void Headings(Action<bool, string> check)
    {
        check(HeadingOutline.Validate(Array.Empty<int>()).Count == 0, "a11y: empty outline accepted");
        check(HeadingOutline.Validate(new[] { 1 }).Count == 0, "a11y: lone H1 accepted");
        check(HeadingOutline.Validate(new[] { 1, 2, 2, 3, 2 }).Count == 0, "a11y: H1 then H2/H3 accepted");
        check(HeadingOutline.Validate(new[] { 2 }).Count > 0, "a11y: page must start with H1");
        check(HeadingOutline.Validate(new[] { 1, 3 }).Count > 0, "a11y: H1 to H3 skip rejected");
        check(HeadingOutline.Validate(new[] { 1, 2, 1 }).Count > 0, "a11y: second H1 rejected");
        check(HeadingOutline.Validate(new[] { 1, 0 }).Count > 0, "a11y: zero heading level rejected");
    }

    private static void Contrast(Action<bool, string> check)
    {
        check(Math.Abs(WcagContrast.Ratio("#000000", "#FFFFFF") - 21.0) < 0.01, "a11y: black on white is 21:1");
        check(Math.Abs(WcagContrast.Ratio("777777", "ffffff") - 4.478) < 0.01, "a11y: #777 on white is 4.478:1");
        check(WcagContrast.MeetsAa("#FFFFFF", "#111820"), "a11y: shell title white passes AA");
        check(WcagContrast.MeetsAa("#C9D3DD", "#111820"), "a11y: shell context text passes AA");
        check(!WcagContrast.MeetsAa("#777777", "#FFFFFF"), "a11y: #777 on white is below AA text");
        check(!WcagContrast.TryParseHex("#12345", out _), "a11y: short hex rejected");
    }
}
