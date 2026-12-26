using System.Text.Json;
using System.Text.Json.Nodes;

namespace NFStudio.App.Core.Domain.ProjectionSpec;

/// <summary>A-02：声明文本/来源文本解析后的 typed 草稿；底层 JSON 对象只保留在本文件的请求边界内。</summary>
public sealed class ProjectionSpecDraft
{
    internal ProjectionSpecDraft(JsonObject node) { Node = node; }
    internal JsonObject Node { get; }
}

/// <summary>A-02：来源文本解析后的 typed 草稿；null 表示未填（旧 ReadSources 返回 null）。</summary>
public sealed class ProjectionSpecSourcesDraft
{
    internal ProjectionSpecSourcesDraft(JsonArray node) { Node = node; }
    internal JsonArray Node { get; }
}

/// <summary>A-02：ProjectionSpecService 的既有签名要求 JSON 节点参数（服务不在本任务可改面）。
/// 这里集中旧 ReadSpec/ReadSources 的文本解析、旧错误文案与 typed 草稿 -> 请求对象的唯一边界；
/// 页面自身不接触任何 JSON 节点类型。</summary>
public static class ProjectionSpecRequestJson
{
    /// <summary>旧 ReadSpec：解析 text 为 JSON 对象才算成功；错误文案逐字保留。</summary>
    public static bool TryReadSpec(string? text, out ProjectionSpecDraft? draft, out string error)
    {
        draft = null;
        error = "";
        try
        {
            if (JsonNode.Parse(text ?? "") is JsonObject o)
            {
                draft = new ProjectionSpecDraft(o);
                return true;
            }
            error = CoreUxText.Get("UxCode_ProjectionSpec_SpecNotJsonObjectError");
            return false;
        }
        catch (JsonException ex)
        {
            error = CoreUxText.Format("UxCode_ProjectionSpec_SpecJsonParseFailedFormat", ex.Message);
            return false;
        }
    }

    /// <summary>旧 ReadSources：空白为 null；数组 / {sources:[...]} / {kind,ref} 三种形状；错误文案逐字保留。</summary>
    public static bool TryReadSources(string? text, out ProjectionSpecSourcesDraft? sources, out string error)
    {
        sources = null;
        error = "";
        var trimmed = (text ?? "").Trim();
        if (trimmed.Length == 0) return true;
        try
        {
            var node = JsonNode.Parse(trimmed);
            if (node is JsonArray arr)
            {
                sources = new ProjectionSpecSourcesDraft(arr);
                return true;
            }
            if (node is JsonObject o)
            {
                if (o["sources"] is JsonArray inner)
                {
                    sources = new ProjectionSpecSourcesDraft(inner);
                    return true;
                }
                if (o["kind"] is not null && o["ref"] is not null)
                {
                    sources = new ProjectionSpecSourcesDraft(new JsonArray(o.DeepClone()));
                    return true;
                }
            }
            error = CoreUxText.Get("UxCode_ProjectionSpec_SourcesShapeError");
            return false;
        }
        catch (JsonException ex)
        {
            error = CoreUxText.Format("UxCode_ProjectionSpec_SourcesJsonParseFailedFormat", ex.Message);
            return false;
        }
    }

    /// <summary>typed 声明草稿 -> SpecValidate/SpecPreview/SpecApply 的 spec 参数（服务内部会 DeepClone）。</summary>
    public static JsonObject Spec(ProjectionSpecDraft draft)
    {
        ArgumentNullException.ThrowIfNull(draft);
        return draft.Node;
    }

    /// <summary>typed 来源草稿 -> SpecPreview/SpecApply 的 sources 参数；null 保持旧“未填”语义。</summary>
    public static JsonArray? Sources(ProjectionSpecSourcesDraft? sources) => sources?.Node;
}
