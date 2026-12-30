using System.Text.Json;

namespace NFStudio.App.Core;

public sealed class BatchController
{
    private readonly object _gate = new();
    private bool _paused;
    private bool _cancelled;
    public bool IsPaused { get { lock (_gate) return _paused; } }
    public bool IsCancelled { get { lock (_gate) return _cancelled; } }

    public void Pause() { lock (_gate) { if (!_cancelled) _paused = true; } }
    public void Resume() { lock (_gate) { _paused = false; Monitor.PulseAll(_gate); } }
    public void Cancel() { lock (_gate) { _cancelled = true; _paused = false; Monitor.PulseAll(_gate); } }

    public bool Wait()
    {
        lock (_gate)
        {
            while (_paused && !_cancelled) Monitor.Wait(_gate);
            return !_cancelled;
        }
    }
}

public sealed record BatchEvent(string At, string File, string Status, string Message);

public sealed record BatchJobResult(IReadOnlyList<BatchItemResult> Results, IReadOnlyList<BatchEvent> Events, string ManifestPath, bool Cancelled = false);

/// <summary>可暂停/恢复/取消的批处理；失败隔离；写 manifest/事件。</summary>
public sealed class BatchJobService
{
    public const int MaximumItems = 10_000;
    private readonly ProductionService _service;
    private sealed record Input(string Path, string? ExpectedSha = null);

    public BatchJobService(ProductionService service) => _service = service;

    public BatchJobResult Run(IEnumerable<string> files, string outDir, BatchController? controller = null, int maxItems = 500)
    {
        ArgumentNullException.ThrowIfNull(files);
        return RunInputs(files.Select(file => new Input(Path.GetFullPath(file))), outDir, controller, maxItems);
    }

    internal BatchJobResult Retry(IReadOnlyList<BatchItemResult> failed, string outDir, BatchController? controller)
        => RunInputs(failed.Select(item => new Input(item.Path, item.ExpectedSha256)), outDir, controller, Math.Max(100, failed.Count));

