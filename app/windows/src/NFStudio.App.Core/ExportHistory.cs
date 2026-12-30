using System.Text.Json;

namespace NFStudio.App.Core;

public sealed record ExportRecord(string OutDir, string Format, string Status, string Message, string At);

public sealed class ExportHistory
{
    private static readonly JsonSerializerOptions Options = new() { WriteIndented = true };
    private readonly string _path;
    public ExportHistory(string root)
    {
        _path = Path.GetFullPath(Path.Combine(root, "export-history.json"));
    }

    public IReadOnlyList<ExportRecord> List()
    {
        try { return Read(); }
        catch (Exception ex) when (ex is JsonException or IOException or UnauthorizedAccessException)
        {
            StartupDiag.Mark("export_history_unavailable", new() { ["error"] = ex.GetType().Name });
            return Array.Empty<ExportRecord>();
        }
    }

    private List<ExportRecord> Read()
    {
        try
        {
            using var stream = new FileStream(_path, FileMode.Open, FileAccess.Read, FileShare.Read | FileShare.Delete);
            var rows = JsonSerializer.Deserialize<List<ExportRecord>>(stream);
            if (rows is null || rows.Any(r => r is null || string.IsNullOrWhiteSpace(r.OutDir) || string.IsNullOrWhiteSpace(r.Format)))
                throw new JsonException("Invalid export history.");
            return rows;
        }
        catch (FileNotFoundException) { return new(); }
        catch (DirectoryNotFoundException) { return new(); }
    }

    public void Record(ExportRecord record) => RecordRange(new[] { record });

    public void RecordRange(IReadOnlyList<ExportRecord> records)
    {
        if (records.Count == 0) return;
        AtomicFile.WithExclusiveAccess(_path, () =>
        {
            List<ExportRecord> history;
            try { history = Read(); }
            catch (JsonException)
            {
                var backup = Path.Combine(Path.GetDirectoryName(_path).Require(), $"export-history.corrupt-{Guid.NewGuid():N}.json");
                File.Move(_path, backup);
                history = new();
            }
            var recent = records.Reverse().Concat(history).Take(50);
            AtomicFile.WriteAllText(_path, JsonSerializer.Serialize(recent, Options));
            return true;
        });
    }

    public ExportRecord? Latest => List().FirstOrDefault();
}

public sealed record ExportVerify(string Format, string Path, bool Exists, string Sha256)
{
    public bool ReadFailed { get; init; }
}

public sealed class ExportVerifier
{
    public IReadOnlyList<ExportVerify> Verify(string outDir, IEnumerable<string> formats, CancellationToken cancellationToken = default)
    {
        var result = new List<ExportVerify>();
        foreach (var format in formats)
        {
            // 核心 export 写的是 result.<format>（app/core/src/ops/export.rs），不是 export-<fmt>.<fmt>。
            var file = Path.Combine(outDir, "result." + format);
            cancellationToken.ThrowIfCancellationRequested();
            try { result.Add(new ExportVerify(format, file, true, Sha(file, cancellationToken))); }
            catch (Exception ex) when (ex is FileNotFoundException or DirectoryNotFoundException)
            { result.Add(new ExportVerify(format, file, false, "")); }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
            { result.Add(new ExportVerify(format, file, true, "") { ReadFailed = true }); }
        }
        return result;
    }

    private static string Sha(string path, CancellationToken cancellationToken)
    {
        using var sha = System.Security.Cryptography.IncrementalHash.CreateHash(System.Security.Cryptography.HashAlgorithmName.SHA256);
        using var stream = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read, 4096, FileOptions.SequentialScan);
        var buffer = System.Buffers.ArrayPool<byte>.Shared.Rent(64 * 1024);
        try
        {
            int read;
            while ((read = stream.Read(buffer)) != 0)
            {
                cancellationToken.ThrowIfCancellationRequested();
                sha.AppendData(buffer, 0, read);
            }
            return Convert.ToHexString(sha.GetHashAndReset()).ToLowerInvariant();
        }
        finally { System.Buffers.ArrayPool<byte>.Shared.Return(buffer, clearArray: true); }
    }
}
