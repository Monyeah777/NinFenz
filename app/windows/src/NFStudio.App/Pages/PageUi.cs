using NFStudio.App.Core;
using System.Text.Json.Nodes;
using NFStudio.CoreClient;

namespace NFStudio.App.Pages;

/// <summary>页面共用的 JSON 文本、错误文本与布尔判读助手——一个概念一个实现。</summary>
internal static class PageUi
{
    public static string S(JsonNode? node)
    {
        if (node is null) return "";
        try { return node.GetValue<string>() ?? ""; } catch { return node.ToJsonString(); }
    }

    public static string Err(CoreResponse r)
    {
        var path = r.Error?.Path;
        return "[" + (r.Error?.Code ?? "NF-E") + "] " + (r.Error?.Message ?? "核心调用失败") +
            " · 修复：" + (r.Error?.Fix ?? "检查输入") +
            (string.IsNullOrWhiteSpace(path) ? "" : " · path=" + path);
    }

    /// <summary>严格读 JSON 布尔；也兼容字符串 true/false（大小写不敏感）。</summary>
    public static bool Truth(JsonNode? node)
    {
        if (node is null) return false;
        if (node is JsonValue v)
        {
            try { if (v.TryGetValue<bool>(out var b)) return b; } catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
            try { if (v.TryGetValue<string>(out var s)) return string.Equals(s, "true", StringComparison.OrdinalIgnoreCase); } catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
        }
        return false;
    }

    /// <summary>统一返回：各页 OnBack 之前逐字复制的同一 body。</summary>
    public static void Back(Microsoft.UI.Xaml.Controls.Frame? frame)
    {
        if (frame is not null && frame.CanGoBack) frame.GoBack();
    }
}
