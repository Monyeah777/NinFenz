namespace NFStudio.App.Core;

/// <summary>本机阅读样式；不持久化，不联网。</summary>
public static class StyleSettings
{
    public static double ReaderFontSize { get; set; } = 16;
    public static string Theme { get; set; } = "System";
}
