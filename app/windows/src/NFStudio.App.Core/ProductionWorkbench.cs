using System.Text.Json.Nodes;

namespace NFStudio.App.Core;

/// <summary>P0 窗口/视图模型：Import → Build → Export；不直接碰 UI 或 core 语义。</summary>
public sealed record WorkbenchOutput(string Title, string Markdown, string? SourcePath, AssemblySource? Source = null);

public sealed class ProductionWorkbench
{
    private readonly ProductionService _service;

    public ProductionWorkbench(ProductionService service) => _service = service;

    public string AbiVersion => _service.AbiVersion;
    public NFStudio.CoreClient.CoreClient Client => _service.Client;
    public string? SourcePath { get; private set; }
    private string _title = "";
    public string Title
    {
        get => _title;
        set { if (_title != value) InvalidateOutput(); _title = value; }
    }
    public string Text { get; private set; } = "";
    public WorkbenchOutput? CurrentOutput { get; private set; }
    public WorkbenchOutput? PreviousOutput { get; private set; }
    public string Markdown => CurrentOutput?.Markdown ?? "";
    public string OutputHint => PreviousOutput is null
        ? CoreUxText.Get("UxCode_Studio_BuildFirst") : CoreUxText.Get("UxCode_Studio_Stale");
    public string? ErrorCode { get; private set; }

    public void InvalidateOutput()
    {
        if (CurrentOutput is not null) PreviousOutput = CurrentOutput;
        CurrentOutput = null;
        LastPlan = LastSpec = LastMeta = null;
        LastUncited = new();
    }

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
        ErrorCode = null;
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
            InvalidateOutput();
            Text = response.Result?["text"]?.GetValue<string>() ?? "";
            SourcePath = Path.GetFullPath(path);
            Title = Path.GetFileNameWithoutExtension(path);
            Message = CoreUxText.Format("UxCode_CoreB_ProductionWorkbench_001", Path.GetFileName(path), Text.Length);
            return true;
        }
        finally
        {
            Busy = false;
        }
    }

    public void SetText(string text)
    {
        if (Text == text) return;
        InvalidateOutput();
        Text = text;
    }

    /// <summary>写入装配结果（Markdown）；供大纲/校验等对“已装配文档”的编辑使用。</summary>
    public void SetMarkdown(string markdown)
    {
        if (Markdown == markdown) return;
        InvalidateOutput();
        if (!string.IsNullOrWhiteSpace(markdown)) CurrentOutput = new(Title, markdown, SourcePath);
    }

    public bool Build(IEnumerable<JsonObject>? claims = null, JsonObject? inputs = null)
    {
        Busy = true;
        ErrorCode = null;
        Error = null;
        Message = null;
        try
        {
            InvalidateOutput();
            var rows = claims?.ToArray();
            var response = _service.BuildV2(Title, Text, rows, inputs);
            if (!response.Ok)
            {
                Error = Describe(response);
                return false;
            }
            var markdown = ProductionService.MarkdownOf(response);
            if (string.IsNullOrWhiteSpace(markdown))
            {
                Error = CoreUxText.Get("UxCode_Studio_EmptyResult");
                return false;
            }
            LastUncited = (response.Result?["uncited_claims"] as JsonArray)?.OfType<JsonValue>()
                .Select(v => v.GetValue<string>()).Where(v => !string.IsNullOrWhiteSpace(v)).ToList() ?? new();
            LastPlan = response.Result?["plan"] as JsonObject;
            LastSpec = response.Result?["spec"] as JsonObject;
            LastMeta = response.Result?["meta"] as JsonObject;
            var source = LastPlan is null || LastSpec is null ? null :
                AssemblySource.Capture(Title, Text, rows, inputs, LastPlan, LastSpec);
            CurrentOutput = new(Title, markdown, SourcePath, source);
            Message = CoreUxText.Format("UxCode_CoreB_ProductionWorkbench_002", Markdown.Length);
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
        ErrorCode = null;
        Error = null;
        Message = null;
        try
        {
            if (CurrentOutput is not { } output) { Error = OutputHint; return false; }
            var response = _service.Export(output.Title, output.Markdown, outDir, format);
            if (!response.Ok)
            {
                Error = Describe(response);
                return false;
            }
            Message = CoreUxText.Format("UxCode_CoreB_ProductionWorkbench_003", format, Path.GetFullPath(outDir));
            return true;
        }
        finally
        {
            Busy = false;
        }
    }

    private string Describe(NFStudio.CoreClient.CoreResponse response)
    {
        ErrorCode = response.Error?.Code;
        return DescribeFailure(response);
    }

    public static string DescribeFailure(NFStudio.CoreClient.CoreResponse response)
    {
        if (response.Error is not { } e) return CoreUxText.Format("UxCode_Studio_Exit", response.Exit);
        var fix = string.IsNullOrWhiteSpace(e.Fix) || e.Message == e.Fix ? "" : " · " + e.Fix;
        return e.Message + fix + Environment.NewLine + CoreUxText.Format("UxCode_Studio_Code", e.Code);
    }
}