    private BatchJobResult RunInputs(IEnumerable<Input> inputs, string outDir, BatchController? controller, int maxItems)
    {
        if (maxItems is < 1 or > MaximumItems) throw new ArgumentOutOfRangeException(nameof(maxItems));
        var queue = inputs.Take(maxItems + 1).ToList();
        if (queue.Count > maxItems)
            throw new ArgumentException(CoreUxText.Format("UxCode_Batch_InputLimit", maxItems), nameof(inputs));
        if (queue.Count == 0) throw new ArgumentException(CoreUxText.Get("UxCode_Board_NoInputFiles"), nameof(inputs));
        var runDir = Path.Combine(Path.GetFullPath(outDir), "batch-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(runDir);
        controller ??= new BatchController();
        var results = new List<BatchItemResult>();
        var events = new List<BatchEvent>();
        var cancelled = false;
        for (var index = 0; index < queue.Count; index++)
        {
            // Once cancelled, every remaining occurrence gets its own result, including duplicate paths.
            if (!cancelled) cancelled = !controller.Wait();
            var input = queue[index];
            var result = cancelled
                ? new BatchItemResult(input.Path, false, "cancelled") { Status = "cancelled" }
                : RunItem(input, Path.Combine(runDir, (index + 1).ToString("D5")), controller);
            if (input.ExpectedSha is not null) result = result with { ExpectedSha256 = input.ExpectedSha };
            cancelled |= result.Status == "cancelled";
            results.Add(result);
            events.Add(new BatchEvent(DateTime.UtcNow.ToString("O"), result.Path, result.Status,
                result.Status == "cancelled" ? CoreUxText.Get("UxCode_Batch_CancelledUnprocessed") : result.Message));
        }
        var manifestPath = WriteManifest(runDir, maxItems, cancelled, results, events);
        return new BatchJobResult(results, events, manifestPath, cancelled);
    }

    private BatchItemResult RunItem(Input input, string itemDir, BatchController controller)
    {
        var sourceSha = "";
        try
        {
            if (input.ExpectedSha is not null && string.IsNullOrWhiteSpace(input.ExpectedSha))
                return new BatchItemResult(input.Path, false, CoreUxText.Get("UxCode_Batch_SourceUnverified"));
            var imported = _service.ImportFile(input.Path);
            if (!imported.Ok) return new BatchItemResult(input.Path, false, imported.Error?.Message ?? "import failed");
            // The core digest describes the bytes actually imported; do not re-read mutable sources after export.
            sourceSha = imported.Result?["source"]?["sha256"]?.GetValue<string>() ?? "";
            if (input.ExpectedSha is not null && !string.Equals(input.ExpectedSha, sourceSha, StringComparison.OrdinalIgnoreCase))
                return new BatchItemResult(input.Path, false, CoreUxText.Get("UxCode_Batch_SourceChanged")) { SourceSha256 = sourceSha };
            if (!controller.Wait()) return new BatchItemResult(input.Path, false, "cancelled") { Status = "cancelled", SourceSha256 = sourceSha };
            var title = Path.GetFileNameWithoutExtension(input.Path);
            var built = _service.Build(title, imported.Result?["text"]?.GetValue<string>() ?? "");
            if (!built.Ok) return new BatchItemResult(input.Path, false, built.Error?.Message ?? "assemble failed") { SourceSha256 = sourceSha };
            if (!controller.Wait()) return new BatchItemResult(input.Path, false, "cancelled") { Status = "cancelled", SourceSha256 = sourceSha };
            Directory.CreateDirectory(itemDir);
            var exported = _service.Export(title, ProductionService.MarkdownOf(built), itemDir, "md");
            var outputPath = Path.Combine(itemDir, "result.md");
            var ok = exported.Ok && File.Exists(outputPath);
            return new BatchItemResult(input.Path, ok, ok ? "ok" : exported.Error?.Message ?? "export failed")
            { SourceSha256 = sourceSha, OutputPath = ok ? outputPath : "" };
        }
        catch (Exception ex) { return new BatchItemResult(input.Path, false, ex.Message) { SourceSha256 = sourceSha }; }
    }

    private static string WriteManifest(string runDir, int maxItems, bool cancelled, List<BatchItemResult> results, List<BatchEvent> events)
    {
        var manifestPath = Path.Combine(runDir, ".nf-batch-manifest.json");
        var manifest = new
        {
            schema = "nf-batch-manifest/1",
            created_at = DateTime.UtcNow.ToString("O"),
            budget = new { max_items = maxItems },
            cancelled,
            items = results.Select(r => new { path = r.Path, ok = r.Ok, message = r.Message,
                sha256 = r.ExpectedSha256 ?? r.SourceSha256, observed_sha256 = r.SourceSha256,
                status = r.Status, output_path = r.OutputPath }),
            events
        };
        AtomicFile.WriteAllText(manifestPath, JsonSerializer.Serialize(manifest, new JsonSerializerOptions { WriteIndented = true }));
        return manifestPath;
    }

    public BatchJobResult Replay(string manifestPath, string outDir, BatchController? controller = null)
    {
        if (new FileInfo(manifestPath).Length > 16 * 1024 * 1024) throw new InvalidDataException("Batch manifest exceeds 16 MiB.");
        using var doc = JsonDocument.Parse(File.ReadAllText(manifestPath));
        var root = doc.RootElement;
        if (root.GetProperty("schema").GetString() != "nf-batch-manifest/1") throw new JsonException("Unsupported batch manifest schema.");
        var inputs = root.GetProperty("items").EnumerateArray().Select(item =>
            new Input(item.GetProperty("path").GetString() ?? "", item.GetProperty("sha256").GetString() ?? ""));
        return RunInputs(inputs, outDir, controller, root.GetProperty("budget").GetProperty("max_items").GetInt32());
    }
}
