using System.Text.Json;
using System.Text.Json.Serialization;
using System.Text.Json.Nodes;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.Start;

/// <summary>A-02：StartPage 核心响应 → typed view 的唯一边界；形状不符返回 null，由页面沿用旧的 Err/状态文案。</summary>
public static class StartViewParser
{
    private static readonly JsonSerializerOptions SerializerOptions = new()
    {
        PropertyNameCaseInsensitive = false,
        DefaultIgnoreCondition = JsonIgnoreCondition.WhenWritingNull,
        NumberHandling = JsonNumberHandling.AllowReadingFromString,
    };

    /// <summary>start-options：旧页要求 Result 是对象且 options 是数组；否则 null → 读取失败状态。</summary>
    public static StartOptionsView? Options(CoreResponse response)
    {
        if (response.Result is not JsonObject root) return null;
        var view = ReadObject<StartOptionsView>(root);
        return view?.Options is null ? null : view;
    }

    /// <summary>start-new：旧页要求 Result 是对象且 state 是对象；否则 null → 新建失败状态。
    /// start-choose/back/start/show 的 Result 只要求是对象，于是用 Transition（state 缺失交给 ApplyState 提示）。</summary>
    public static StartTransitionView? New(CoreResponse response)
    {
        if (response.Result is not JsonObject root) return null;
        var view = ReadObject<StartTransitionView>(root);
        return view?.State is null ? null : view;
    }

    public static StartTransitionView? Transition(CoreResponse response) =>
        response.Result is JsonObject root ? ReadObject<StartTransitionView>(root) : null;

    private static T? ReadObject<T>(JsonObject node) where T : class
    {
        try { return JsonSerializer.Deserialize<T>(node.ToJsonString(), SerializerOptions); }
        catch (JsonException) { return null; }
        catch (NotSupportedException) { return null; }
    }
}
