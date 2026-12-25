using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.Json.Serialization;

namespace NFStudio.App.Core.Domain.Consistency;

/// <summary>A-02：ConsistencyPage 的 typed 读面。核心响应只在 Domain/Consistency 解析；页面只读这些视图，不接触 JSON 节点。</summary>
public sealed class ConsistencyIssueView
{
    [JsonPropertyName("code")] public string? Code { get; init; }
    [JsonPropertyName("path")] public string? Path { get; init; }
    [JsonPropertyName("message")] public string? Message { get; init; }
    [JsonPropertyName("fix")] public string? Fix { get; init; }
    [JsonPropertyName("unit_id")] public string? UnitId { get; init; }
}

/// <summary>policy.source_graph（id/digest）与 report.source_graph（declared/current）共用。</summary>
public sealed class ConsistencySourceGraphView
{
    [JsonPropertyName("id")] public string? Id { get; init; }
    [JsonPropertyName("digest")] public string? Digest { get; init; }
    [JsonPropertyName("declared_digest")] public string? DeclaredDigest { get; init; }
    [JsonPropertyName("current_digest")] public string? CurrentDigest { get; init; }
}

/// <summary>policy.units 的声明单元；forms 是 JSON 数组，旧页用 S() 显示 JSON 文本。</summary>
public sealed class ConsistencyPolicyUnitView
{
    [JsonPropertyName("id")] public string? Id { get; init; }
    [JsonPropertyName("kind")] public string? Kind { get; init; }
    [JsonPropertyName("source_id")] public string? SourceId { get; init; }
    [JsonPropertyName("field")] public string? Field { get; init; }
    [JsonPropertyName("match")] public string? Match { get; init; }
    [JsonPropertyName("normalize")] public string? Normalize { get; init; }
    [JsonPropertyName("forms")] public JsonElement? Forms { get; init; }
}

public sealed class ConsistencyPolicyView
{
    [JsonPropertyName("source_graph")] public ConsistencySourceGraphView? SourceGraph { get; init; }
    [JsonPropertyName("artifacts")] public JsonElement? Artifacts { get; init; }
    [JsonPropertyName("units")] public List<ConsistencyPolicyUnitView?>? Units { get; init; }
}

/// <summary>consistency-policy-show 响应；policy 缺失时按旧页视为空策略（不整体失败）。</summary>
public sealed class ConsistencyPolicyShowView
{
    [JsonPropertyName("valid")] public JsonElement? Valid { get; init; }
    [JsonPropertyName("policy_digest")] public string? PolicyDigest { get; init; }
    [JsonPropertyName("policy")] public ConsistencyPolicyView? Policy { get; init; }
    [JsonPropertyName("issues")] public List<ConsistencyIssueView?>? Issues { get; init; }
}

public sealed class ConsistencyPolicyListItemView
{
    [JsonPropertyName("id")] public string? Id { get; init; }
    [JsonPropertyName("version")] public string? Version { get; init; }
    [JsonPropertyName("title")] public string? Title { get; init; }
    [JsonPropertyName("policy_digest")] public string? PolicyDigest { get; init; }
    [JsonPropertyName("valid")] public JsonElement? Valid { get; init; }
    [JsonPropertyName("units_count")] public long? UnitsCount { get; init; }
}

public sealed class ConsistencyPolicyListView
{
    [JsonPropertyName("policies")] public List<ConsistencyPolicyListItemView?>? Policies { get; init; }
    [JsonPropertyName("count")] public long? Count { get; init; }
}

/// <summary>report.summary（check 与 report-list 的 summary 同形）。</summary>
public sealed class ConsistencySummaryView
{
    [JsonPropertyName("units")] public long? Units { get; init; }
    [JsonPropertyName("consistent")] public long? Consistent { get; init; }
    [JsonPropertyName("mismatch")] public long? Mismatch { get; init; }
    [JsonPropertyName("missing")] public long? Missing { get; init; }
    [JsonPropertyName("unknown")] public long? Unknown { get; init; }
    [JsonPropertyName("observations")] public long? Observations { get; init; }
    [JsonPropertyName("matched")] public long? Matched { get; init; }
    [JsonPropertyName("mismatched")] public long? Mismatched { get; init; }
    [JsonPropertyName("missing_observations")] public long? MissingObservations { get; init; }
    [JsonPropertyName("unknown_observations")] public long? UnknownObservations { get; init; }
    [JsonPropertyName("passed")] public JsonElement? Passed { get; init; }
}

