using System.Text.Json;

namespace NFStudio.App.Core;

public sealed record AssetEntry(string Id, string Name, string ManifestPath, string ContentPath, string Digest);

/// <summary>资产库（iade/assets/&lt;id&gt;/manifest.json）：只读扫描与正文读取，用于「资产回库到装配链」。</summary>
public static class AssetLibrary
{
    public static IReadOnlyList<AssetEntry> List(string? home = null)
    {
        var root = Path.Combine(home ?? HomePaths.DataHome(), "iade", "assets");
        if (!Directory.Exists(root)) return Array.Empty<AssetEntry>();
        var result = new List<AssetEntry>();
        foreach (var dir in Directory.EnumerateDirectories(root).OrderBy(d => d, StringComparer.Ordinal))
        {
            var manifestPath = Path.Combine(dir, "manifest.json");
            if (!File.Exists(manifestPath)) continue;
            try
            {
                using var doc = JsonDocument.Parse(File.ReadAllText(manifestPath));
                var rootEl = doc.RootElement;
                if (rootEl.TryGetProperty("schema", out var schema) && schema.GetString() != "nf-iade-asset/1") continue;
                var id = rootEl.TryGetProperty("id", out var idEl) ? idEl.GetString() ?? "" : "";
                var name = rootEl.TryGetProperty("name", out var nameEl) ? nameEl.GetString() ?? "" : "";
                var digest = rootEl.TryGetProperty("digest", out var digestEl) ? digestEl.GetString() ?? "" : "";
                var contentPath = Path.Combine(dir, "content.md");
                if (id.Length == 0 || !File.Exists(contentPath)) continue;
                result.Add(new AssetEntry(id, name, manifestPath, contentPath, digest));
            }
            catch
            {
                // 坏 manifest 跳过；诊断留给 IADE 页的资产校验。
            }
        }
        return result;
    }

    public static string? ReadContent(AssetEntry entry)
    {
        try { return File.Exists(entry.ContentPath) ? File.ReadAllText(entry.ContentPath) : null; }
        catch { return null; }
    }
}
