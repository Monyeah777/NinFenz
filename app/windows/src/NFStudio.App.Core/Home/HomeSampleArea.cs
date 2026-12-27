namespace NFStudio.App.Core;

/// <summary>
/// UX P1-1 试用样例区：默认位于 %TEMP%\NFStudio\home-sample，绝不在数据根（真实生产单根）之内。
/// 有标记文件、只含两个自有文件；清除时只删这两个文件（不递归删任意目录）。
/// </summary>
public sealed class HomeSampleArea
{
    public const string MarkerFileName = "NFSTUDIO-SAMPLE.txt";
    public const string SampleFileName = "sample.md";

    private readonly string _root;

    public HomeSampleArea(string? root = null, string? dataHome = null)
    {
        var home = Path.GetFullPath(dataHome ?? HomePaths.Resolve().Root);
        var candidate = Path.GetFullPath(root ?? DefaultRoot());
        if (Overlaps(candidate, home))
            throw new InvalidOperationException(CoreUxText.Get("UxCode_CoreB_HomeSampleArea_001") + candidate);
        _root = candidate;
    }

    public static string DefaultRoot() => Path.Combine(Path.GetTempPath(), "NFStudio", "home-sample");

    /// <summary>可写候选：临时区优先；受限环境（系统临时目录不可写）退到数据根旁的独立目录（仍不在数据根内）。</summary>
    public static IEnumerable<string> CandidateRoots(string? dataHome = null)
    {
        yield return DefaultRoot();
        var home = Path.GetFullPath(dataHome ?? HomePaths.Resolve().Root);
        var parent = Path.GetDirectoryName(home);
        if (string.IsNullOrEmpty(parent)) yield break;
        yield return Path.Combine(parent, "NFStudio-home-sample");
        yield return Path.Combine(parent, "NFStudio-home-sample-" + Environment.ProcessId.ToString(System.Globalization.CultureInfo.InvariantCulture));
    }

    /// <summary>尝试候选根并生成样例；成功返回该实例，全部不可写返回 null（不抛给 UI）。</summary>
    public static HomeSampleArea? TryCreateWritable(string? dataHome = null)
    {
        foreach (var root in CandidateRoots(dataHome))
        {
            try
            {
                var area = new HomeSampleArea(root, dataHome);
                area.Ensure();
                return area;
            }
            catch (Exception ex)
            {
                System.Diagnostics.Debug.WriteLine("home sample root skipped: " + ex.Message);
            }
        }
        return null;
    }

    public string Root => _root;
    public string SamplePath => Path.Combine(_root, SampleFileName);
    public string MarkerPath => Path.Combine(_root, MarkerFileName);
    public bool Exists => File.Exists(SamplePath) && File.Exists(MarkerPath);

    /// <summary>幂等生成样例与标记（样例内容来自 HomeCopy，带「不是真实数据」标注）。</summary>
    public string Ensure()
    {
        Directory.CreateDirectory(_root);
        AtomicFile.WriteAllText(MarkerPath, HomeCopy.SampleMarker());
        AtomicFile.WriteAllText(SamplePath, HomeCopy.SampleMarkdown());
        return SamplePath;
    }

    /// <summary>只清除带本区标记的样例文件；返回是否确实清除了。数据根从未被触碰。</summary>
    public bool Clear()
    {
        if (!File.Exists(MarkerPath)) return false;
        if (File.Exists(SamplePath)) File.Delete(SamplePath);
        File.Delete(MarkerPath);
        if (Directory.Exists(_root) && !Directory.EnumerateFileSystemEntries(_root).Any())
            Directory.Delete(_root);
        return true;
    }

    public bool IsSamplePath(string? path)
    {
        if (string.IsNullOrWhiteSpace(path)) return false;
        try { return string.Equals(Path.GetFullPath(path), SamplePath, StringComparison.OrdinalIgnoreCase); }
        catch (Exception) { return false; }
    }

    private static bool Overlaps(string a, string b)
    {
        var left = Path.TrimEndingDirectorySeparator(a);
        var right = Path.TrimEndingDirectorySeparator(b);
        return string.Equals(left, right, StringComparison.OrdinalIgnoreCase)
            || DataRootPath.IsInside(left, right) || DataRootPath.IsInside(right, left);
    }
}
