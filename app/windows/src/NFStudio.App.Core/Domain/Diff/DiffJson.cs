using System.Text.Json.Nodes;

namespace NFStudio.App.Core.Domain.Diff;

/// <summary>A-02：typed 报告 → 回传给 diff-save 的原始报告对象。
/// 原样保留核心返回的全部字段（不在 C# 重塑报告、不重算 digest）；只有写 op 需要这里接触 JSON 节点。</summary>
public static class DiffJson
{
    public static JsonObject ReportObject(DiffReport report)
    {
        ArgumentNullException.ThrowIfNull(report);
        if (string.IsNullOrEmpty(report.RawJson)) return new JsonObject();
        return JsonNode.Parse(report.RawJson) as JsonObject ?? new JsonObject();
    }
}
