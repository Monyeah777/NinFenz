using System.Text.Json;

namespace NFStudio.App.Core;

public sealed record ProjectSummary(string Id, string Title, string Status, string Path);

/// <summary>读取桌面 ~/NFStudio/projects 的 nf-project/1 摘要；只读，不写回。</summary>
public sealed class ProjectStore
{
    private readonly string _root;

    public ProjectStore(string? root = null)
    {
        _root = root ?? Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), "NFStudio", "projects");
    }

    public string Root => _root;

    public ProjectSummary? Read(string path)
    {
        if (!File.Exists(path)) return null;
        try
        {
            using var doc = JsonDocument.Parse(File.ReadAllText(path));
            var root = doc.RootElement;
            var id = root.TryGetProperty("id", out var i) ? i.GetString() ?? "" : "";
            var title = root.TryGetProperty("title", out var t) ? t.GetString() ?? "" : "";
            var status = root.TryGetProperty("status", out var s) ? s.GetString() ?? "" : "";
            return id.Length == 0 ? null : new ProjectSummary(id, title, status, path);
        }
        catch
        {
            return null;
        }
    }

    public IReadOnlyList<ProjectSummary> List()
    {
        if (!Directory.Exists(_root)) return Array.Empty<ProjectSummary>();
        var result = new List<ProjectSummary>();
        foreach (var file in Directory.EnumerateFiles(_root, "*.nfproject.json", SearchOption.TopDirectoryOnly).OrderBy(f => f))
        {
            try
            {
                using var doc = JsonDocument.Parse(File.ReadAllText(file));
                var root = doc.RootElement;
                var id = root.TryGetProperty("id", out var i) ? i.GetString() ?? "" : "";
                var title = root.TryGetProperty("title", out var t) ? t.GetString() ?? "" : "";
                var status = root.TryGetProperty("status", out var s) ? s.GetString() ?? "" : "";
                if (id.Length > 0) result.Add(new ProjectSummary(id, title, status, file));
            }
            catch
            {
                // 单个坏项目不阻塞列表；诊断留给后续 Settings。
            }
        }
        return result;
    }
}
