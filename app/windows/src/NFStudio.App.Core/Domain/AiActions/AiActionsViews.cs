namespace NFStudio.App.Core.Domain.AiActions;

/// <summary>A-02：AiActionsPage 读/展示路径的 typed view（只承载核心返回值，不复制动作白名单/digest 规则）。
/// 文本字段保留旧 PageUi.S 的取值形态：缺键/null 为空串，字符串取原文，其它 JSON 值取紧凑文本。</summary>
public sealed record AiActionIssue
{
    public string Code { get; init; } = "";
    public string Path { get; init; } = "";
    public string Message { get; init; } = "";
    public string Fix { get; init; } = "";
}

public sealed record AiActionTarget
{
    public string Path { get; init; } = "";
}

public sealed record AiActionActor
{
    public string Agent { get; init; } = "";
    public string Model { get; init; } = "";
}

public sealed record AiActionDiffStats
{
    public string Added { get; init; } = "";
    public string Removed { get; init; } = "";
    public string Equal { get; init; } = "";
}

public sealed record AiActionDiffLine
{
    public string Op { get; init; } = "";
    public string Text { get; init; } = "";
}

public sealed record AiActionDiffHunk
{
    public string AStart { get; init; } = "";
    public string ACount { get; init; } = "";
    public string BStart { get; init; } = "";
    public string BCount { get; init; } = "";
    public IReadOnlyList<AiActionDiffLine> Lines { get; init; } = Array.Empty<AiActionDiffLine>();
}

/// <summary>preview.diff：Stats 只在 stats 为对象时存在；Hunks 只含对象条目。</summary>
public sealed record AiActionDiff
{
    public string Algorithm { get; init; } = "";
    public string Exact { get; init; } = "";
    public string Changed { get; init; } = "";
    public string BeforeDigest { get; init; } = "";
    public string AfterDigest { get; init; } = "";
    public AiActionDiffStats? Stats { get; init; }
    public IReadOnlyList<AiActionDiffHunk> Hunks { get; init; } = Array.Empty<AiActionDiffHunk>();
}

public sealed record AiActionAffected
{
    public string Kind { get; init; } = "";
    public string Id { get; init; } = "";
    public string Op { get; init; } = "";
    public string Path { get; init; } = "";
    public string BeforeDigest { get; init; } = "";
    public string AfterDigest { get; init; } = "";
}

public sealed record AiActionEvent
{
    public string Seq { get; init; } = "";
    public string Event { get; init; } = "";
    public string At { get; init; } = "";
    public string By { get; init; } = "";
}

public sealed record AiActionQueryHit
{
    public string Kind { get; init; } = "";
    public string Id { get; init; } = "";
    public string Path { get; init; } = "";
    public string Excerpt { get; init; } = "";
}

/// <summary>action.result：query 面（query/total/count/truncated/hits）与 validate 面（valid/summary/issues）共用。</summary>
public sealed record AiActionResult
{
    public string Query { get; init; } = "";
    public string Total { get; init; } = "";
    public string Count { get; init; } = "";
    public string Truncated { get; init; } = "";
    public IReadOnlyList<AiActionQueryHit> Hits { get; init; } = Array.Empty<AiActionQueryHit>();
    public string Valid { get; init; } = "";
    public string SummaryRaw { get; init; } = "{}";
    public IReadOnlyList<AiActionIssue> Issues { get; init; } = Array.Empty<AiActionIssue>();
}

public sealed record AiActionPreview
{
    public string BeforeDigest { get; init; } = "";
    public string AfterDigest { get; init; } = "";
    public string Summary { get; init; } = "";
    public AiActionDiff? Diff { get; init; }
    public IReadOnlyList<AiActionAffected> Affected { get; init; } = Array.Empty<AiActionAffected>();
}

/// <summary>show/preview/apply/undo/redo/reject 共用的动作投影。HasActionId/HasSessionId 复刻旧 r[key] is not null。</summary>
public sealed record AiActionView
{
    public string ActionId { get; init; } = "";
    public bool HasActionId { get; init; }
    public string Kind { get; init; } = "";
    public string Status { get; init; } = "";
    public string Journaled { get; init; } = "";
    public string ReadOnlyText { get; init; } = "";
    public bool ReadOnly { get; init; }
    public string SessionId { get; init; } = "";
    public bool HasSessionId { get; init; }
    public string Seq { get; init; } = "";
    public AiActionTarget? Target { get; init; }
    public AiActionActor? Actor { get; init; }
    public string By { get; init; } = "";
    public AiActionPreview? Preview { get; init; }
    public string ResultDigest { get; init; } = "";
    public AiActionResult? Result { get; init; }
    public string RedoCount { get; init; } = "";
    public string Already { get; init; } = "";
    public IReadOnlyList<AiActionEvent> Events { get; init; } = Array.Empty<AiActionEvent>();
    public string RejectionReason { get; init; } = "";
}

