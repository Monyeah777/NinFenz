namespace NFStudio.App.Core;

public sealed record SearchHit(string Kind, string Title, string Id, string Path);

/// <summary>本机项目/Pack 只读搜索；不联网。</summary>
public sealed class SearchService
{
    private readonly ProjectStore _projects;
    private readonly PackStore _packs;

    public SearchService(ProjectStore? projects = null, PackStore? packs = null)
    {
        _projects = projects ?? new ProjectStore();
        _packs = packs ?? new PackStore();
    }

    public IReadOnlyList<SearchHit> Search(string query)
    {
        var q = query.Trim();
        if (q.Length == 0) return Array.Empty<SearchHit>();
        var hits = new List<SearchHit>();
        foreach (var project in _projects.List())
        {
            if (project.Title.Contains(q, StringComparison.OrdinalIgnoreCase) ||
                project.Id.Contains(q, StringComparison.OrdinalIgnoreCase))
                hits.Add(new SearchHit("project", project.Title, project.Id, project.Path));
        }
        foreach (var pack in _packs.List())
        {
            if (pack.Title.Contains(q, StringComparison.OrdinalIgnoreCase) ||
                pack.Id.Contains(q, StringComparison.OrdinalIgnoreCase))
                hits.Add(new SearchHit("pack", pack.Title, pack.Id, pack.Path));
        }
        return hits;
    }
}
