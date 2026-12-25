using System.Text.Json.Nodes;

namespace NFStudio.App.Core.Domain.CommandPalette;

/// <summary>A-02：OnValidatePlan 解析后的 typed 草稿；底层 JSON 对象只保留在本请求边界文件内。</summary>
public sealed class CommandPalettePlanDraft
{
    internal CommandPalettePlanDraft(JsonObject node) { Node = node; }
    internal JsonObject Node { get; }
}

/// <summary>A-02：AgentService.CheckPlanObject 的既有签名要求 JsonObject 参数（服务不在本任务可改面）。
/// 这里集中旧 OnValidatePlan 的文本解析与 typed 草稿 -> 请求对象的唯一边界；页面自身不接触任何 JSON 节点类型。</summary>
public static class CommandPalettePlanJson
{
    /// <summary>旧 JsonNode.Parse(text) as JsonObject：语法错误照旧抛 JsonException；根不是对象时 null。</summary>
    public static CommandPalettePlanDraft? Parse(string? text)
    {
        if (JsonNode.Parse(text ?? "") is JsonObject node) return new CommandPalettePlanDraft(node);
        return null;
    }

    public static JsonObject PlanObject(CommandPalettePlanDraft draft)
    {
        ArgumentNullException.ThrowIfNull(draft);
        return draft.Node;
    }

    /// <summary>旧 CommandPlanCompiler.Compile(routes).ToJsonString()：组合计划对象 -> 紧凑 JSON 文本（只生成计划，不执行）。</summary>
    public static string PlanText(JsonObject plan)
    {
        ArgumentNullException.ThrowIfNull(plan);
        return plan.ToJsonString();
    }
}
