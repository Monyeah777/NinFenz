using System.Xml.Linq;
using NFStudio.App.Core;

namespace NFStudio.App.Core.Tests;

/// <summary>
/// Core unit tests read the same zh-CN Resources.resw as the WinUI app, so domain
/// copy assertions validate the real resource value instead of a second hardcoded copy.
/// </summary>
internal static class CoreUxTextTestCatalog
{
    public static void InstallZh()
    {
        if (CoreUxText.Lookup is not null) return;
        var path = FindZhResw() ?? throw new FileNotFoundException("zh-CN Resources.resw not found for Core tests");
        var map = XDocument.Load(path).Root?.Elements("data")
            .ToDictionary(d => d.Attribute("name")?.Value ?? "", d => d.Element("value")?.Value ?? "")
            ?? new Dictionary<string, string>();
        CoreUxText.Lookup = key => map.TryGetValue(key, out var value) ? value : key;
    }

    private static string? FindZhResw()
    {
        foreach (var start in new[] { AppContext.BaseDirectory, Directory.GetCurrentDirectory() })
        {
            var dir = new DirectoryInfo(start);
            while (dir is not null)
            {
                var candidate = Path.Combine(dir.FullName, "app", "windows", "src", "NFStudio.App", "Strings", "zh-CN", "Resources.resw");
                if (File.Exists(candidate)) return candidate;
                dir = dir.Parent;
            }
        }
        return null;
    }
}
