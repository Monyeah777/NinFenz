using System.Collections.Generic;

namespace NFStudio.App.Core.Domain.Candidates;

/// <summary>A-02：CandidatesPage 读/展示路径的 typed view。展示字段保留旧 PageUi.S 的字符串形态；
/// 结构性字段（可空对象、列表、Truth 布尔、after 是否为空）承载页面的分支控制。</summary>
public sealed record CandidateIssue(string RuleId, string Severity, string Code, string Path, string Message, string Fix);

public sealed record CandidateValidation(string Valid, string TaskChecked, string TaskId, string TaskDigest,
    int IssuesCount, int ChecksCount, IReadOnlyList<CandidateIssue> Issues);

public sealed record CandidateDecision(string Action, string By, string At, string Reason);

public sealed record CandidateHistoryEntry(string Revision, string Status, string OutputDigest,
    string ArchivedAt, string ArchivedBy, string Reason);

public sealed record CandidateDiffLine(string Op, string Text);

public sealed record CandidateDiffHunk(string AStart, string ACount, string BStart, string BCount,
    IReadOnlyList<CandidateDiffLine> Lines);

public sealed record CandidateDiffStats(string Added, string Removed, string Equal);

public sealed record CandidateDiff(string Algorithm, string Exact, string Changed,
    string BeforeDigest, string AfterDigest, CandidateDiffStats? Stats, IReadOnlyList<CandidateDiffHunk> Hunks);

public sealed record CandidateAcceptance(string AcceptanceId, string AcceptanceDigest, string AppliedDigest);

public sealed record CandidateTarget(string Path, string BaselineDigest, string BaselineBytes);

public sealed record CandidateOrigin(string Actor, string Provider, string ModelJson,
    string ContextDigest, string Session, string InputRefsJson);

public sealed record CandidateItem(
    string CandidateId, string BatchId, string Label, string Status, string Revision,
    string OutputDigest, string AfterDigest, string AppliedDigest, string ItemDigest,
    string AcceptanceId, string AcceptanceDigest, string AcceptedAt, string AcceptedBy,
    string TargetPath, string Provider, string ModelName,
    CandidateValidation? Validation, CandidateDecision? Decision,
    IReadOnlyList<CandidateHistoryEntry> History, int HistoryCount, CandidateDiff? Diff);

public sealed record CandidateBatch(string BatchId, string Status, string BatchDigest,
    CandidateTarget? Target, CandidateOrigin? Origin, IReadOnlyList<CandidateItem> Items, string? FirstItemId);

public sealed record CandidateSubmitView(string BatchId, string BatchDigest, string CandidateIdsJson,
    string Already, string Changed, string ReceiptDigest, CandidateBatch? Batch);

public sealed record CandidateListItem(string CandidateId, string Status, string Revision,
    string BatchId, string TargetPath, string Provider, string ModelName, string Label);

public sealed record CandidateInvalid(string Path, string Code, string Message);

public sealed record CandidateListView(string Count, string ListDigest, string Root,
    IReadOnlyList<CandidateListItem> Candidates, IReadOnlyList<CandidateInvalid> Invalid);

public sealed record CandidateShowView(string Kind, string Valid, bool ValidTruth,
    IReadOnlyList<CandidateIssue> Issues, string BatchId, string BatchDigest, CandidateItem? Candidate,
    CandidateDiff? Diff, IReadOnlyList<CandidateHistoryEntry> History, CandidateAcceptance? Acceptance,
    string AcceptanceValid, CandidateTarget? Target, string CurrentTargetDigest,
    CandidateBatch? Batch, string ShowDigest);

public sealed record CandidateDiffView(string CandidateId, string TargetPath, string Status, string Revision,
    string Changed, string Stale, bool StaleTruth, string BaselineDigest, string AfterDigest,
    string CurrentTargetDigest, string Before, bool HasAfter, string After, string DiffDigest, CandidateDiff? Diff);

public sealed record CandidateVerifyItem(string CandidateId, string Status, string Valid,
    string ItemDigestMatch, string TargetMatchesBaseline, string TargetMatchesApplied, string AcceptanceOk);

public sealed record CandidateVerifyBatch(string BatchId, string Valid, string BatchDigestMatch,
    string Path, IReadOnlyList<CandidateVerifyItem> Items);

public sealed record CandidateVerifyView(string Ok, string Checked, string VerifyDigest,
    IReadOnlyList<CandidateVerifyBatch> Batches, IReadOnlyList<CandidateIssue> Issues);

public sealed record CandidateAcceptView(string Ok, bool OkTruth, IReadOnlyList<CandidateIssue> Issues,
    CandidateItem? Candidate, string AcceptanceId, string AcceptanceDigest, string AcceptancePath,
    string AppliedDigest, string Already, string Changed, string ReceiptDigest, CandidateDiff? Diff,
    string CandidateId, CandidateTarget? Target, string Status, string Applied, string BatchDigest);

public sealed record CandidateRejectView(CandidateItem? Candidate, string CandidateId, string Status,
    string Already, string Changed, string ReceiptDigest);

public sealed record CandidateReviseView(CandidateItem? Candidate, CandidateDiff? Diff, string CandidateId,
    string Status, string Revision, string HistoryCount, string Already, string Changed, string ReceiptDigest);

public sealed record CandidateDiscardView(string BatchId, string DiscardedIdsJson, string KeptIdsJson,
    string AcceptedIdsJson, string Already, string Changed, string BatchDigest);