public sealed class ConsistencyReportListItemView
{
    [JsonPropertyName("id")] public string? Id { get; init; }
    [JsonPropertyName("valid")] public JsonElement? Valid { get; init; }
    [JsonPropertyName("summary")] public ConsistencySummaryView? Summary { get; init; }
    [JsonPropertyName("policy_id")] public string? PolicyId { get; init; }
    [JsonPropertyName("policy_version")] public string? PolicyVersion { get; init; }
    [JsonPropertyName("policy_digest")] public string? PolicyDigest { get; init; }
    [JsonPropertyName("report_digest")] public string? ReportDigest { get; init; }
    [JsonPropertyName("created_at")] public string? CreatedAt { get; init; }
}

public sealed class ConsistencyReportListView
{
    [JsonPropertyName("reports")] public List<ConsistencyReportListItemView?>? Reports { get; init; }
    [JsonPropertyName("count")] public long? Count { get; init; }
}

public sealed class ConsistencyObservationView
{
    [JsonPropertyName("form")] public string? Form { get; init; }
    [JsonPropertyName("path")] public string? Path { get; init; }
    [JsonPropertyName("field")] public string? Field { get; init; }
    [JsonPropertyName("state")] public string? State { get; init; }
    [JsonPropertyName("expected")] public string? Expected { get; init; }
    [JsonPropertyName("found")] public string? Found { get; init; }
    [JsonPropertyName("found_text")] public string? FoundText { get; init; }
    [JsonPropertyName("source_id")] public string? SourceId { get; init; }
    [JsonPropertyName("artifact_id")] public string? ArtifactId { get; init; }
    [JsonPropertyName("artifact_digest")] public string? ArtifactDigest { get; init; }
    [JsonPropertyName("occurrence_id")] public string? OccurrenceId { get; init; }
    [JsonPropertyName("occurrence_digest")] public string? OccurrenceDigest { get; init; }
    [JsonPropertyName("digest")] public string? Digest { get; init; }
    [JsonPropertyName("reason")] public string? Reason { get; init; }
}

/// <summary>report.repairs / mismatch.repair；payload 是 JSON 对象，旧页用 S() 显示 JSON 文本。</summary>
public sealed class ConsistencyRepairView
{
    [JsonPropertyName("action")] public string? Action { get; init; }
    [JsonPropertyName("op")] public string? Op { get; init; }
    [JsonPropertyName("artifact_kind")] public string? ArtifactKind { get; init; }
    [JsonPropertyName("artifact_id")] public string? ArtifactId { get; init; }
    [JsonPropertyName("occurrence_id")] public string? OccurrenceId { get; init; }
    [JsonPropertyName("path")] public string? Path { get; init; }
    [JsonPropertyName("command")] public string? Command { get; init; }
    [JsonPropertyName("payload")] public JsonElement? Payload { get; init; }
    [JsonPropertyName("requires_confirm")] public JsonElement? RequiresConfirm { get; init; }
    [JsonPropertyName("why")] public string? Why { get; init; }
}

public sealed class ConsistencyMismatchView
{
    [JsonPropertyName("unit_id")] public string? UnitId { get; init; }
    [JsonPropertyName("kind")] public string? Kind { get; init; }
    [JsonPropertyName("form")] public string? Form { get; init; }
    [JsonPropertyName("path")] public string? Path { get; init; }
    [JsonPropertyName("field")] public string? Field { get; init; }
    [JsonPropertyName("expected")] public string? Expected { get; init; }
    [JsonPropertyName("found")] public string? Found { get; init; }
    [JsonPropertyName("found_text")] public string? FoundText { get; init; }
    [JsonPropertyName("source_id")] public string? SourceId { get; init; }
    [JsonPropertyName("artifact_id")] public string? ArtifactId { get; init; }
    [JsonPropertyName("artifact_digest")] public string? ArtifactDigest { get; init; }
    [JsonPropertyName("occurrence_id")] public string? OccurrenceId { get; init; }
    [JsonPropertyName("occurrence_digest")] public string? OccurrenceDigest { get; init; }
    [JsonPropertyName("digest")] public string? Digest { get; init; }
    [JsonPropertyName("repair")] public ConsistencyRepairView? Repair { get; init; }
}

public sealed class ConsistencyReportUnitView
{
    [JsonPropertyName("unit_id")] public string? UnitId { get; init; }
    [JsonPropertyName("kind")] public string? Kind { get; init; }
    [JsonPropertyName("field")] public string? Field { get; init; }
    [JsonPropertyName("match")] public string? Match { get; init; }
    [JsonPropertyName("normalize")] public string? Normalize { get; init; }
    [JsonPropertyName("source_id")] public string? SourceId { get; init; }
    [JsonPropertyName("forms")] public JsonElement? Forms { get; init; }
    [JsonPropertyName("state")] public string? State { get; init; }
    [JsonPropertyName("expected")] public string? Expected { get; init; }
    [JsonPropertyName("expected_text")] public string? ExpectedText { get; init; }
    [JsonPropertyName("observations")] public List<ConsistencyObservationView?>? Observations { get; init; }
}

