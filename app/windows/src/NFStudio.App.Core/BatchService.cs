namespace NFStudio.App.Core;

public sealed record BatchItemResult(string Path, bool Ok, string Message)
{
    public string Status { get; init; } = Ok ? "ok" : "failed";
    public string SourceSha256 { get; init; } = "";
    // null means a fresh run. An empty replay digest is unverified and must stay blocked.
    public string? ExpectedSha256 { get; init; }
    public string OutputPath { get; init; } = "";
}

/// <summary>桌面批量：每个文件独立 import→assemble→export；单项失败不阻断。</summary>
public sealed class BatchService
{
    private readonly ProductionService _service;

    public BatchService(ProductionService service) => _service = service;

    public IReadOnlyList<BatchItemResult> Run(IEnumerable<string> files, string outDir)
        => new BatchJobService(_service).Run(files, outDir, maxItems: BatchJobService.MaximumItems).Results;
}
