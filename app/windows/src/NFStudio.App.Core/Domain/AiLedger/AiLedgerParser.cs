using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.AiLedger;

/// <summary>A-02：AiLedgerPage 的 typed 解析唯一入口。CoreResponse → view；结果不是 JSON object/缺 result 时
/// 返回全默认 view（所有字段空串/空列表，等价旧页 c?[...] 全为 null 的 S 语义），不伪造成功或内容。</summary>
public static class AiLedgerParser
{
    public static AiLedgerHistoryView History(CoreResponse response)
    {
        var c = AiLedgerJson.Root(response);
        var records = new List<AiLedgerRecordView>();
        foreach (var item in AiLedgerJson.ObjectItems(c, "records")) records.Add(ParseRecord(item));
        return new AiLedgerHistoryView
        {
            Count = AiLedgerJson.Read(c, "count"),
            Total = AiLedgerJson.Read(c, "total"),
            LedgerDigest = AiLedgerJson.Read(c, "ledger_digest"),
            HeadDigest = AiLedgerJson.Read(c, "head_digest"),
            ListDigest = AiLedgerJson.Read(c, "list_digest"),
            Selection = AiLedgerJson.CompactOr(c, "selection", "{}"),
            Records = records,
        };
    }

    public static AiLedgerAppendView Append(CoreResponse response)
    {
        var c = AiLedgerJson.Root(response);
        var rec = AiLedgerJson.Object(c, "record");
        return new AiLedgerAppendView
        {
            AddedTruth = AiLedgerJson.Truth(c, "added"),
            AlreadyTruth = AiLedgerJson.Truth(c, "already"),
            RecordId = AiLedgerJson.Read(c, "record_id"),
            Seq = AiLedgerJson.Read(c, "seq"),
            Count = AiLedgerJson.Read(c, "count"),
            LedgerDigest = AiLedgerJson.Read(c, "ledger_digest"),
            HeadDigest = AiLedgerJson.Read(c, "head_digest"),
            AppendDigest = AiLedgerJson.Read(c, "append_digest"),
            Record = rec is null ? new AiLedgerRecordView() : ParseRecord(rec),
        };
    }

    public static AiLedgerTraceView Trace(CoreResponse response)
    {
        var c = AiLedgerJson.Root(response);
        var items = new List<AiLedgerTraceItemView>();
        foreach (var item in AiLedgerJson.ObjectItems(c, "items")) items.Add(ParseTraceItem(item));
        return new AiLedgerTraceView
        {
            Count = AiLedgerJson.Read(c, "count"),
            LedgerDigest = AiLedgerJson.Read(c, "ledger_digest"),
            HeadDigest = AiLedgerJson.Read(c, "head_digest"),
            TraceDigest = AiLedgerJson.Read(c, "trace_digest"),
            Items = items,
        };
    }

    public static AiLedgerVerifyView Verify(CoreResponse response)
    {
        var c = AiLedgerJson.Root(response);
        var issues = new List<AiLedgerIssueView>();
        foreach (var item in AiLedgerJson.ObjectItems(c, "issues"))
        {
            issues.Add(new AiLedgerIssueView
            {
                Code = AiLedgerJson.Read(item, "code"),
                Path = AiLedgerJson.Read(item, "path"),
                Message = AiLedgerJson.Read(item, "message"),
                Fix = AiLedgerJson.Read(item, "fix"),
            });
        }
        return new AiLedgerVerifyView
        {
            Ok = AiLedgerJson.Read(c, "ok"),
            Count = AiLedgerJson.Read(c, "count"),
            LedgerDigest = AiLedgerJson.Read(c, "ledger_digest"),
            RecomputedLedgerDigest = AiLedgerJson.Read(c, "recomputed_ledger_digest"),
            HeadDigest = AiLedgerJson.Read(c, "head_digest"),
            RecomputedHeadDigest = AiLedgerJson.Read(c, "recomputed_head_digest"),
            VerifyDigest = AiLedgerJson.Read(c, "verify_digest"),
            Issues = issues,
        };
    }

