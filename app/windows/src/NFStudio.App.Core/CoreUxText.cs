using System.Globalization;

namespace NFStudio.App.Core;

/// <summary>
/// App.Core domain text bridge to the WinUI resw catalog. The App host installs
/// UxText.Get into Lookup at startup; Core unit tests install a resw-backed lookup too.
/// A missing lookup or key returns the key itself (never a hidden Chinese literal).
/// </summary>
public static class CoreUxText
{
    public static Func<string, string>? Lookup { get; set; }

    public static string Get(string key)
    {
        var value = Lookup?.Invoke(key);
        return string.IsNullOrEmpty(value) ? key : value;
    }

    public static string Format(string key, params object?[] args) =>
        string.Format(CultureInfo.CurrentCulture, Get(key), args);
}
