using System.Text.Json;
using System.Text.Json.Serialization;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.Reflow;

/// <summary>A-02：核心响应 → typed view 的唯一边界；形状不符返回 null，由页面沿用旧的通用 Err 文案。</summary>
public static class ReflowViewParser
{
    private static readonly JsonSerializerOptions Options = new()
    {
        PropertyNameCaseInsensitive = false,
        DefaultIgnoreCondition = JsonIgnoreCondition.WhenWritingNull,
        NumberHandling = JsonNumberHandling.AllowReadingFromString,
    };

    /// <summary>reflow-start / decide / show 的 draft 响应。</summary>
    public static ReflowDraftView? Draft(CoreResponse response) => Read<ReflowDraftView>(response);

    /// <summary>reflow-check：report + 可能回写的 reflow。</summary>
    public static ReflowCheckView? Check(CoreResponse response) => Read<ReflowCheckView>(response);

    /// <summary>reflow-apply：入库结果 + 回写的 reflow。</summary>
    public static ReflowApplyView? Apply(CoreResponse response) => Read<ReflowApplyView>(response);

    public static T? Read<T>(CoreResponse response) where T : class
    {
        var text = response.Result?.ToJsonString();
        if (string.IsNullOrEmpty(text)) return null;
        try { return JsonSerializer.Deserialize<T>(text, Options); }
        catch (JsonException) { return null; }
        catch (NotSupportedException) { return null; }
    }
}
