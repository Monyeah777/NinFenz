namespace NFStudio.App.Core.Domain.TaskCenter;

/// <summary>A-02：TaskCenterPage 的 typed 读面（nf-task-center/1 · nf-task-center-operation/1 ·
/// nf-task-center-list/1 · nf-task-center-log/1 · nf-task-center-verify/1）。
/// 文本字段沿用旧 PageUi.S 语义（字符串原文；其它 JSON 值紧凑文本；缺键/null 为空），
/// 由 TaskCenterViewParser 在边界一次读定，页面不再接触 JSON 节点。</summary>
public sealed record TaskCenterProgressView
{
    public string Current { get; init; } = "";
    public string Total { get; init; } = "";
    public string Percent { get; init; } = "";
    public string Message { get; init; } = "";
}

/// <summary>任务 steps[] 项。</summary>
public sealed record TaskCenterStepView
{
    public string Index { get; init; } = "";
    public string Name { get; init; } = "";
    public string Status { get; init; } = "";
    public string Message { get; init; } = "";
    public string StartedAt { get; init; } = "";
    public string FinishedAt { get; init; } = "";
}

/// <summary>任务 error 对象（仅当 error 是对象时存在）。</summary>
public sealed record TaskCenterErrorView
{
    public string Code { get; init; } = "";
    public string Message { get; init; } = "";
    public string Fix { get; init; } = "";
    public string Step { get; init; } = "";
}

/// <summary>任务 artifacts[] 项。</summary>
public sealed record TaskCenterArtifactView
{
    public string Kind { get; init; } = "";
    public string Path { get; init; } = "";
    public string Digest { get; init; } = "";
    public string Bytes { get; init; } = "";
    public string Label { get; init; } = "";
    public string Step { get; init; } = "";
}

/// <summary>任务内嵌 logs[] 项 / logs 切片 logs[] 项（step 仅在切片行显示）。</summary>
public sealed record TaskCenterLogView
{
    public string Seq { get; init; } = "";
    public string At { get; init; } = "";
    public string Level { get; init; } = "";
    public string Message { get; init; } = "";
    public string Step { get; init; } = "";
}

/// <summary>nf-task-center/1（show 的 Result，也是 operation.task）。
/// RetryOfIsNull 复刻旧页 `node["retry_of"] is null` 的 '-' 展示分支；Progress / Error 在非对象时为 null；
/// Steps / Artifacts / Logs 与旧 `as 数组` 后逐项遍历一致：非数组为空，数组保留全部元素。</summary>
public sealed record TaskCenterTaskView
{
    public string Id { get; init; } = "";
    public string Kind { get; init; } = "";
    public string SubmittedVia { get; init; } = "";
    public string Status { get; init; } = "";
    public string Title { get; init; } = "";
    public string Attempt { get; init; } = "";
    public string RetryOf { get; init; } = "";
    public bool RetryOfIsNull { get; init; }
    public string TaskDigest { get; init; } = "";
    public string CreatedAt { get; init; } = "";
    public string UpdatedAt { get; init; } = "";
    public string CancelRequested { get; init; } = "";
    public TaskCenterProgressView? Progress { get; init; }
    public IReadOnlyList<TaskCenterStepView> Steps { get; init; } = Array.Empty<TaskCenterStepView>();
    public TaskCenterErrorView? Error { get; init; }
    public IReadOnlyList<TaskCenterArtifactView> Artifacts { get; init; } = Array.Empty<TaskCenterArtifactView>();
    public IReadOnlyList<TaskCenterLogView> Logs { get; init; } = Array.Empty<TaskCenterLogView>();
}

/// <summary>task-center-list 的 tasks[] 摘要项（旧列表行只读 id/kind/submitted_via/status/progress/attempt/retry_of/title）。</summary>
public sealed record TaskCenterSummaryView
{
    public string Id { get; init; } = "";
    public string Kind { get; init; } = "";
    public string Title { get; init; } = "";
    public string SubmittedVia { get; init; } = "";
    public string Status { get; init; } = "";
    public TaskCenterProgressView? Progress { get; init; }
    public string Attempt { get; init; } = "";
    public string RetryOf { get; init; } = "";
    public bool RetryOfIsNull { get; init; }
    public string CreatedAt { get; init; } = "";
    public string UpdatedAt { get; init; } = "";
    public string TaskDigest { get; init; } = "";
}

