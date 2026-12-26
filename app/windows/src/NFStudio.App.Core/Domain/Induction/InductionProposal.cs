using System.Text.Json;
using System.Text.Json.Nodes;

namespace NFStudio.App.Core.Domain.Induction;

/// <summary>旧页 ProposalEditBox 解析的三种结局：合法 object / 不是合法 JSON（带异常消息）/ 不是 JSON object。</summary>
public enum InductionProposalParse
{
    Ok,
    InvalidJson,
    NotObject,
}

/// <summary>A-02：induction 候选 proposal 的 typed 编辑器（读字段 / 改字段 / 紧凑文本）。
/// 本文件是 Domain/Induction 里唯一的 System.Text.Json.Nodes 边界：InductionService.Edit 仍要求 JsonObject 入参，
/// 页面自身不接触任何 JSON 节点类型。字段写入沿用旧 JsonObject 索引器的「原位替换 / 新键追加」语义。</summary>
public sealed class InductionProposal
{
    private readonly JsonObject _node;

    private InductionProposal(JsonObject node) { _node = node; }

    public static InductionProposal Empty() => new(new JsonObject());

    /// <summary>候选里 proposal 是 object 时（解析边界只对 object 调用）。</summary>
    internal static InductionProposal FromElement(JsonElement element) =>
        new(JsonObject.Create(element) ?? new JsonObject());

    /// <summary>旧 po.ToJsonString() 的紧凑 JSON 文本。</summary>
    public string CompactText => _node.ToJsonString();

    /// <summary>旧页 S(node)：缺失/JSON null → ""，字符串取原文，数字/布尔/对象/数组取紧凑 JSON 文本。</summary>
    public string Text(string name) => InductionJson.Read(JsonSerializer.SerializeToElement(_node), name);

    /// <summary>旧 `p[name] is not null && Truth(p[name])`：JSON true 或字符串 "true"（大小写不敏感）为真。</summary>
    public bool Flag(string name)
    {
        var node = InductionJson.Property(JsonSerializer.SerializeToElement(_node), name);
        return node is not null && InductionJson.Truth(node);
    }

    /// <summary>旧 `p["examples"] is JsonArray ex ? ex.ToJsonString() : ""`。</summary>
    public string ExamplesText => _node["examples"] is JsonArray ex ? ex.ToJsonString() : "";

    /// <summary>旧页 ProposalEditBox 的 JSON 解析：失败时 error 为异常 Message，非 object 时 error 为空串。</summary>
    public static InductionProposalParse TryParse(string text, out InductionProposal? proposal, out string error)
    {
        proposal = null;
        error = "";
        try
        {
            using var doc = JsonDocument.Parse(text);
            if (doc.RootElement.ValueKind != JsonValueKind.Object) return InductionProposalParse.NotObject;
            proposal = new InductionProposal(JsonObject.Create(doc.RootElement.Clone()) ?? new JsonObject());
            return InductionProposalParse.Ok;
        }
        catch (Exception ex)
        {
            error = ex.Message;
            return InductionProposalParse.InvalidJson;
        }
    }

    public void SetName(string name) => _node["name"] = name;

    public void SetKind(string kind) => _node["kind"] = kind;

    public void SetRequired(bool required) => _node["required"] = required;

    public void SetLabel(string label) => _node["label"] = label;

    public void SetLevel(int level) => _node["level"] = level;

    /// <summary>旧 examples 解析：必须是 JSON 数组（文案仍写「字符串数组」，沿用旧判据）；失败文案逐字保留。</summary>
    public bool TrySetExamples(string raw, out string error)
    {
        error = "";
        try
        {
            using var doc = JsonDocument.Parse(raw);
            if (doc.RootElement.ValueKind != JsonValueKind.Array)
            {
                error = CoreUxText.Get("UxCode_Induction_ExamplesMustBeStringArray");
                return false;
            }
            var array = JsonArray.Create(doc.RootElement.Clone());
            if (array is null)
            {
                error = CoreUxText.Get("UxCode_Induction_ExamplesMustBeStringArray");
                return false;
            }
            _node["examples"] = array;
            return true;
        }
        catch (Exception ex)
        {
            error = CoreUxText.Format("UxCode_Induction_ExamplesInvalidJsonFormat", ex.Message);
            return false;
        }
    }

    /// <summary>InductionService.Edit 的 JsonObject 入参（唯一边界出口；服务内部 DeepClone，不持有本对象）。</summary>
    public JsonObject ToRequest() => _node;

}
