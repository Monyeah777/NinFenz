using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.Json.Serialization;

namespace NFStudio.App.Core.Domain.Regression;

/// <summary>A-02：RegressionPage 的 typed 读面。核心响应只在 Domain/Regression 解析；页面只读这些视图，不接触 JSON 节点。</summary>
public sealed class RegressionAssertionView
{
    [JsonPropertyName("kind")] public string? Kind { get; init; }
    [JsonPropertyName("path")] public string? Path { get; init; }
    [JsonPropertyName("op")] public string? Op { get; init; }
    [JsonPropertyName("expected")] public JsonElement? Expected { get; init; }
    [JsonPropertyName("actual")] public JsonElement? Actual { get; init; }
    [JsonPropertyName("state")] public string? State { get; init; }
}

/// <summary>case.diff；expected/actual 可能是任意 JSON 值，旧页用 S() 显示 JSON 文本。</summary>
public sealed class RegressionDiffView
{
    [JsonPropertyName("kind")] public string? Kind { get; init; }
    [JsonPropertyName("path")] public string? Path { get; init; }
    [JsonPropertyName("expected")] public JsonElement? Expected { get; init; }
    [JsonPropertyName("actual")] public JsonElement? Actual { get; init; }
    [JsonPropertyName("message")] public string? Message { get; init; }
}

/// <summary>case.first_diff；char_offset 为数字或 null，expected_context/actual_context 可缺省或 null。</summary>
public sealed class RegressionFirstDiffView
{
    [JsonPropertyName("path")] public string? Path { get; init; }
    [JsonPropertyName("expected")] public JsonElement? Expected { get; init; }
    [JsonPropertyName("actual")] public JsonElement? Actual { get; init; }
    [JsonPropertyName("char_offset")] public JsonElement? CharOffset { get; init; }
    [JsonPropertyName("expected_context")] public JsonElement? ExpectedContext { get; init; }
    [JsonPropertyName("actual_context")] public JsonElement? ActualContext { get; init; }
}

/// <summary>cases[].issues 与 report-verify.issues 共用（path/code/message/fix）。</summary>
public sealed class RegressionIssueView
{
    [JsonPropertyName("path")] public string? Path { get; init; }
    [JsonPropertyName("code")] public string? Code { get; init; }
    [JsonPropertyName("message")] public string? Message { get; init; }
    [JsonPropertyName("fix")] public string? Fix { get; init; }
}

public sealed class RegressionWarningView
{
    [JsonPropertyName("code")] public string? Code { get; init; }
    [JsonPropertyName("case_id")] public string? CaseId { get; init; }
    [JsonPropertyName("message")] public string? Message { get; init; }
}

/// <summary>case.actual（object|null）：页面只读 exit/digest；旧页 as JsonObject 后索引。</summary>
public sealed class RegressionActualView
{
    [JsonPropertyName("exit")] public JsonElement? Exit { get; init; }
    [JsonPropertyName("digest")] public JsonElement? Digest { get; init; }
}

public sealed class RegressionCaseView
{
    [JsonPropertyName("case_id")] public string? CaseId { get; init; }
    [JsonPropertyName("kind")] public string? Kind { get; init; }
    [JsonPropertyName("status")] public string? Status { get; init; }
    [JsonPropertyName("skip_reason")] public string? SkipReason { get; init; }
    [JsonPropertyName("actual")] public RegressionActualView? Actual { get; init; }
    [JsonPropertyName("assertions")] public List<RegressionAssertionView?>? Assertions { get; init; }
    [JsonPropertyName("issues")] public List<RegressionIssueView?>? Issues { get; init; }
    [JsonPropertyName("diff")] public RegressionDiffView? Diff { get; init; }
    [JsonPropertyName("first_diff")] public RegressionFirstDiffView? FirstDiff { get; init; }
}

