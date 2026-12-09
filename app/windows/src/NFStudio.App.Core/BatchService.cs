namespace NFStudio.App.Core;

public sealed record BatchItemResult(string Path, bool Ok, string Message);

/// <summary>桌面批量：每个文件独立 import→assemble→export；单项失败不阻断。</summary>
public sealed class BatchService
{
    private readonly ProductionService _service;

    public BatchService(ProductionService service) => _service = service;

    public IReadOnlyList<BatchItemResult> Run(IEnumerable<string> files, string outDir)
    {
        Directory.CreateDirectory(outDir);
        var result = new List<BatchItemResult>();
        foreach (var file in files)
        {
            try
            {
                var imported = _service.ImportFile(file);
                if (!imported.Ok)
                {
                    result.Add(new BatchItemResult(file, false, imported.Error?.Message ?? "import failed"));
                    continue;
                }
                var text = imported.Result?["text"]?.GetValue<string>() ?? "";
                var built = _service.Build(Path.GetFileNameWithoutExtension(file), text);
                if (!built.Ok)
                {
                    result.Add(new BatchItemResult(file, false, built.Error?.Message ?? "assemble failed"));
                    continue;
                }
                var exported = _service.Export(
                    Path.GetFileNameWithoutExtension(file),
                    ProductionService.MarkdownOf(built),
                    outDir,
                    "md");
                result.Add(new BatchItemResult(file, exported.Ok, exported.Ok ? "ok" : exported.Error?.Message ?? "export failed"));
            }
            catch (Exception ex)
            {
                result.Add(new BatchItemResult(file, false, ex.Message));
            }
        }
        return result;
    }
}
