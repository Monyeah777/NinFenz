using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.TaskCenter;

/// <summary>A-02：TaskCenter 的 CoreResponse → typed view 的唯一边界。
/// 顶层 Result 必须为 JSON 对象（否则 null → 页面沿用旧 Err/失败文案）；
/// 字段级读取复刻旧页 S / Truth / as 对象 / is 数组 / Count 的容错语义，不重算任何 digest/状态。
/// 不构造请求、不调用服务、不碰 UI。</summary>
public static class TaskCenterViewParser
{
    private static T? Read<T>(CoreResponse response, Func<JsonElement, T> parse) where T : class
    {
        if (TaskCenterText.Root(response) is not { } root) return null;
        try { return parse(root); }
        catch (InvalidOperationException) { return null; }
        catch (NotSupportedException) { return null; }
    }

    /// <summary>task-center-show → nf-task-center/1。</summary>
    public static TaskCenterTaskView? Task(CoreResponse response) => Read(response, ParseTask);

    /// <summary>task-center-submit / run / cancel / retry → nf-task-center-operation/1。</summary>
    public static TaskCenterOperationView? Operation(CoreResponse response) => Read(response, ParseOperation);

    /// <summary>task-center-list → nf-task-center-list/1。</summary>
    public static TaskCenterListView? Listing(CoreResponse response) => Read(response, ParseListing);

    /// <summary>task-center-logs → nf-task-center-log/1。</summary>
    public static TaskCenterLogsView? Logs(CoreResponse response) => Read(response, ParseLogs);

    /// <summary>task-center-verify → nf-task-center-verify/1（ok=false 仍是成功报告）。</summary>
    public static TaskCenterVerifyView? Verify(CoreResponse response) => Read(response, ParseVerify);

    private static TaskCenterProgressView ParseProgress(JsonElement m) => new()
    {
        Current = TaskCenterText.Text(m, "current"),
        Total = TaskCenterText.Text(m, "total"),
        Percent = TaskCenterText.Text(m, "percent"),
        Message = TaskCenterText.Text(m, "message"),
    };

    private static TaskCenterStepView ParseStep(JsonElement s) => new()
    {
        Index = TaskCenterText.Text(s, "index"),
        Name = TaskCenterText.Text(s, "name"),
        Status = TaskCenterText.Text(s, "status"),
        Message = TaskCenterText.Text(s, "message"),
        StartedAt = TaskCenterText.Text(s, "started_at"),
        FinishedAt = TaskCenterText.Text(s, "finished_at"),
    };

    private static TaskCenterErrorView ParseError(JsonElement e) => new()
    {
        Code = TaskCenterText.Text(e, "code"),
        Message = TaskCenterText.Text(e, "message"),
        Fix = TaskCenterText.Text(e, "fix"),
        Step = TaskCenterText.Text(e, "step"),
    };

    private static TaskCenterArtifactView ParseArtifact(JsonElement a) => new()
    {
        Kind = TaskCenterText.Text(a, "kind"),
        Path = TaskCenterText.Text(a, "path"),
        Digest = TaskCenterText.Text(a, "digest"),
        Bytes = TaskCenterText.Text(a, "bytes"),
        Label = TaskCenterText.Text(a, "label"),
        Step = TaskCenterText.Text(a, "step"),
    };

    private static TaskCenterLogView ParseLog(JsonElement l) => new()
    {
        Seq = TaskCenterText.Text(l, "seq"),
        At = TaskCenterText.Text(l, "at"),
        Level = TaskCenterText.Text(l, "level"),
        Message = TaskCenterText.Text(l, "message"),
        Step = TaskCenterText.Text(l, "step"),
    };

    private static TaskCenterTaskView ParseTask(JsonElement m) => new()
    {
        Id = TaskCenterText.Text(m, "id"),
        Kind = TaskCenterText.Text(m, "kind"),
        SubmittedVia = TaskCenterText.Text(m, "submitted_via"),
        Status = TaskCenterText.Text(m, "status"),
        Title = TaskCenterText.Text(m, "title"),
        Attempt = TaskCenterText.Text(m, "attempt"),
        RetryOf = TaskCenterText.Text(m, "retry_of"),
        RetryOfIsNull = TaskCenterText.IsNull(m, "retry_of"),
        TaskDigest = TaskCenterText.Text(m, "task_digest"),
        CreatedAt = TaskCenterText.Text(m, "created_at"),
        UpdatedAt = TaskCenterText.Text(m, "updated_at"),
        CancelRequested = TaskCenterText.Text(m, "cancel_requested"),
        Progress = TaskCenterText.Object(m, "progress") is { } p ? ParseProgress(p) : null,
        Steps = TaskCenterText.ArrayItems(m, "steps").Select(ParseStep).ToList(),
        Error = TaskCenterText.Object(m, "error") is { } e ? ParseError(e) : null,
        Artifacts = TaskCenterText.ArrayItems(m, "artifacts").Select(ParseArtifact).ToList(),
        Logs = TaskCenterText.ArrayItems(m, "logs").Select(ParseLog).ToList(),
    };

