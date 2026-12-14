using System.Text.Json.Nodes;

namespace NFStudio.App.Core;

/// <summary>P0 窗口/视图模型：Import → Build → Export；不直接碰 UI 或 core 语义。</summary>
public sealed class ProductionWorkbench
{
    private readonly ProductionService _service;

    public ProductionWorkbench(ProductionService service) => _service = service;

    public string AbiVersion => _service.AbiVersion;
    public NFStudio.CoreClient.CoreClient Client => _service.Client;
    public string? SourcePath { get; private set; }
    public string Title { get; set; } = "";
    public string Text { get; private set; } = "";
    public string Markdown { get; private set; } = "";
    public JsonObject? LastPlan { get; private set; }
    public JsonObject? LastSpec { get; private set; }
    public JsonObject? LastMeta { get; private set; }
    public List<string> LastUncited { get; private set; } = new();
    public string? Error { get; private set; }
    public string? Message { get; private set; }
    public bool Busy { get; private set; }

    public bool Import(string path)
    {
        Busy = true;
        Error = null;
        Message = null;
        try
        {
            var response = _service.ImportFile(path);
            if (!response.Ok)
            {
                Error = Describe(response);
                return false;
            }
            Text = response.Result?["text"]?.GetValue<string>() ?? "";
            SourcePath = Path.GetFullPath(path);
            if (string.IsNullOrWhiteSpace(Title)) Title = Path.GetFileNameWithoutExtension(path);
            Message = $"已导入 {Path.GetFileName(path)}（{Text.Length} 字符）";
            return true;
        }
        finally
        {
            Busy = false;
        }
    }

    public void SetText(string text) => Text = text;

    /// <summary>写入装配结果（Markdown）；供大纲/校验等对“已装配文档”的编辑使用。</summary>
    public void SetMarkdown(string markdown) => Markdown = markdown;

    public bool Build(IEnumerable<JsonObject>? claims = null, JsonObject? inputs = null)
    {
        Busy = true;
        Error = null;
        Message = null;
        try
        {
            var response = _service.BuildV2(Title, Text, claims, inputs);
            if (!response.Ok)
            {
                Error = Describe(response);
                return false;
            }
            Markdown = ProductionService.MarkdownOf(response);
            LastUncited = (response.Result?["uncited_claims"] as JsonArray)?.OfType<JsonValue>()
                .Select(v => v.GetValue<string>()).Where(v => !string.IsNullOrWhiteSpace(v)).ToList() ?? new();
            LastPlan = response.Result?["plan"] as JsonObject;
            LastSpec = response.Result?["spec"] as JsonObject;
            LastMeta = response.Result?["meta"] as JsonObject;
            Message = $"装配完成：Markdown {Markdown.Length} 字符";
            return true;
        }
        finally
        {
            Busy = false;
        }
    }

    public bool Export(string outDir, string format = "md")
    {
        Busy = true;
        Error = null;
        Message = null;
        try
        {
            var response = _service.Export(Title, Markdown, outDir, format);
            if (!response.Ok)
            {
                Error = Describe(response);
                return false;
            }
            Message = $"已导出 {format} 到 {Path.GetFullPath(outDir)}";
            return true;
        }
        finally
        {
            Busy = false;
        }
    }

    private static string Describe(NFStudio.CoreClient.CoreResponse response) =>
        response.Error is { } e ? $"{e.Code}: {e.Message}" : $"核心返回失败（exit={response.Exit}）";
}