/// <summary>report.summary（run 与 report-list 的 summary 共用）。</summary>
public sealed class RegressionSummaryView
{
    [JsonPropertyName("verdict")] public string? Verdict { get; init; }
    [JsonPropertyName("total")] public long? Total { get; init; }
    [JsonPropertyName("selected")] public long? Selected { get; init; }
    [JsonPropertyName("passed")] public long? Passed { get; init; }
    [JsonPropertyName("failed")] public long? Failed { get; init; }
    [JsonPropertyName("skipped")] public long? Skipped { get; init; }
    [JsonPropertyName("errors")] public long? Errors { get; init; }
    [JsonPropertyName("assertions_total")] public long? AssertionsTotal { get; init; }
    [JsonPropertyName("assertions_failed")] public long? AssertionsFailed { get; init; }
}

/// <summary>report.selection：changed/affected/unaffected/unknown 是 JSON 数组，旧页用 S() 显示紧凑 JSON。</summary>
public sealed class RegressionSelectionView
{
    [JsonPropertyName("mode")] public string? Mode { get; init; }
    [JsonPropertyName("changed")] public JsonElement? Changed { get; init; }
    [JsonPropertyName("affected")] public JsonElement? Affected { get; init; }
    [JsonPropertyName("unaffected")] public JsonElement? Unaffected { get; init; }
    [JsonPropertyName("unknown")] public JsonElement? Unknown { get; init; }
    [JsonPropertyName("policy")] public string? Policy { get; init; }
}

/// <summary>nf-regression-report/1（regression-run 与 regression-report-show 直接返回该对象）。</summary>
public sealed class RegressionReportView
{
    [JsonPropertyName("id")] public string? Id { get; init; }
    [JsonPropertyName("report_digest")] public string? ReportDigest { get; init; }
    [JsonPropertyName("suite_id")] public string? SuiteId { get; init; }
    [JsonPropertyName("suite_version")] public string? SuiteVersion { get; init; }
    [JsonPropertyName("suite_digest")] public string? SuiteDigest { get; init; }
    [JsonPropertyName("created_at")] public string? CreatedAt { get; init; }
    [JsonPropertyName("summary")] public RegressionSummaryView? Summary { get; init; }
    [JsonPropertyName("selection")] public RegressionSelectionView? Selection { get; init; }
    [JsonPropertyName("cases")] public List<RegressionCaseView?>? Cases { get; init; }
    [JsonPropertyName("warnings")] public List<RegressionWarningView?>? Warnings { get; init; }
}

/// <summary>run/report-show 结果：typed view + 原始报告对象（Domain 内保留，保存时原样交给 RegressionService.SaveReport，不改摘要）。</summary>
public sealed class RegressionReportSnapshot
{
    internal RegressionReportSnapshot(RegressionReportView view, JsonObject document)
    {
        View = view;
        Document = document;
    }

    public RegressionReportView View { get; }
    internal JsonObject Document { get; }
}

/// <summary>suite-list.invalid / report-list.invalid 共用。</summary>
public sealed class RegressionInvalidFileView
{
    [JsonPropertyName("path")] public string? Path { get; init; }
    [JsonPropertyName("code")] public string? Code { get; init; }
    [JsonPropertyName("message")] public string? Message { get; init; }
}

public sealed class RegressionSuiteItemView
{
    [JsonPropertyName("id")] public string? Id { get; init; }
    [JsonPropertyName("valid")] public JsonElement? Valid { get; init; }
    [JsonPropertyName("issues_count")] public long? IssuesCount { get; init; }
    [JsonPropertyName("version")] public string? Version { get; init; }
    [JsonPropertyName("case_count")] public long? CaseCount { get; init; }
    [JsonPropertyName("pack_id")] public string? PackId { get; init; }
    [JsonPropertyName("pack_version")] public string? PackVersion { get; init; }
    [JsonPropertyName("recipe_id")] public string? RecipeId { get; init; }
    [JsonPropertyName("recipe_version")] public string? RecipeVersion { get; init; }
    [JsonPropertyName("suite_digest")] public string? SuiteDigest { get; init; }
    [JsonPropertyName("path")] public string? Path { get; init; }
}

public sealed class RegressionSuiteListView
{
    [JsonPropertyName("count")] public long? Count { get; init; }
    [JsonPropertyName("suites")] public List<RegressionSuiteItemView?>? Suites { get; init; }
    [JsonPropertyName("invalid")] public List<RegressionInvalidFileView?>? Invalid { get; init; }
}

