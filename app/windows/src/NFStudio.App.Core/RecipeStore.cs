using System.Text.Json;

namespace NFStudio.App.Core;

public sealed record RecipeSummary(string Id, string Title, string Version);

/// <summary>读取 ~/NFStudio/recipes/*.json；只读，不执行配方。</summary>
public sealed class RecipeStore
{
    private readonly string _root;

    public RecipeStore(string? root = null)
    {
        _root = root ?? Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), "NFStudio", "recipes");
    }

    public string Root => _root;

    public IReadOnlyList<RecipeSummary> List()
    {
        if (!Directory.Exists(_root)) return Array.Empty<RecipeSummary>();
        var result = new List<RecipeSummary>();
        foreach (var file in Directory.EnumerateFiles(_root, "*.json", SearchOption.TopDirectoryOnly).OrderBy(f => f))
        {
            try
            {
                using var doc = JsonDocument.Parse(File.ReadAllText(file));
                var root = doc.RootElement;
                var id = root.TryGetProperty("id", out var i) ? i.GetString() ?? "" : "";
                var title = root.TryGetProperty("title", out var t) ? t.GetString() ?? id : id;
                var version = root.TryGetProperty("version", out var v) ? v.GetString() ?? "" : "";
                if (id.Length > 0) result.Add(new RecipeSummary(id, title, version));
            }
            catch
            {
                // 单个坏配方不阻塞列表。
            }
        }
        return result;
    }
}
