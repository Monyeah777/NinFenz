using System.Text.Json.Nodes;

namespace NFStudio.App.Core.Domain.Regression;

/// <summary>A-02：typed 快照 → 回传给 write op 的原始对象（原样交回，不在 C# 重塑/重算 digest）；只有写 op 需要这里接触 JSON 节点。</summary>
public static class RegressionJson
{
    public static JsonObject SuiteObject(RegressionSuiteSnapshot snapshot)
    {
        ArgumentNullException.ThrowIfNull(snapshot);
        return snapshot.Document;
    }

    public static JsonObject ReportObject(RegressionReportSnapshot snapshot)
    {
        ArgumentNullException.ThrowIfNull(snapshot);
        return snapshot.Document;
    }
}
