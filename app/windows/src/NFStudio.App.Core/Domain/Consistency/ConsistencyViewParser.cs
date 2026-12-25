using System.Text.Json;
using System.Text.Json.Serialization;
using System.Text.Json.Nodes;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.Consistency;

/// <summary>A-02：核心响应 → typed view 的唯一边界；形状不符返回 null，由页面沿用旧的通用 Err 文案。</summary>
public static class ConsistencyViewParser
{
    private static readonly JsonSerializerOptions Options = new()
    {
        PropertyNameCaseInsensitive = false,
        DefaultIgnoreCondition = JsonIgnoreCondition.WhenWritingNull,
        NumberHandling = JsonNumberHandling.AllowReadingFromString,
    };

    public static ConsistencyPolicyListView? PolicyList(CoreResponse response) => Read<ConsistencyPolicyListView>(response);

    public static ConsistencyPolicyShowView? PolicyShow(CoreResponse response) => Read<ConsistencyPolicyShowView>(response);

    public static ConsistencyReportListView? ReportList(CoreResponse response) => Read<ConsistencyReportListView>(response);

    /// <summary>consistency-check：要求结果是 JSON 对象；返回 typed view + 原始报告对象（保存时原样回传给 core）。</summary>
    public static ConsistencyReportSnapshot? Check(CoreResponse response)
    {
        if (response.Result is not JsonObject root) return null;
        var view = Read<ConsistencyReportView>(response);
        return view is null ? null : new ConsistencyReportSnapshot(view, root);
    }

    /// <summary>consistency-report-show：旧页要求 sh["report"] 是 JsonObject；否则回退 Err。</summary>
    public static ConsistencyReportShowView? ReportShow(CoreResponse response)
    {
        if (response.Result is not JsonObject root || root["report"] is not JsonObject reportNode) return null;
        var view = Read<ConsistencyReportShowView>(response);
        if (view is null) return null;
        var report = ReadObject<ConsistencyReportView>(reportNode);
        if (report is null) return null;
        view.Report = new ConsistencyReportSnapshot(report, reportNode);
        return view;
    }

    public static ConsistencyReportVerifyView? ReportVerify(CoreResponse response) => Read<ConsistencyReportVerifyView>(response);

    public static ConsistencyReportSaveView? ReportSave(CoreResponse response) => Read<ConsistencyReportSaveView>(response);

    /// <summary>既有 Card/Projection/Qa 修复 op：旧页只判 Result is JsonObject 并读 already（不存在 JsonObject 即失败）。</summary>
    public static ConsistencyRepairOperationView? Operation(CoreResponse response) => Read<ConsistencyRepairOperationView>(response);

    public static T? Read<T>(CoreResponse response) where T : class
    {
        if (response.Result is null) return null;
        try { return JsonSerializer.Deserialize<T>(response.Result.ToJsonString(), Options); }
        catch (JsonException) { return null; }
        catch (NotSupportedException) { return null; }
    }

    private static T? ReadObject<T>(JsonObject node) where T : class
    {
        try { return JsonSerializer.Deserialize<T>(node.ToJsonString(), Options); }
        catch (JsonException) { return null; }
        catch (NotSupportedException) { return null; }
    }
}
