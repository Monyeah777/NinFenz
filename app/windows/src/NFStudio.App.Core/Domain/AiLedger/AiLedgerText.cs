using System.Collections.Generic;

namespace NFStudio.App.Core.Domain.AiLedger;

/// <summary>A-02：AiLedgerPage 旧动态文案逐字搬运（RecordLine / history 行 / history 摘要 / append / trace / verify / export）。
/// 页面只保留静态错误前缀；所有数字/布尔/摘要文本由解析后的 typed view 拼接，不再读 JSON。</summary>
public static class AiLedgerText
{
    /// <summary>旧 RecordLine(record)；null 等价旧页 new 空记录（全字段标签仍输出）。</summary>
    public static string RecordLine(AiLedgerRecordView? r)
    {
        r ??= new AiLedgerRecordView();
        return "#" + r.LedgerSeq + " " + r.Id + " · at=" + r.At +
            " · subject=" + r.Subject.Kind + ":" + r.Subject.Id + " (" + r.Subject.Path + ")" +
            " · before=" + r.Subject.DigestBefore + " → after=" + r.Subject.DigestAfter +
            " · provider=" + r.Provider.Id + "(" + r.Provider.Kind + ") card=" + r.Provider.CardId + "/" + r.Provider.CardDigest +
            " · model=" + r.Model + " · prompt_version=" + r.PromptVersion +
            " · context_manifest_id=" + r.ContextManifestId + " context_digest=" + r.ContextDigest +
            " · tokens=" + r.Usage.PromptTokens + "/" + r.Usage.CompletionTokens + "/" + r.Usage.TotalTokens +
            " cost=" + r.Usage.Cost + " " + r.Usage.Unit + " src=" + r.Usage.Source +
            " · output_digest=" + r.OutputDigest + " · task_id=" + r.TaskId + " task_digest=" + r.TaskDigest +
            " · candidate_id=" + r.CandidateId + " action_ids=" + r.ActionIds +
            " · accepted_by=" + r.Acceptance.AcceptedBy + " accepted_at=" + r.Acceptance.AcceptedAt + " acceptance_digest=" + r.Acceptance.AcceptanceDigest +
            " · source=" + r.Source.Kind + ":" + r.Source.Id + " " + r.Source.Path +
            " · record_digest=" + r.RecordDigest;
    }

    /// <summary>旧 HistoryList.Items.Add(...) 的单行文本。</summary>
    public static string HistoryRow(AiLedgerRecordView o) =>
        "#" + o.LedgerSeq + " · " + o.Id + " · " + o.At + " · " +
        o.Subject.Kind + ":" + o.Subject.Id + " · " + o.Provider.Id + "/" + o.Model +
        " · accepted_by=" + o.Acceptance.AcceptedBy + " · " + o.RecordDigest;

    /// <summary>旧 OnHistory 的 HistoryText.Text。</summary>
    public static string History(AiLedgerHistoryView c) =>
        "史料 " + c.Count + "/" + c.Total + " 条 · ledger_digest=" + c.LedgerDigest +
        " · head_digest=" + c.HeadDigest + " · list_digest=" + c.ListDigest +
        " · filters=" + c.Selection;

    /// <summary>旧 OnAppend 的 AppendResultText.Text（含换行的 record 行）。</summary>
    public static string Append(AiLedgerAppendView c)
    {
        var head = c.AddedTruth || c.AlreadyTruth
            ? (c.AlreadyTruth ? "同来源同内容已有史料（幂等 already=true）" : "已追加史料记录")
            : "史料回执";
        return head + "：record_id=" + c.RecordId + " · seq=" + c.Seq + " · count=" + c.Count +
            " · ledger_digest=" + c.LedgerDigest + " · head_digest=" + c.HeadDigest +
            " · append_digest=" + c.AppendDigest + "\n" + RecordLine(c.Record);
    }