public sealed class ConsistencyReportInputView
{
    [JsonPropertyName("form")] public string? Form { get; init; }
    [JsonPropertyName("kind")] public string? Kind { get; init; }
    [JsonPropertyName("id")] public string? Id { get; init; }
    [JsonPropertyName("digest")] public string? Digest { get; init; }
    [JsonPropertyName("path")] public string? Path { get; init; }
}

/// <summary>nf-consistency-report/1（check 结果与 report-show 内嵌 report 共用）。</summary>
public sealed class ConsistencyReportView
{
    [JsonPropertyName("id")] public string? Id { get; init; }
    [JsonPropertyName("policy_id")] public string? PolicyId { get; init; }
    [JsonPropertyName("policy_version")] public string? PolicyVersion { get; init; }
    [JsonPropertyName("policy_digest")] public string? PolicyDigest { get; init; }
    [JsonPropertyName("report_digest")] public string? ReportDigest { get; init; }
    [JsonPropertyName("created_at")] public string? CreatedAt { get; init; }
    [JsonPropertyName("by")] public string? By { get; init; }
    [JsonPropertyName("source_graph")] public ConsistencySourceGraphView? SourceGraph { get; init; }
    [JsonPropertyName("inputs")] public List<ConsistencyReportInputView?>? Inputs { get; init; }
    [JsonPropertyName("units")] public List<ConsistencyReportUnitView?>? Units { get; init; }
    [JsonPropertyName("mismatches")] public List<ConsistencyMismatchView?>? Mismatches { get; init; }
    [JsonPropertyName("repairs")] public List<ConsistencyRepairView?>? Repairs { get; init; }
    [JsonPropertyName("issues")] public List<ConsistencyIssueView?>? Issues { get; init; }
    [JsonPropertyName("warnings")] public List<ConsistencyIssueView?>? Warnings { get; init; }
    [JsonPropertyName("summary")] public ConsistencySummaryView? Summary { get; init; }
}

/// <summary>check 结果或已存报告：typed view + 原始报告对象（Domain 内保留，保存时原样交给 ConsistencyService.ReportSave，不改摘要）。</summary>
public sealed class ConsistencyReportSnapshot
{
    internal ConsistencyReportSnapshot(ConsistencyReportView view, JsonObject document)
    {
        View = view;
        Document = document;
    }

    public ConsistencyReportView View { get; }
    internal JsonObject Document { get; }
}

public sealed class ConsistencyReportShowView
{
    [JsonPropertyName("valid")] public JsonElement? Valid { get; init; }
    [JsonPropertyName("report_digest")] public string? ReportDigest { get; init; }
    [JsonPropertyName("current")] public JsonElement? Current { get; init; }
    [JsonPropertyName("stale")] public JsonElement? Stale { get; init; }
    [JsonPropertyName("stale_reasons")] public List<ConsistencyIssueView?>? StaleReasons { get; init; }
    [JsonPropertyName("issues")] public List<ConsistencyIssueView?>? Issues { get; init; }

    /// <summary>report 必须为 JSON 对象（旧页 sh["report"] is JsonObject）；由 parser 手工挂接。</summary>
    [JsonIgnore] public ConsistencyReportSnapshot? Report { get; internal set; }
}

public sealed class ConsistencyReportVerifyView
{
    [JsonPropertyName("valid")] public JsonElement? Valid { get; init; }
    [JsonPropertyName("report_digest")] public string? ReportDigest { get; init; }
    [JsonPropertyName("recomputed_digest")] public string? RecomputedDigest { get; init; }
    [JsonPropertyName("current")] public JsonElement? Current { get; init; }
    [JsonPropertyName("stale")] public JsonElement? Stale { get; init; }
    [JsonPropertyName("issues")] public List<ConsistencyIssueView?>? Issues { get; init; }
}

public sealed class ConsistencyReportSaveView
{
    [JsonPropertyName("report_id")] public string? ReportId { get; init; }
    [JsonPropertyName("already")] public JsonElement? Already { get; init; }
    [JsonPropertyName("path")] public string? Path { get; init; }
    [JsonPropertyName("report_digest")] public string? ReportDigest { get; init; }
}

/// <summary>既有 Card/Projection/Qa 修复 op 的响应：旧页只判 Result 是 JSON 对象并读 already。</summary>
public sealed class ConsistencyRepairOperationView
{
    [JsonPropertyName("already")] public JsonElement? Already { get; init; }
}
