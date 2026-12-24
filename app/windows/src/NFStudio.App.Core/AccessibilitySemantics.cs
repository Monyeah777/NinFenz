namespace NFStudio.App.Core;

/// <summary>
/// P1-3 无障碍纯逻辑（无 WinUI 依赖，可单测）：焦点环策略、标题层级校验、WCAG 对比度。
/// 界面接线在 MainWindow.Navigation.cs，静态门在 app/tests/test_windows_ux_a11y.py。
/// </summary>
public static class FocusTrapPolicy
{
    /// <summary>Tab 是否应被截获并回卷到对侧边界：当前焦点在 scope 内，而默认下一个焦点不在 scope 内。</summary>
    public static bool ShouldWrap(bool currentInsideScope, bool nextInsideScope)
        => currentInsideScope && !nextInsideScope;

    /// <summary>当前焦点不在 scope 内时，Tab 应先进入 scope 的边界（首次进入或焦点丢失的兜底）。</summary>
    public static bool ShouldEnterScope(bool currentInsideScope) => !currentInsideScope;

    /// <summary>有序焦点环的下一个下标：count=0 返回 -1；越界当前值回到首/尾；两端回卷。</summary>
    public static int NextIndex(int count, int current, bool reverse)
    {
        if (count <= 0) return -1;
        if (current < 0 || current >= count) return reverse ? count - 1 : 0;
        if (reverse) return current == 0 ? count - 1 : current - 1;
        return current == count - 1 ? 0 : current + 1;
    }
}

/// <summary>读屏标题大纲：文档序的级别序列必须从 H1 开始、不跳级、只有一个 H1。</summary>
public static class HeadingOutline
{
    public const int MinLevel = 1;
    public const int MaxLevel = 9;

    public static IReadOnlyList<string> Validate(IReadOnlyList<int> levels)
    {
        var problems = new List<string>();
        if (levels.Count == 0) return problems;
        if (levels[0] != MinLevel) problems.Add("first heading is not H1");
        var h1 = 0;
        for (var i = 0; i < levels.Count; i++)
        {
            var level = levels[i];
            if (level < MinLevel || level > MaxLevel)
            {
                problems.Add("heading level out of range at " + i + ": " + level);
                continue;
            }
            if (level == MinLevel) h1++;
            if (i > 0 && level > levels[i - 1] + 1) problems.Add("heading level skipped at " + i + ": " + levels[i - 1] + "→" + level);
        }
        if (h1 != 1) problems.Add("expected exactly one H1, got " + h1);
        return problems;
    }
}

/// <summary>WCAG 2.x 对比度计算（sRGB 相对亮度 + 对比度比值；口径与既有 Python 对比度门一致）。</summary>
public static class WcagContrast
{
    public const double AaText = 4.5;
    public const double AaLargeText = 3.0;
    public const double AaNonText = 3.0;

    /// <summary>解析 6 位十六进制颜色（可带 #，RRGGBB）。</summary>
    public static bool TryParseHex(string? text, out int rgb)
    {
        rgb = 0;
        if (string.IsNullOrWhiteSpace(text)) return false;
        var s = text.Trim().TrimStart('#');
        if (s.Length != 6) return false;
        return int.TryParse(s, System.Globalization.NumberStyles.HexNumber, System.Globalization.CultureInfo.InvariantCulture, out rgb);
    }

    /// <summary>WCAG 2.x 相对亮度（0..1）。</summary>
    public static double Luminance(string hex)
    {
        if (!TryParseHex(hex, out var rgb)) throw new ArgumentException("hex color must be RRGGBB", nameof(hex));
        return 0.2126 * Channel((rgb >> 16) & 0xFF) + 0.7152 * Channel((rgb >> 8) & 0xFF) + 0.0722 * Channel(rgb & 0xFF);
    }

    /// <summary>两色对比度（1..21）。</summary>
    public static double Ratio(string foregroundHex, string backgroundHex)
    {
        var a = Luminance(foregroundHex);
        var b = Luminance(backgroundHex);
        return (Math.Max(a, b) + 0.05) / (Math.Min(a, b) + 0.05);
    }

    /// <summary>普通正文 AA 文本对比度（4.5:1）。</summary>
    public static bool MeetsAa(string foregroundHex, string backgroundHex)
        => Ratio(foregroundHex, backgroundHex) >= AaText;

    private static double Channel(int value)
    {
        var c = Math.Clamp(value, 0, 255) / 255.0;
        return c <= 0.03928 ? c / 12.92 : Math.Pow((c + 0.055) / 1.055, 2.4);
    }
}