public sealed record AiActionKind
{
    public string Kind { get; init; } = "";
    public bool Mutating { get; init; }
    public string RequiredArgsRaw { get; init; } = "[]";
    public string OptionalArgsRaw { get; init; } = "[]";
    public string Description { get; init; } = "";
}

public sealed record AiActionKindsView
{
    public string Count { get; init; } = "";
    public string KindsDigest { get; init; } = "";
    public IReadOnlyList<AiActionKind> Kinds { get; init; } = Array.Empty<AiActionKind>();
}

public sealed record AiActionSessionInvalid
{
    public string Path { get; init; } = "";
    public string Code { get; init; } = "";
    public string Message { get; init; } = "";
    public string Fix { get; init; } = "";
}

public sealed record AiActionSessionSummary
{
    public string SessionId { get; init; } = "";
    public string EntryCount { get; init; } = "";
    public string ActionCount { get; init; } = "";
    public string Previewed { get; init; } = "";
    public string Applied { get; init; } = "";
    public string Undone { get; init; } = "";
    public string Rejected { get; init; } = "";
    public string UpdatedAt { get; init; } = "";
}

/// <summary>sessions：InvalidCount 是旧 invalid 强制当数组时的 Count（含非对象项），Invalid 只含对象条目。</summary>
public sealed record AiActionSessionsView
{
    public string Count { get; init; } = "";
    public int InvalidCount { get; init; }
    public string SessionsDigest { get; init; } = "";
    public IReadOnlyList<AiActionSessionSummary> Sessions { get; init; } = Array.Empty<AiActionSessionSummary>();
    public IReadOnlyList<AiActionSessionInvalid> Invalid { get; init; } = Array.Empty<AiActionSessionInvalid>();
}

public sealed record AiActionJournalEntry
{
    public string Seq { get; init; } = "";
    public string Event { get; init; } = "";
    public string ActionId { get; init; } = "";
    public string At { get; init; } = "";
    public string By { get; init; } = "";
    public string PrevDigest { get; init; } = "";
    public string EntryDigest { get; init; } = "";
}

/// <summary>journal：EntryCount 是旧 entries 强制当数组时的 Count（含非对象项），Entries 只含对象条目。</summary>
public sealed record AiActionJournalView
{
    public string SessionId { get; init; } = "";
    public int EntryCount { get; init; }
    public string HeadDigest { get; init; } = "";
    public string JournalDigest { get; init; } = "";
    public IReadOnlyList<AiActionJournalEntry> Entries { get; init; } = Array.Empty<AiActionJournalEntry>();
}

public sealed record AiActionReplayStep
{
    public string Seq { get; init; } = "";
    public string Event { get; init; } = "";
    public string ActionId { get; init; } = "";
    public string TargetPath { get; init; } = "";
    public string StateDigest { get; init; } = "";
}

public sealed record AiActionReplayState
{
    public string Path { get; init; } = "";
    public string ReplayedDigest { get; init; } = "";
    public string LiveDigest { get; init; } = "";
    public string MatchesLive { get; init; } = "";
    public string MatchesJournal { get; init; } = "";
}

public sealed record AiActionReplayView
{
    public string SessionId { get; init; } = "";
    public string ToSeq { get; init; } = "";
    public string TotalSeq { get; init; } = "";
    public string Ok { get; init; } = "";
    public string ReplayDigest { get; init; } = "";
    public IReadOnlyList<AiActionReplayStep> Steps { get; init; } = Array.Empty<AiActionReplayStep>();
    public IReadOnlyList<AiActionReplayState> States { get; init; } = Array.Empty<AiActionReplayState>();
    public IReadOnlyList<AiActionIssue> Issues { get; init; } = Array.Empty<AiActionIssue>();
}

public sealed record AiActionVerifyView
{
    public string Ok { get; init; } = "";
    public string CheckedSessions { get; init; } = "";
    public string CheckedEntries { get; init; } = "";
    public string VerifyDigest { get; init; } = "";
    public IReadOnlyList<AiActionIssue> Issues { get; init; } = Array.Empty<AiActionIssue>();
}

public sealed record AiActionRestoredState
{
    public string Path { get; init; } = "";
    public string Digest { get; init; } = "";
}

/// <summary>session-undo：UndoneActionIdsRaw 是旧 (undone_action_ids)?.ToJsonString() ?? "[]" 的文本。</summary>
public sealed record AiActionSessionUndoView
{
    public string SessionId { get; init; } = "";
    public string ToSeq { get; init; } = "";
    public string Changed { get; init; } = "";
    public string Already { get; init; } = "";
    public string EntriesAppended { get; init; } = "";
    public string ReceiptDigest { get; init; } = "";
    public string UndoneActionIdsRaw { get; init; } = "[]";
    public IReadOnlyList<AiActionRestoredState> RestoredStates { get; init; } = Array.Empty<AiActionRestoredState>();
}
