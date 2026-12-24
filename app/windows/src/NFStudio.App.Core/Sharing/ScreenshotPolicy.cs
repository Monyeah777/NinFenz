namespace NFStudio.App.Core.Sharing;

/// <summary>
/// UX P2-4 截图模式的白名单：只有这里列出的「日常编辑/阅读」页在截图模式下照常显示。
/// 其余页面（V6 证据工具页、装配视图、详情/台账等）默认 fail-closed：内容帧折叠、显示遮罩，退出模式即恢复。
/// 新增页面默认被遮罩，除非显式加入白名单并通过静态门检查（XAML/代码无内部术语）。
/// </summary>
public static class ScreenshotPolicy
{
    /// <summary>已核对无静态内部术语、可安全截图的页面 key（保持普通编辑/阅读模式）。</summary>
    public static readonly IReadOnlyList<string> ShareSafePageKeys = new[]
    {
        "ImportPage", "OrdersPage", "EditorPage", "ReaderPage", "OutlinePage",
        "BlocksPage",
    };

    /// <summary>未知/空 pageKey 一律 false（遮罩），避免新页面绕过。</summary>
    public static bool IsShareSafe(string? pageKey)
        => !string.IsNullOrWhiteSpace(pageKey)
           && ShareSafePageKeys.Contains(pageKey, StringComparer.Ordinal);
}