    private static TaskCenterSummaryView ParseSummary(JsonElement m) => new()
    {
        Id = TaskCenterText.Text(m, "id"),
        Kind = TaskCenterText.Text(m, "kind"),
        Title = TaskCenterText.Text(m, "title"),
        SubmittedVia = TaskCenterText.Text(m, "submitted_via"),
        Status = TaskCenterText.Text(m, "status"),
        Progress = TaskCenterText.Object(m, "progress") is { } p ? ParseProgress(p) : null,
        Attempt = TaskCenterText.Text(m, "attempt"),
        RetryOf = TaskCenterText.Text(m, "retry_of"),
        RetryOfIsNull = TaskCenterText.IsNull(m, "retry_of"),
        CreatedAt = TaskCenterText.Text(m, "created_at"),
        UpdatedAt = TaskCenterText.Text(m, "updated_at"),
        TaskDigest = TaskCenterText.Text(m, "task_digest"),
    };

    private static TaskCenterIssueView ParseIssue(JsonElement i) => new()
    {
        Code = TaskCenterText.Text(i, "code"),
        Path = TaskCenterText.Text(i, "path"),
        Message = TaskCenterText.Text(i, "message"),
        Fix = TaskCenterText.Text(i, "fix"),
    };

    private static TaskCenterOperationView ParseOperation(JsonElement m) => new()
    {
        Schema = TaskCenterText.Text(m, "schema"),
        Action = TaskCenterText.Text(m, "action"),
        Ok = TaskCenterText.Text(m, "ok"),
        OkValue = TaskCenterText.Truth(m, "ok"),
        Changed = TaskCenterText.Text(m, "changed"),
        Already = TaskCenterText.Text(m, "already"),
        Cancelled = TaskCenterText.Text(m, "cancelled"),
        Refused = TaskCenterText.Text(m, "refused"),
        Reason = TaskCenterText.Text(m, "reason"),
        ReceiptDigest = TaskCenterText.Text(m, "receipt_digest"),
        Task = TaskCenterText.Object(m, "task") is { } t ? ParseTask(t) : null,
    };

    private static TaskCenterListView ParseListing(JsonElement r) => new()
    {
        Total = TaskCenterText.Text(r, "total"),
        Count = TaskCenterText.Text(r, "count"),
        InvalidCount = TaskCenterText.ArrayCount(r, "invalid"),
        ListDigest = TaskCenterText.Text(r, "list_digest"),
        Tasks = TaskCenterText.ArrayItems(r, "tasks").Select(ParseSummary).ToList(),
        Invalid = TaskCenterText.ArrayItems(r, "invalid").Select(ParseIssue).ToList(),
    };

    private static TaskCenterLogsView ParseLogs(JsonElement r) => new()
    {
        Schema = TaskCenterText.Text(r, "schema"),
        TaskId = TaskCenterText.Text(r, "task_id"),
        Status = TaskCenterText.Text(r, "status"),
        Level = TaskCenterText.Text(r, "level"),
        Total = TaskCenterText.Text(r, "total"),
        Count = TaskCenterText.Text(r, "count"),
        Truncated = TaskCenterText.Text(r, "truncated"),
        TaskDigest = TaskCenterText.Text(r, "task_digest"),
        LogDigest = TaskCenterText.Text(r, "log_digest"),
        Logs = TaskCenterText.ArrayItems(r, "logs").Select(ParseLog).ToList(),
    };

    private static TaskCenterVerifyArtifactView ParseVerifyArtifact(JsonElement a) => new()
    {
        Path = TaskCenterText.Text(a, "path"),
        Digest = TaskCenterText.Text(a, "digest"),
        Exists = TaskCenterText.Text(a, "exists"),
        ActualDigest = TaskCenterText.Text(a, "actual_digest"),
        Ok = TaskCenterText.Text(a, "ok"),
    };

    private static TaskCenterVerifyView ParseVerify(JsonElement r) => new()
    {
        Schema = TaskCenterText.Text(r, "schema"),
        TaskId = TaskCenterText.Text(r, "task_id"),
        Ok = TaskCenterText.Text(r, "ok"),
        OkValue = TaskCenterText.Truth(r, "ok"),
        TaskDigest = TaskCenterText.Text(r, "task_digest"),
        RecomputedTaskDigest = TaskCenterText.Text(r, "recomputed_task_digest"),
        EventsChecked = TaskCenterText.Text(r, "events_checked"),
        EventsOk = TaskCenterText.Text(r, "events_ok"),
        VerifyDigest = TaskCenterText.Text(r, "verify_digest"),
        Artifacts = TaskCenterText.ArrayItems(r, "artifacts").Select(ParseVerifyArtifact).ToList(),
        Issues = TaskCenterText.ArrayItems(r, "issues").Select(ParseIssue).ToList(),
    };
}
