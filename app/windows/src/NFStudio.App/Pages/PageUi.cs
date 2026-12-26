using NFStudio.App.Core;
using NFStudio.CoreClient;

namespace NFStudio.App.Pages;

/// <summary>页面共用的错误文本与返回助手——一个概念一个实现。
/// A-02 起旧 JSON 取值助手已无生产引用并退场（各页改走 Domain/* 的 typed 文本边界）；
/// 保留 Err/Back 共享实现，文件不删除。</summary>
internal static class PageUi
{
    public static string Err(CoreResponse r)
    {
        var path = r.Error?.Path;
        var code = r.Error?.Code ?? "NF-E";
        var message = r.Error?.Message ?? UxText.Get("UxCode_PageUi_CoreCallFailed");
        var fix = r.Error?.Fix ?? UxText.Get("UxCode_PageUi_CheckInput");
        return UxText.Format("UxCode_PageUi_ErrorFormat", code, message, fix) +
            (string.IsNullOrWhiteSpace(path) ? "" : " · path=" + path);
    }

    /// <summary>统一返回：各页 OnBack 之前逐字复制的同一 body。</summary>
    public static void Back(Microsoft.UI.Xaml.Controls.Frame? frame)
    {
        if (frame is not null && frame.CanGoBack) frame.GoBack();
    }
}