/// <summary>verify 的 issues[] / list 的 invalid[] 项（字段同名：code / path / message / fix）。</summary>
public sealed record TaskCenterIssueView
{
    public string Code { get; init; } = "";
    public string Path { get; init; } = "";
    public string Message { get; init; } = "";
    public string Fix { get; init; } = "";
}

/// <summary>task-center-list 的 nf-task-center-list/1。InvalidCount 是旧 `(invalid as 数组)?.Count ?? 0`（含非对象项）。</summary>
public sealed record TaskCenterListView
{
    public string Total { get; init; } = "";
    public string Count { get; init; } = "";
    public int InvalidCount { get; init; }
    public string ListDigest { get; init; } = "";
    public IReadOnlyList<TaskCenterSummaryView> Tasks { get; init; } = Array.Empty<TaskCenterSummaryView>();
    public IReadOnlyList<TaskCenterIssueView> Invalid { get; init; } = Array.Empty<TaskCenterIssueView>();
}

/// <summary>submit/run/cancel/retry 的 nf-task-center-operation/1。Ok / Changed / Already / Cancelled / Refused 按旧 S() 文本保存；
/// Task 仅在 task 是对象时存在（旧 `as 对象` 后判空）；OkValue 是旧 Truth() 分支语义。</summary>
public sealed record TaskCenterOperationView
{
    public string Schema { get; init; } = "";
    public string Action { get; init; } = "";
    public string Ok { get; init; } = "";
    public bool OkValue { get; init; }
    public string Changed { get; init; } = "";
    public string Already { get; init; } = "";
    public string Cancelled { get; init; } = "";
    public string Refused { get; init; } = "";
    public string Reason { get; init; } = "";
    public string ReceiptDigest { get; init; } = "";
    public TaskCenterTaskView? Task { get; init; }
}

/// <summary>task-center-logs 的 nf-task-center-log/1。</summary>
public sealed record TaskCenterLogsView
{
    public string Schema { get; init; } = "";
    public string TaskId { get; init; } = "";
    public string Status { get; init; } = "";
    public string Level { get; init; } = "";
    public string Total { get; init; } = "";
    public string Count { get; init; } = "";
    public string Truncated { get; init; } = "";
    public string TaskDigest { get; init; } = "";
    public string LogDigest { get; init; } = "";
    public IReadOnlyList<TaskCenterLogView> Logs { get; init; } = Array.Empty<TaskCenterLogView>();
}

/// <summary>verify 的 artifacts[] 报告项（exists/ok 按旧 S() 文本：true/false）。</summary>
public sealed record TaskCenterVerifyArtifactView
{
    public string Path { get; init; } = "";
    public string Digest { get; init; } = "";
    public string Exists { get; init; } = "";
    public string ActualDigest { get; init; } = "";
    public string Ok { get; init; } = "";
}

/// <summary>task-center-verify 的 nf-task-center-verify/1。Ok 按旧 S() 文本展示，OkValue 是旧 Truth() 分支（bool true 或字符串 true）。</summary>
public sealed record TaskCenterVerifyView
{
    public string Schema { get; init; } = "";
    public string TaskId { get; init; } = "";
    public string Ok { get; init; } = "";
    public bool OkValue { get; init; }
    public string TaskDigest { get; init; } = "";
    public string RecomputedTaskDigest { get; init; } = "";
    public string EventsChecked { get; init; } = "";
    public string EventsOk { get; init; } = "";
    public string VerifyDigest { get; init; } = "";
    public IReadOnlyList<TaskCenterVerifyArtifactView> Artifacts { get; init; } = Array.Empty<TaskCenterVerifyArtifactView>();
    public IReadOnlyList<TaskCenterIssueView> Issues { get; init; } = Array.Empty<TaskCenterIssueView>();
}