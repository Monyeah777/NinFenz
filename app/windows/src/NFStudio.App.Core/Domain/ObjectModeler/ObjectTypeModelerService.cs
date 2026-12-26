using System.Text.Json;
using System.Text.Json.Nodes;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.ObjectModeler;

/// <summary>一次 typed 核心调用的结果：Value 非 null 表示核心返回了 JSON object；Error 文案对齐页面旧 Err(CoreResponse)。</summary>
public sealed record ObjectModelerCall<T>(T? Value, string Error)
{
    public bool HasValue => Value is not null;
    public static ObjectModelerCall<T> Ok(T value) => new(value, "");
    public static ObjectModelerCall<T> Fail(string error) => new(default, error);
}

/// <summary>CoreResponse 错误 → 旧页面统一错误文案（PageUi.Err 的同一格式）。</summary>
public static class ObjectModelerErrors
{
    public static string Format(CoreResponse response)
    {
        var error = response.Error;
        var path = error?.Path;
        return "[" + (error?.Code ?? "NF-E") + "] " + (error?.Message ?? CoreUxText.Get("UxCode_ObjectModeler_DomainCoreCallFailed")) +
            CoreUxText.Get("UxCode_ObjectModeler_ErrorLineFixSep") + (error?.Fix ?? CoreUxText.Get("UxCode_ObjectModeler_DomainCheckInput")) +
            (string.IsNullOrWhiteSpace(path) ? "" : " · path=" + path);
    }
}

public enum ObjectExportVerifyFileStatus
{
    Ok,
    ReadFailed,
    NotObject,
}

public sealed record ObjectExportVerifyFileResult(
    ObjectExportVerifyFileStatus Status,
    string Message,
    ObjectModelerCall<ObjectExportVerifyView> Verify)
{
    public static ObjectExportVerifyFileResult Ok(ObjectModelerCall<ObjectExportVerifyView> verify) =>
        new(ObjectExportVerifyFileStatus.Ok, "", verify);

    public static ObjectExportVerifyFileResult ReadFailed(string message) =>
        new(ObjectExportVerifyFileStatus.ReadFailed, message, ObjectModelerCall<ObjectExportVerifyView>.Fail(""));

    public static ObjectExportVerifyFileResult NotObject() =>
        new(ObjectExportVerifyFileStatus.NotObject, "", ObjectModelerCall<ObjectExportVerifyView>.Fail(""));
}

/// <summary>
/// A-02：ObjectTypeService（同一 Rust 核心 op 的薄桥）上的 typed 门面。
/// 页面只依赖本类与 Domain/ObjectModeler 的类型；JsonNode/JsonDocument 只在这里与 parser 内出现。
/// </summary>
public sealed class ObjectTypeModelerService
{
    private readonly ObjectTypeService _raw;

    public ObjectTypeModelerService(ObjectTypeService raw)
    {
        ArgumentNullException.ThrowIfNull(raw);
        _raw = raw;
    }

    public string Root => _raw.Root;

    public ObjectModelerCall<ObjectTypeListView> TypeList() =>
        Read(_raw.TypeList(), ObjectModelerParser.ParseTypeList);

    public ObjectModelerCall<ObjectTypeShowView> TypeShow(string id, string? version = null) =>
        Read(_raw.TypeShow(id, version), ObjectModelerParser.ParseTypeShow);

    public ObjectModelerCall<ObjectTypeValidateView> TypeValidate(ObjectTypeDraft draft) =>
        Read(_raw.TypeValidate(RequestObject(draft.ToJson())), ObjectModelerParser.ParseTypeValidate);

    public ObjectModelerCall<ObjectTypeRegisterView> TypeRegister(ObjectTypeDraft draft, bool confirm) =>
        Read(_raw.TypeRegister(RequestObject(draft.ToJson()), confirm), ObjectModelerParser.ParseTypeRegister);

    public ObjectModelerCall<ObjectInstanceListView> InstanceList(string? typeId = null) =>
        Read(_raw.InstanceList(typeId), ObjectModelerParser.ParseInstanceList);

    public ObjectModelerCall<ObjectInstanceShowView> InstanceShow(string id) =>
        Read(_raw.InstanceShow(id), ObjectModelerParser.ParseInstanceShow);

    public ObjectModelerCall<ObjectInstanceValidateView> InstanceValidate(
        string typeId, ObjectFieldValues fields, bool deferRefs = false, string? id = null) =>
        Read(_raw.InstanceValidate(typeId, RequestObject(fields.ToJson()), deferRefs, id),
            ObjectModelerParser.ParseInstanceValidate);

    public ObjectModelerCall<ObjectInstanceSaveView> InstanceSave(
        string typeId, ObjectFieldValues fields, string? id, bool confirm,
        string? typeVersion = null, bool upgrade = false, bool deferRefs = false) =>
        Read(_raw.InstanceSave(typeId, RequestObject(fields.ToJson()), id, confirm, typeVersion, upgrade, null, deferRefs),
            ObjectModelerParser.ParseInstanceSave);

    public ObjectModelerCall<ObjectRevalidateView> InstanceRevalidate(string? typeId = null) =>
        Read(_raw.InstanceRevalidate(typeId), ObjectModelerParser.ParseRevalidate);

    public ObjectModelerCall<ObjectExportView> InstanceExport(string id, string outRel, bool confirm) =>
        Read(_raw.InstanceExport(id, outRel, confirm), ObjectModelerParser.ParseExport);

    public ObjectModelerCall<ObjectDeleteView> InstanceDelete(string id, bool confirm, string? ifMatchDigest = null) =>
        Read(_raw.InstanceDelete(id, confirm, ifMatchDigest), ObjectModelerParser.ParseDelete);

    public ObjectModelerCall<ObjectSearchView> InstanceSearch(
        string query, string? typeId = null, string? field = null, int? limit = null) =>
        Read(_raw.InstanceSearch(query, typeId, field, limit), ObjectModelerParser.ParseSearch);

    /// <summary>读数据根内导出物并调 object-export-verify 独立核验；文件读/解析异常与「不是 JSON object」分开报告。</summary>
    public ObjectExportVerifyFileResult ExportVerifyFile(string rel)
    {
        try
        {
            var path = Path.Combine(Root, (rel ?? "").Replace('/', Path.DirectorySeparatorChar));
            var text = File.ReadAllText(path);
            var node = JsonNode.Parse(text);
            if (node is null || node.GetValueKind() != JsonValueKind.Object) return ObjectExportVerifyFileResult.NotObject();
            var doc = node.AsObject();
            return ObjectExportVerifyFileResult.Ok(
                Read(_raw.ExportVerify(doc, null, true), ObjectModelerParser.ParseExportVerify));
        }
        catch (Exception ex)
        {
            return ObjectExportVerifyFileResult.ReadFailed(ex.Message);
        }
    }

    private static JsonObject RequestObject(string json) =>
        JsonNode.Parse(json)?.AsObject() ?? new JsonObject();

    private static ObjectModelerCall<T> Read<T>(CoreResponse response, Func<JsonElement, T> parse)
    {
        var error = ObjectModelerErrors.Format(response);
        if (response.Result is null) return ObjectModelerCall<T>.Fail(error);
        try
        {
            using var doc = JsonDocument.Parse(response.Result.ToJsonString());
            if (doc.RootElement.ValueKind != JsonValueKind.Object) return ObjectModelerCall<T>.Fail(error);
            return ObjectModelerCall<T>.Ok(parse(doc.RootElement));
        }
        catch (JsonException)
        {
            return ObjectModelerCall<T>.Fail(error);
        }
    }
}
