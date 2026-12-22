using System.Text.Json;

namespace NFStudio.App.Core;

public sealed record ExportRecord(string OutDir, string Format, string Status, string Message, string At);

public sealed class ExportHistory
{
    private readonly string _path;
    public ExportHistory(string root)
    {
        Directory.CreateDirectory(root);
        _path = Path.Combine(root, "export-history.json");
    }

    public IReadOnlyList<ExportRecord> List()
    {
        if (!File.Exists(_path)) return Array.Empty<ExportRecord>();
        try { return JsonSerializer.Deserialize<List<ExportRecord>>(File.ReadAllText(_path)) ?? new(); }
        catch { return Array.Empty<ExportRecord>(); }
    }

    public void Record(ExportRecord record)
    {
        var list = List().ToList();
        list.Insert(0, record);
        if (list.Count > 50) list.RemoveRange(50, list.Count - 50);
        AtomicFile.WriteAllText(_path, JsonSerializer.Serialize(list, new JsonSerializerOptions { WriteIndented = true }));
    }

    public ExportRecord? Latest => List().FirstOrDefault();
}

public sealed record ExportVerify(string Format, string Path, bool Exists, string Sha256);

public sealed class ExportVerifier
{
    public IReadOnlyList<ExportVerify> Verify(string outDir, IEnumerable<string> formats)
    {
        var result = new List<ExportVerify>();
        foreach (var format in formats)
        {
            // 核心 export 写的是 result.<format>（app/core/src/ops/export.rs），不是 export-<fmt>.<fmt>。
            var file = Path.Combine(outDir, "result." + format);
            result.Add(new ExportVerify(format, file, File.Exists(file), File.Exists(file) ? Sha(file) : ""));
        }
        return result;
    }

    private static string Sha(string path)
    {
        using var sha = System.Security.Cryptography.SHA256.Create();
        using var stream = File.OpenRead(path);
        return Convert.ToHexString(sha.ComputeHash(stream)).ToLowerInvariant();
    }
}
