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

    private static string? Lookup(string key)
    {
        try
        {
            _loader ??= new ResourceLoader();
            return _loader.GetString(key);
        }
        catch (Exception)
        {
            return null;
        }
    }
}
