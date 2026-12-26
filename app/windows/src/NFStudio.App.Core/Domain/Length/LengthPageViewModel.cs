using System.Text.Json;
using System.Text.Json.Nodes;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.Length;

/// <summary>A-02：LengthPage 一次 typed 调用的结果：Value 为边界解析后的 typed view，Response 保留原 CoreResponse 供通用 Err 文案；Error 为旧页面读文件/输入校验的原文案。</summary>
public sealed class LengthCall<T> where T : class
{
    public LengthCall(T? value, CoreResponse response, string error = "")
    {
        Value = value;
        Response = response;
        Error = error;
    }

    public T? Value { get; }
    public CoreResponse Response { get; }
    public string Error { get; }
}

/// <summary>A-02：LengthPage 的 typed view model。页面只调用它；它负责读数据根内的 spec、发同一 LengthService 核心请求并把响应解析为 typed view。
/// JsonObject/JsonNode 只在此处作为 LengthService 既有 JSON 契约的薄边界出现，页面与 parser/views/text 均不接触。</summary>
public sealed class LengthPageViewModel
{
    private static readonly CoreResponse NoCall = new(false, 0, null, null);
    private readonly LengthService _service;
    private JsonObject? _spec;
    private string _specRel = "";

    public LengthPageViewModel(LengthService service) { _service = service; }

    public bool HasSpec => _spec is not null;

    public LengthCall<LengthBudgetView> LoadSpec(string rel)
    {
        _specRel = rel;
        var root = Path.GetFullPath(_service.Root);
        var full = Path.GetFullPath(Path.Combine(root, rel));
        if (!full.StartsWith(root, StringComparison.OrdinalIgnoreCase))
            return Fail<LengthBudgetView>(CoreUxText.Get("UxCode_Length_SpecPathOutOfRoot"));
        if (!File.Exists(full))
            return Fail<LengthBudgetView>(CoreUxText.Format("UxCode_Length_SpecNotFoundFormat", rel));
        JsonObject parsed;
        try
        {
            var node = JsonNode.Parse(File.ReadAllText(full, System.Text.Encoding.UTF8));
            if (node is not JsonObject obj) return Fail<LengthBudgetView>(CoreUxText.Get("UxCode_Length_SpecTopLevelMustBeObject"));
            var schema = LengthJson.Text(JsonSerializer.SerializeToElement(obj), "schema");
            if (schema != "nf-md-spec/1")
                return Fail<LengthBudgetView>(CoreUxText.Format("UxCode_Length_SpecWrongSchemaFormat", schema));
            parsed = obj;
        }
        catch (Exception ex)
        {
            return Fail<LengthBudgetView>(CoreUxText.Format("UxCode_Length_SpecReadFailedFormat", ex.Message));
        }
        _spec = parsed;
        var response = _service.BuildBudget(parsed);
        return new LengthCall<LengthBudgetView>(LengthParser.Budget(response), response);
    }

    public LengthCall<LengthCheckReportView> Check(IReadOnlyDictionary<string, string> contents)
    {
        if (_spec is null) return Fail<LengthCheckReportView>("");
        var req = new JsonObject();
        foreach (var kv in contents) req[kv.Key] = kv.Value;
        var response = _service.Check(_spec, req);
        return new LengthCall<LengthCheckReportView>(LengthParser.Report(response), response);
    }

    public LengthCall<LengthOperationView> SetSpecBudget(string slotId, string unit, bool clear, string minText, string maxText)
    {
        if (_spec is null) return Fail<LengthOperationView>(CoreUxText.Get("UxCode_Length_LoadBeforeEdit"));
        if (slotId.Length == 0) return Fail<LengthOperationView>(CoreUxText.Get("UxCode_Length_SlotIdRequired"));
        var patch = new JsonObject { ["slot_id"] = slotId, ["unit"] = unit };
        if (clear)
        {
            patch["clear"] = true;
        }
        else
        {
            var error = ApplyBounds(patch, minText, maxText);
            if (error.Length > 0) return Fail<LengthOperationView>(error);
        }
        var response = _service.SetSpecBudget(_specRel, patch, true);
        return new LengthCall<LengthOperationView>(LengthParser.Operation(response), response);
    }

    public LengthCall<LengthOperationView> SavePreset(bool confirm)
    {
        if (_spec is null) return Fail<LengthOperationView>(CoreUxText.Get("UxCode_Length_LoadBeforeSave"));
        var response = _service.SaveBudget(_spec, confirm);
        return new LengthCall<LengthOperationView>(LengthParser.Operation(response), response);
    }

    internal static string ApplyBounds(JsonObject patch, string minText, string maxText)
    {
        minText = minText.Trim();
        maxText = maxText.Trim();
        if (minText.Length == 0 && maxText.Length == 0) return CoreUxText.Get("UxCode_Length_MinOrMaxRequired");
        if (minText.Length > 0)
        {
            if (!int.TryParse(minText, out var minv) || minv < 0) return CoreUxText.Get("UxCode_Length_MinMustBeNonNegative");
            patch["min"] = minv;
        }
        if (maxText.Length > 0)
        {
            if (!int.TryParse(maxText, out var maxv) || maxv < 1) return CoreUxText.Get("UxCode_Length_MaxMustBeAtLeastOne");
            patch["max"] = maxv;
        }
        return "";
    }

    private static LengthCall<T> Fail<T>(string error) where T : class => new(null, NoCall, error);
}
