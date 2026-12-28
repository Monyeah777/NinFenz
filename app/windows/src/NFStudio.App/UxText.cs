using System.Globalization;
using Microsoft.Windows.ApplicationModel.Resources;

namespace NFStudio.App;

/// <summary>
/// Code-behind user-visible text. Keys live in Strings/zh-CN/Resources.resw and
/// Strings/en-US/Resources.resw; the Windows App SDK ResourceLoader resolves them
/// with the same language context as x:Uid. A missing key returns the key itself
/// (never a hidden Chinese literal from code-behind), so gaps are visible.
/// </summary>
public static class UxText
{
    private static ResourceLoader? _loader;

    /// <summary>Look up a resw string by key.</summary>
    public static string Get(string key)
    {
        var value = Lookup(key);
        return string.IsNullOrEmpty(value) ? key : value;
    }

    /// <summary>Look up a resw format string and fill its numbered placeholders.</summary>
    public static string Format(string key, params object?[] args) =>
        string.Format(CultureInfo.CurrentCulture, Get(key), args);

    /// <summary>P11: page error statuses lead with the human reason and fix; the error code is a trailing aid.</summary>
    public static string ErrorStatus(string? code, string? message, string? fix = null)
    {
        var text = string.IsNullOrWhiteSpace(message) ? UxText.Get("UxCode_UiError_MissingMessage") : message.Trim();
        if (!string.IsNullOrWhiteSpace(fix)) text += " · " + fix.Trim();
        if (!string.IsNullOrWhiteSpace(code)) text += " · " + code.Trim();
        return text;
    }

    private static string? Lookup(string key)
    {
        try
        {
            _loader ??= new ResourceLoader();
            var direct = _loader.GetString(key);
            if (!string.IsNullOrEmpty(direct)) return direct;
        }
        catch (Exception)
        {
            // Windows App SDK ResourceLoader can reject dotted names as URI fragments.
        }
        if (!key.Contains('.')) return null;
        // Dotted code-domain keys (home.* / help.*) have flat UxAlias_ mirrors in resw;
        // x:Uid resolver uses the original dotted names and is not affected.
        var alias = "UxAlias_" + key.Replace('.', '_');
        try { return _loader?.GetString(alias); }
        catch (Exception) { return null; }
    }
}
