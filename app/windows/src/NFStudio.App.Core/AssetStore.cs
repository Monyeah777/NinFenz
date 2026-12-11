namespace NFStudio.App.Core;

public sealed record AssetSummary(string Name, long Bytes);

/// <summary>项目目录本机资产清单；只读，不解析内容。</summary>
public sealed class AssetStore
{
    public IReadOnlyList<AssetSummary> List(string projectPath)
    {
        var dir = Path.GetDirectoryName(Path.GetFullPath(projectPath));
        if (dir is null || !Directory.Exists(dir)) return Array.Empty<AssetSummary>();
        return Directory.EnumerateFiles(dir, "*", SearchOption.TopDirectoryOnly)
            .Where(f => !f.EndsWith(".nfproject.json", StringComparison.OrdinalIgnoreCase))
            .Select(f => new AssetSummary(Path.GetFileName(f), new FileInfo(f).Length))
            .OrderBy(a => a.Name)
            .ToList();
    }
}
