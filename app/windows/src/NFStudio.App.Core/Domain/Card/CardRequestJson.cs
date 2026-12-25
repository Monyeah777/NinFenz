using System.Text.Json.Nodes;

namespace NFStudio.App.Core.Domain.Card;

/// <summary>A-02：CardService.Tweak 仍要求 JSON 节点对象参数（既有服务不在本任务可改面）。
/// 这是 typed draft → card-tweak 请求对象的唯一边界；页面自身不接触任何 JSON 节点类型。</summary>
public static class CardRequestJson
{
    public static JsonObject Tweak(CardTweakDraft draft)
    {
        ArgumentNullException.ThrowIfNull(draft);
        var t = new JsonObject();
        if (!string.IsNullOrWhiteSpace(draft.Title)) t["title"] = draft.Title;
        if (!string.IsNullOrWhiteSpace(draft.Body)) t["body"] = draft.Body;
        if (!string.IsNullOrWhiteSpace(draft.Prefix)) t["prefix"] = draft.Prefix;
        if (!string.IsNullOrWhiteSpace(draft.Suffix)) t["suffix"] = draft.Suffix;
        if (draft.Emphasis.Length > 0) t["emphasis"] = draft.Emphasis;
        return t;
    }
}
