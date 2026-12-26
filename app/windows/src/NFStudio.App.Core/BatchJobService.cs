using System.Security.Cryptography;
using System.Text.Json;

namespace NFStudio.App.Core;

public sealed class BatchController
{
    private readonly ManualResetEventSlim _gate = new(true);
    private volatile bool _cancelled;
    public bool IsPaused => !_gate.IsSet;
    public bool IsCancelled => _cancelled;

    public void Pause() => _gate.Reset();
    public void Resume() => _gate.Set();
    public void Cancel() { _cancelled = true; _gate.Set(); }

    public bool Wait()
    {
        _gate.Wait();
        return !_cancelled;
    }
}

public sealed record BatchEvent(string At, string File, string Status, string Message);

public sealed record BatchJobResult(IReadOnlyList<BatchItemResult> Results, IReadOnlyList<BatchEvent> Events, string ManifestPath, bool Cancelled = false);

/// <summary>可暂停/恢复/取消的批处理；失败隔离；写 manifest/事件。</summary>
public sealed class BatchJobService
{
    private readonly ProductionService _service;

    public BatchJobService(ProductionService service) => _service = service;

    public BatchJobResult Run(IEnumerable<string> files, string outDir, BatchController? controller = null, int maxItems = 500)
    {
        Directory.CreateDirectory(outDir);
        controller ??= new BatchController();
        var results = new List<BatchItemResult>();
        var events = new List<BatchEvent>();
        var queue = files.Take(maxItems).ToList();
        var cancelled = false;
        foreach (var file in queue)
        {
            if (!controller.Wait()) { cancelled = true; break; }
            var at = DateTime.UtcNow.ToString("O");
            try
            {
                var imported = _service.ImportFile(file);
                if (!imported.Ok)
                {
                    results.Add(new BatchItemResult(file, false, imported.Error?.Message ?? "import failed"));
                    events.Add(new BatchEvent(at, file, "failed", "import failed"));
                    continue;
                }
                var text = imported.Result?["text"]?.GetValue<string>() ?? "";
                var built = _service.Build(Path.GetFileNameWithoutExtension(file), text);
                if (!built.Ok)
                {
                    results.Add(new BatchItemResult(file, false, built.Error?.Message ?? "assemble failed"));
                    events.Add(new BatchEvent(at, file, "failed", "assemble failed"));
                    continue;
                }
                var exported = _service.Export(Path.GetFileNameWithoutExtension(file), ProductionService.MarkdownOf(built), outDir, "md");
                results.Add(new BatchItemResult(file, exported.Ok, exported.Ok ? "ok" : exported.Error?.Message ?? "export failed"));
                events.Add(new BatchEvent(at, file, exported.Ok ? "ok" : "failed", exported.Ok ? "ok" : "export failed"));
            }
            catch (Exception ex)
            {
                results.Add(new BatchItemResult(file, false, ex.Message));
                events.Add(new BatchEvent(at, file, "failed", ex.Message));
            }
        }
        // SR-21：取消不是 done——为未处理项补显式 cancelled 结果/事件，台账据此标 cancelled。
        if (cancelled) MarkCancelled(results, events, queue);
        var manifestPath = Path.Combine(outDir, ".nf-batch-manifest.json");
        var manifest = new
        {
            schema = "nf-batch-manifest/1",
            created_at = DateTime.UtcNow.ToString("O"),
            budget = new { max_items = maxItems },
            cancelled,
            // SR-21：单个源文件不可读不丢整批结果——sha256 留空并保留结果/事件。
            items = results.Select(r => new { path = r.Path, ok = r.Ok, message = r.Message, sha256 = TrySha(r.Path) }),
            events
        };
        AtomicFile.WriteAllText(manifestPath, JsonSerializer.Serialize(manifest, new JsonSerializerOptions { WriteIndented = true }));
        return new BatchJobResult(results, events, manifestPath, cancelled);
    }

    public BatchJobResult Replay(string manifestPath, string outDir, BatchController? controller = null)
    {
        using var doc = JsonDocument.Parse(File.ReadAllText(manifestPath));
        var paths = doc.RootElement.GetProperty("items").EnumerateArray()
            .Select(i => i.GetProperty("path").GetString() ?? "").Where(File.Exists);
        return Run(paths, outDir, controller);
    }

    private static string Sha(string path)
    {
        using var sha = SHA256.Create();
        using var stream = File.OpenRead(path);
        return Convert.ToHexString(sha.ComputeHash(stream)).ToLowerInvariant();
    }

    private static string TrySha(string path)
    {
        try { return File.Exists(path) ? Sha(path) : ""; }
        catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "batch_manifest_sha_failed"); return ""; }
    }

    private static void MarkCancelled(List<BatchItemResult> results, List<BatchEvent> events, List<string> queue)
    {
        var at = DateTime.UtcNow.ToString("O");
        var handled = new HashSet<string>(results.Select(r => r.Path), StringComparer.OrdinalIgnoreCase);
        foreach (var file in queue.Where(f => !handled.Contains(f)))
        {
            results.Add(new BatchItemResult(file, false, "cancelled"));
            events.Add(new BatchEvent(at, file, "cancelled", CoreUxText.Get("UxCode_Batch_CancelledUnprocessed")));
        }
    }
}
