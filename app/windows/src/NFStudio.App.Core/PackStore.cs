using System.Text.Json;

namespace NFStudio.App.Core;

public sealed record PackSummary(string Id, string Version, string Title, string Path);

/// <summary>读取 ~/NFStudio/packs 的 nf-pack.json 摘要；只读，不安装。</summary>
public sealed class PackStore
{
    private readonly string _root;

    public PackStore(string? root = null)
    {
        _root = root ?? Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), "NFStudio", "packs");
    }

    public string Root => _root;

    public IReadOnlyList<PackSummary> List()
    {
        if (!Directory.Exists(_root)) return Array.Empty<PackSummary>();
        var result = new List<PackSummary>();
        foreach (var dir in Directory.EnumerateDirectories(_root).OrderBy(d => d))
        {
            var manifest = Path.Combine(dir, "nf-pack.json");
            if (!File.Exists(manifest)) continue;
            try
            {
                using var doc = JsonDocument.Parse(File.ReadAllText(manifest));
                var root = doc.RootElement;
                var id = root.TryGetProperty("id", out var i) ? i.GetString() ?? "" : "";
                var version = root.TryGetProperty("version", out var v) ? v.GetString() ?? "" : "";
                var title = root.TryGetProperty("title", out var t) ? t.GetString() ?? id : id;
                if (id.Length > 0) result.Add(new PackSummary(id, version, title, dir));
            }
            catch
            {
                // 单个坏 Pack 不阻塞列表。
            }
        }
        return result;
    }
}