/// <summary>可保存的 suite 原始对象（来自 suite-show 或 suite.json 文件）；保存时原样交回 RegressionService.SaveSuite。</summary>
public sealed class RegressionSuiteSnapshot
{
    internal RegressionSuiteSnapshot(JsonObject document) { Document = document; }
    internal JsonObject Document { get; }
}

public sealed class RegressionSuiteSaveView
{
    [JsonPropertyName("path")] public string? Path { get; init; }
    [JsonPropertyName("suite_id")] public string? SuiteId { get; init; }
    [JsonPropertyName("already")] public JsonElement? Already { get; init; }
    [JsonPropertyName("suite_digest")] public string? SuiteDigest { get; init; }
}

public sealed class RegressionReportSaveView
{
    [JsonPropertyName("path")] public string? Path { get; init; }
    [JsonPropertyName("report_id")] public string? ReportId { get; init; }
    [JsonPropertyName("already")] public JsonElement? Already { get; init; }
    [JsonPropertyName("verdict")] public string? Verdict { get; init; }
}

public sealed class RegressionReportVerifyView
{
    [JsonPropertyName("valid")] public JsonElement? Valid { get; init; }
    [JsonPropertyName("report_id")] public string? ReportId { get; init; }
    [JsonPropertyName("report_digest")] public string? ReportDigest { get; init; }
    [JsonPropertyName("recomputed_digest")] public string? RecomputedDigest { get; init; }
    [JsonPropertyName("verify_digest")] public string? VerifyDigest { get; init; }
    [JsonPropertyName("current")] public JsonElement? Current { get; init; }
    [JsonPropertyName("stale")] public JsonElement? Stale { get; init; }
    [JsonPropertyName("suite_found")] public JsonElement? SuiteFound { get; init; }
    [JsonPropertyName("suite_digest_matches")] public JsonElement? SuiteDigestMatches { get; init; }
    [JsonPropertyName("issues")] public List<RegressionIssueView?>? Issues { get; init; }
}

public sealed class RegressionDeliverableView
{
    [JsonPropertyName("deliverable")] public JsonElement? Deliverable { get; init; }
    [JsonPropertyName("target_type")] public string? TargetType { get; init; }
    [JsonPropertyName("target_id")] public string? TargetId { get; init; }
    [JsonPropertyName("target_version")] public string? TargetVersion { get; init; }
    [JsonPropertyName("version_source")] public string? VersionSource { get; init; }
    [JsonPropertyName("suite_id")] public string? SuiteId { get; init; }
    [JsonPropertyName("suite_version")] public string? SuiteVersion { get; init; }
    [JsonPropertyName("suite_digest")] public string? SuiteDigest { get; init; }
    [JsonPropertyName("suite_bound_version")] public string? SuiteBoundVersion { get; init; }
    [JsonPropertyName("cases_total")] public long? CasesTotal { get; init; }
    [JsonPropertyName("cases_executable")] public long? CasesExecutable { get; init; }
    [JsonPropertyName("reason")] public string? Reason { get; init; }
    [JsonPropertyName("fix")] public string? Fix { get; init; }
    [JsonPropertyName("reasons")] public List<RegressionIssueView?>? Reasons { get; init; }
}

public sealed class RegressionReportItemView
{
    [JsonPropertyName("id")] public string? Id { get; init; }
    [JsonPropertyName("valid")] public JsonElement? Valid { get; init; }
    [JsonPropertyName("verdict")] public string? Verdict { get; init; }
    [JsonPropertyName("passed")] public long? Passed { get; init; }
    [JsonPropertyName("failed")] public long? Failed { get; init; }
    [JsonPropertyName("skipped")] public long? Skipped { get; init; }
    [JsonPropertyName("suite_id")] public string? SuiteId { get; init; }
    [JsonPropertyName("report_digest")] public string? ReportDigest { get; init; }
    [JsonPropertyName("path")] public string? Path { get; init; }
}

public sealed class RegressionReportListView
{
    [JsonPropertyName("count")] public long? Count { get; init; }
    [JsonPropertyName("reports")] public List<RegressionReportItemView?>? Reports { get; init; }
    [JsonPropertyName("invalid")] public List<RegressionInvalidFileView?>? Invalid { get; init; }
}