    public static AiLedgerExportView Export(CoreResponse response)
    {
        var c = AiLedgerJson.Root(response);
        return new AiLedgerExportView
        {
            Count = AiLedgerJson.Read(c, "count"),
            Format = AiLedgerJson.Read(c, "format"),
            File = AiLedgerJson.Read(c, "file"),
            ManifestFile = AiLedgerJson.Read(c, "manifest_file"),
            FileSha256 = AiLedgerJson.Read(c, "file_sha256"),
            ExportDigest = AiLedgerJson.Read(c, "export_digest"),
            ManifestDigest = AiLedgerJson.Read(c, "manifest_digest"),
            LedgerDigest = AiLedgerJson.Read(c, "ledger_digest"),
            HeadDigest = AiLedgerJson.Read(c, "head_digest"),
            Filters = AiLedgerJson.CompactOr(c, "filters", "{}"),
            RecordDigests = AiLedgerJson.CompactOr(c, "record_digests", "[]"),
        };
    }

    private static AiLedgerRecordView ParseRecord(JsonElement? o)
    {
        return new AiLedgerRecordView
        {
            LedgerSeq = AiLedgerJson.Read(o, "ledger_seq"),
            Id = AiLedgerJson.Read(o, "id"),
            At = AiLedgerJson.Read(o, "at"),
            Subject = ParseSubject(AiLedgerJson.Object(o, "subject")),
            Provider = ParseProviderRef(AiLedgerJson.Object(o, "provider")),
            Model = AiLedgerJson.Read(o, "model"),
            PromptVersion = AiLedgerJson.Read(o, "prompt_version"),
            ContextManifestId = AiLedgerJson.Read(o, "context_manifest_id"),
            ContextDigest = AiLedgerJson.Read(o, "context_digest"),
            Usage = ParseUsage(AiLedgerJson.Object(o, "usage")),
            OutputDigest = AiLedgerJson.Read(o, "output_digest"),
            TaskId = AiLedgerJson.Read(o, "task_id"),
            TaskDigest = AiLedgerJson.Read(o, "task_digest"),
            CandidateId = AiLedgerJson.Read(o, "candidate_id"),
            ActionIds = AiLedgerJson.ArrayText(o, "action_ids"),
            Acceptance = ParseAcceptance(AiLedgerJson.Object(o, "acceptance")),
            Source = ParseSource(AiLedgerJson.Object(o, "source")),
            RecordDigest = AiLedgerJson.Read(o, "record_digest"),
        };
    }

    private static AiLedgerSubjectView ParseSubject(JsonElement? o) => new()
    {
        Kind = AiLedgerJson.Read(o, "kind"),
        Id = AiLedgerJson.Read(o, "id"),
        Path = AiLedgerJson.Read(o, "path"),
        DigestBefore = AiLedgerJson.Read(o, "digest_before"),
        DigestAfter = AiLedgerJson.Read(o, "digest_after"),
    };

    private static AiLedgerProviderRefView ParseProviderRef(JsonElement? o) => new()
    {
        Id = AiLedgerJson.Read(o, "id"),
        Kind = AiLedgerJson.Read(o, "kind"),
        CardId = AiLedgerJson.Read(o, "card_id"),
        CardDigest = AiLedgerJson.Read(o, "card_digest"),
    };

    private static AiLedgerUsageView ParseUsage(JsonElement? o) => new()
    {
        PromptTokens = AiLedgerJson.Read(o, "prompt_tokens"),
        CompletionTokens = AiLedgerJson.Read(o, "completion_tokens"),
        TotalTokens = AiLedgerJson.Read(o, "total_tokens"),
        Cost = AiLedgerJson.Read(o, "cost"),
        Unit = AiLedgerJson.Read(o, "unit"),
        Source = AiLedgerJson.Read(o, "source"),
    };

