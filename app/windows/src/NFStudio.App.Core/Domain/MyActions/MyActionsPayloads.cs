using System.Text.Json.Nodes;

namespace NFStudio.App.Core.Domain.MyActions;

/// <summary>A-02：动作规格的写请求边界。MyActionsService.Save/Update 的既有签名要求 JSON object 入参，
/// 服务不在可改面；这里只复刻旧 ParseSpec 的解析与错误文案，并原样持有对象回传，不读取业务字段。</summary>
public sealed class MyActionSpecPayload
{
    private readonly JsonObject _value;

    private MyActionSpecPayload(JsonObject value) { _value = value; }

    public JsonObject Value => _value;

    public static MyActionSpecPayload? Parse(string? text, out string error)
    {
        error = "";
        var raw = (text ?? "").Trim();
        if (raw.Length == 0)
        {
            error = "[NF-MA-010] 动作规格为空 · 修复：填写 {name,description?,params?,steps} JSON 后再保存/更新";
            return null;
        }
        try
        {
            if (JsonNode.Parse(raw) is JsonObject obj) return new MyActionSpecPayload(obj);
            error = "[NF-MA-010] 动作规格顶层必须是 JSON object · 修复：{name,description?,params?,steps}";
            return null;
        }
        catch (Exception ex)
        {
            error = "[NF-MA-010] 动作规格 JSON 解析失败：" + ex.Message + " · 修复：检查 JSON 语法";
            return null;
        }
    }
}

/// <summary>A-02：运行/预览参数的请求边界。空文本复刻旧 `new JsonObject()`（请求仍带 params:{}），
/// 非空文本必须是 JSON object，否则沿用旧错误文案。</summary>
public sealed class MyActionParamsPayload
{
    private readonly JsonObject _value;

    private MyActionParamsPayload(JsonObject value) { _value = value; }

    public JsonObject Value => _value;

    public static MyActionParamsPayload? Parse(string? text, out string error)
    {
        error = "";
        var raw = (text ?? "").Trim();
        if (raw.Length == 0) return new MyActionParamsPayload(new JsonObject());
        try
        {
            if (JsonNode.Parse(raw) is JsonObject obj) return new MyActionParamsPayload(obj);
            error = "[NF-MA-001] 参数必须是 JSON object · 修复：给 {参数名: 值}（如 {\"topic\":\"hello\"}）";
            return null;
        }
        catch (Exception ex)
        {
            error = "[NF-MA-001] 参数 JSON 解析失败：" + ex.Message + " · 修复：检查 JSON 语法";
            return null;
        }
    }
}
