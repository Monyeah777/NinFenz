using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.Json.Serialization;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.Regression;

/// <summary>A-02：核心响应 → typed view 的唯一边界；形状不符返回 null，由页面沿用旧的通用 Err 文案。</summary>
public static class RegressionViewParser
{
    private static readonly JsonSerializerOptions Options = new()
    {
        PropertyNameCaseInsensitive = false,
        DefaultIgnoreCondition = JsonIgnoreCondition.WhenWritingNull,
        NumberHandling = JsonNumberHandling.AllowReadingFromString,
    };

    /// <summary>regression-run / regression-report-show：结果是 report 对象时返回 typed view + 原始文档。</summary>
    public static RegressionReportSnapshot? Report(CoreResponse response)
    {
        if (response.Result is not JsonObject root) return null;
        var view = ReadObject<RegressionReportView>(root);
        return view is null ? null : new RegressionReportSnapshot(view, root);
    }

    public static RegressionSuiteListView? SuiteList(CoreResponse response) => Read<RegressionSuiteListView>(response);

    public static RegressionDeliverableView? Deliverable(CoreResponse response) => Read<RegressionDeliverableView>(response);

    /// <summary>regression-suite-show：结果是 suite 对象时包成可保存快照；否则 null（旧页 Result is JsonObject 门）。</summary>
    public static RegressionSuiteSnapshot? Suite(CoreResponse response) =>
        response.Result is JsonObject root ? new RegressionSuiteSnapshot(root) : null;

    public static RegressionSuiteSaveView? SuiteSave(CoreResponse response) => Read<RegressionSuiteSaveView>(response);

    public static RegressionReportSaveView? ReportSave(CoreResponse response) => Read<RegressionReportSaveView>(response);

    public static RegressionReportVerifyView? ReportVerify(CoreResponse response) => Read<RegressionReportVerifyView>(response);

    public static RegressionReportListView? ReportList(CoreResponse response) => Read<RegressionReportListView>(response);

    /// <summary>旧 OnSaveSuite 的 .json 分支：JsonNode.Parse(File.ReadAllText(path)) as JsonObject；
    /// 读/解析异常时把原异常 Message 交回页面（旧文案 `[NF-REG-002] 读不到/解析不了 suite 文件：`）；根不是对象返回 null 且 error=null。</summary>
    public static RegressionSuiteSnapshot? SuiteFile(string path, out string? error)
    {
        error = null;
        try
        {
            return JsonNode.Parse(File.ReadAllText(path)) is JsonObject root ? new RegressionSuiteSnapshot(root) : null;
        }
        catch (Exception ex)
        {
            error = ex.Message;
            return null;
        }
    }

    private static T? Read<T>(CoreResponse response) where T : class =>
        response.Result is JsonObject root ? ReadObject<T>(root) : null;

    private static T? ReadObject<T>(JsonObject node) where T : class
    {
        try { return JsonSerializer.Deserialize<T>(node.ToJsonString(), Options); }
        catch (JsonException) { return null; }
        catch (NotSupportedException) { return null; }
    }
}
