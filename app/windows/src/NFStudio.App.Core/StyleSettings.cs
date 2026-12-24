namespace NFStudio.App.Core;

/// <summary>本机阅读样式；不联网。主题委托给 AppSettings（UX P2-1 起持久化），阅读字号仍在内存。</summary>
public static class StyleSettings
{
    public static double ReaderFontSize { get; set; } = 16;

    /// <summary>兼容入口：读写同一份持久化主题（AppSettings.Theme），旧的 StyleSettings.Theme 调用方不需要改。</summary>
    public static string Theme
    {
        get => AppSettings.Theme;
        set => AppSettings.SetTheme(value);
    }
}