    /// <summary>旧 OnTrace 的 TraceText.Text（每项 9 行：摘要 + subject_live/task/context/provider/candidate/action/acceptance + record）。</summary>
    public static string Trace(AiLedgerTraceView c)
    {
        var lines = new List<string>
        {
            "追源 " + c.Count + " 条 · ledger_digest=" + c.LedgerDigest + " · head_digest=" + c.HeadDigest + " · trace_digest=" + c.TraceDigest,
        };
        foreach (var it in c.Items) AppendTraceItem(lines, it);
        return string.Join("\n", lines);
    }

    private static void AppendTraceItem(List<string> lines, AiLedgerTraceItemView it)
    {
        lines.Add("记录 " + it.RecordId + " · ledger seq=" + it.Ledger.Seq + " verified=" + it.Ledger.Verified + " entry_digest=" + it.Ledger.EntryDigest +
            " · trace_digest=" + it.TraceDigest);
        lines.Add("  subject_live: exists=" + it.SubjectLive.Exists + " path=" + it.SubjectLive.Path + " digest=" + it.SubjectLive.Digest + " matches_recorded_after=" + it.SubjectLive.MatchesDigestAfter);
        lines.Add("  task: status=" + it.Task.Status + " task_id=" + it.Task.TaskId + " task_digest=" + it.Task.TaskDigest + " actual=" + it.Task.ActualDigest + " path=" + it.Task.Path);
        lines.Add("  context: status=" + it.Context.Status + " manifest_id=" + it.Context.ContextManifestId + " call_id=" + it.Context.CallId +
            " context_digest=" + it.Context.ContextDigest + " digest_matches=" + it.Context.DigestMatches +
            " manifest_path=" + it.Context.ManifestPath + " manifest_digest=" + it.Context.ManifestDigest + " · proof=" + it.Context.Proof);
        lines.Add("  provider: status=" + it.Provider.Status + " provider_id=" + it.Provider.ProviderId + " kind=" + it.Provider.Kind +
            " card_id=" + it.Provider.CardId + " card_digest=" + it.Provider.CardDigest + " actual=" + it.Provider.ActualDigest + " path=" + it.Provider.Path);
        lines.Add("  candidate: " + it.CandidateRaw);
        lines.Add("  action: " + it.ActionRaw);
        lines.Add("  acceptance: " + it.AcceptanceRaw);
        if (it.Record is not null) lines.Add("  record: " + RecordLine(it.Record));
    }

    /// <summary>旧 OnVerify 的 issues 行。</summary>
    public static string IssueLine(AiLedgerIssueView it) =>
        "[ISSUE] " + it.Code + " @ " + it.Path + ": " + it.Message + " · fix: " + it.Fix;

    /// <summary>旧 OnVerify 的 VerifyText.Text（ok=false 时逐条 issues）。</summary>
    public static string Verify(AiLedgerVerifyView c)
    {
        var lines = new List<string>
        {
            "账本复核 ok=" + c.Ok + " · count=" + c.Count +
            " · ledger_digest=" + c.LedgerDigest + " · recomputed_ledger_digest=" + c.RecomputedLedgerDigest +
            " · head_digest=" + c.HeadDigest + " · recomputed_head_digest=" + c.RecomputedHeadDigest +
            " · verify_digest=" + c.VerifyDigest,
        };
        foreach (var it in c.Issues) lines.Add(IssueLine(it));
        return string.Join("\n", lines);
    }

    /// <summary>旧 OnExport 的 ExportText.Text。</summary>
    public static string Export(AiLedgerExportView c) =>
        "已导出史料 " + c.Count + " 条 · format=" + c.Format +
        " · file=" + c.File + " · manifest=" + c.ManifestFile +
        " · file_sha256=" + c.FileSha256 + " · export_digest=" + c.ExportDigest +
        " · manifest_digest=" + c.ManifestDigest + " · ledger_digest=" + c.LedgerDigest +
        " · head_digest=" + c.HeadDigest + " · filters=" + c.Filters +
        " · record_digests=" + c.RecordDigests;
}