    private static AiLedgerAcceptanceView ParseAcceptance(JsonElement? o) => new()
    {
        AcceptedBy = AiLedgerJson.Read(o, "accepted_by"),
        AcceptedAt = AiLedgerJson.Read(o, "accepted_at"),
        AcceptanceDigest = AiLedgerJson.Read(o, "acceptance_digest"),
    };

    private static AiLedgerSourceView ParseSource(JsonElement? o) => new()
    {
        Kind = AiLedgerJson.Read(o, "kind"),
        Id = AiLedgerJson.Read(o, "id"),
        Path = AiLedgerJson.Read(o, "path"),
    };

    private static AiLedgerTraceItemView ParseTraceItem(JsonElement? it) => new()
    {
        RecordId = AiLedgerJson.Read(it, "record_id"),
        TraceDigest = AiLedgerJson.Read(it, "trace_digest"),
        Ledger = ParseLedger(AiLedgerJson.Object(it, "ledger")),
        SubjectLive = ParseSubjectLive(AiLedgerJson.Object(it, "subject_live")),
        Task = ParseTask(AiLedgerJson.Object(it, "task")),
        Context = ParseContext(AiLedgerJson.Object(it, "context")),
        Provider = ParseProviderCard(AiLedgerJson.Object(it, "provider")),
        CandidateRaw = AiLedgerJson.CompactOr(it, "candidate", "-"),
        ActionRaw = AiLedgerJson.CompactOr(it, "action", "-"),
        AcceptanceRaw = AiLedgerJson.CompactOr(it, "acceptance", "-"),
        Record = AiLedgerJson.Object(it, "record") is { } record ? ParseRecord(record) : null,
    };

    private static AiLedgerLedgerView ParseLedger(JsonElement? o) => new()
    {
        Seq = AiLedgerJson.Read(o, "seq"),
        Verified = AiLedgerJson.Read(o, "verified"),
        EntryDigest = AiLedgerJson.Read(o, "entry_digest"),
    };

    private static AiLedgerSubjectLiveView ParseSubjectLive(JsonElement? o) => new()
    {
        Exists = AiLedgerJson.Read(o, "exists"),
        Path = AiLedgerJson.Read(o, "path"),
        Digest = AiLedgerJson.Read(o, "digest"),
        MatchesDigestAfter = AiLedgerJson.Read(o, "matches_digest_after"),
    };

    private static AiLedgerTaskView ParseTask(JsonElement? o) => new()
    {
        Status = AiLedgerJson.Read(o, "status"),
        TaskId = AiLedgerJson.Read(o, "task_id"),
        TaskDigest = AiLedgerJson.Read(o, "task_digest"),
        ActualDigest = AiLedgerJson.Read(o, "actual_digest"),
        Path = AiLedgerJson.Read(o, "path"),
    };

    private static AiLedgerContextView ParseContext(JsonElement? o) => new()
    {
        Status = AiLedgerJson.Read(o, "status"),
        ContextManifestId = AiLedgerJson.Read(o, "context_manifest_id"),
        CallId = AiLedgerJson.Read(o, "call_id"),
        ContextDigest = AiLedgerJson.Read(o, "context_digest"),
        DigestMatches = AiLedgerJson.Read(o, "digest_matches"),
        ManifestPath = AiLedgerJson.Read(o, "manifest_path"),
        ManifestDigest = AiLedgerJson.Read(o, "manifest_digest"),
        Proof = AiLedgerJson.Read(o, "proof"),
    };

    private static AiLedgerProviderCardView ParseProviderCard(JsonElement? o) => new()
    {
        Status = AiLedgerJson.Read(o, "status"),
        ProviderId = AiLedgerJson.Read(o, "provider_id"),
        Kind = AiLedgerJson.Read(o, "kind"),
        CardId = AiLedgerJson.Read(o, "card_id"),
        CardDigest = AiLedgerJson.Read(o, "card_digest"),
        ActualDigest = AiLedgerJson.Read(o, "actual_digest"),
        Path = AiLedgerJson.Read(o, "path"),
    };
}
