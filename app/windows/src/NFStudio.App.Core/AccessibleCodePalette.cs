namespace NFStudio.App.Core;

/// <summary>代码编辑器/预览的语法颜色（一主题一套）。</summary>
public readonly record struct AccessibleCodeColors(string String, string Comment, string Number, string Keyword);

/// <summary>
/// Workbench 代码高亮与搜索命中高亮的可访问颜色（WCAG 1.4.3 AA）。
/// 旧实现把暗色 token（#CE9178/#6A9955/#B5CEA8/#569CD6）无条件用在浅色底上，
/// 以及用 #E8B339 做搜索命中高亮（白底仅约 1.9:1）；这里按 Light/Dark 分套。
/// 约束由 app/tests/test_windows_ux_a11y_global.py 对两套表面（WbSurfaceCard 与 RichEditBox 控件底色）逐一断言。
/// </summary>
public static class AccessibleCodePalette
{
    public static readonly AccessibleCodeColors Light = new("#A31515", "#006400", "#0B6E4F", "#005A9E");
    public static readonly AccessibleCodeColors Dark = new("#E0A57C", "#8FCB8F", "#B5CEA8", "#7CB7FF");
    public const string LightHighlight = "#7A4A00";
    public const string DarkHighlight = "#E8B339";
    public const string LightDefaultText = "#1A1A1A";
    public const string DarkDefaultText = "#D4D4D4";

    public static AccessibleCodeColors Syntax(bool dark) => dark ? Dark : Light;
    public static string Highlight(bool dark) => dark ? DarkHighlight : LightHighlight;
    public static string DefaultText(bool dark) => dark ? DarkDefaultText : LightDefaultText;
}
