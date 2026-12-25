using System.Text.Json.Nodes;

namespace NFStudio.App.Core.Domain.Projection;

/// <summary>A-02：ProjectionService.Tweak 的既有签名要求 JSON 节点对象参数（服务不在本任务可改面）。
/// 这是 typed draft → projection-tweak 请求对象的唯一边界；页面自身不接触任何 JSON 节点类型。</summary>
public static class ProjectionRequestJson
{
    public static JsonObject Tweak(ProjectionTweakDraft draft)
    {
        ArgumentNullException.ThrowIfNull(draft);
        var t = new JsonObject();
        if (!string.IsNullOrWhiteSpace(draft.Prefix)) t["prefix"] = draft.Prefix;
        if (!string.IsNullOrWhiteSpace(draft.Suffix)) t["suffix"] = draft.Suffix;
        if (!string.IsNullOrWhiteSpace(draft.Label)) t["label"] = draft.Label;
        if (draft.Emphasis.Length > 0) t["emphasis"] = draft.Emphasis;
        return t;
    }
}

