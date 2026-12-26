namespace NFStudio.App.Core.Domain.Rebuild;

/// <summary>A-02：RebuildPage 的旧展示/状态文案逐字搬运到 typed 边界（页面不再拼 JSON 文本）。
/// 所有行格式、空值空格、全角标点与旧页面一致。</summary>
public static class RebuildPageText
{
    public static string StateTag(string state) => state switch
    {
        "equal" => "[EQUAL]",
        "different" => "[DIFFERENT]",
        "missing" => "[MISSING]",
        "extra" => "[EXTRA]",
        _ => "[" + state.ToUpperInvariant() + "]",
    };

    public static string Pair(RebuildPairView pair) =>
        pair.IsObject ? pair.Digest + " (" + pair.Bytes + "B)" : "∅";

    public static string ReportVerdict(RebuildReportView r)
    {
        var verdict = r.Verdict;
        var meaning = verdict == "identical" ? CoreUxText.Get("UxCode_Rebuild_VerdictMeaningIdentical")
            : verdict == "different" ? CoreUxText.Get("UxCode_Rebuild_VerdictMeaningDifferent")
            : CoreUxText.Get("UxCode_Rebuild_VerdictMeaningBlocked");
        var s = r.Summary;
        return CoreUxText.Format("UxCode_Rebuild_ReportVerdictFormat",
            verdict, meaning, s.Total, s.Equal, s.Different, s.Missing, s.Extra, s.Slot, s.File, s.Output);
    }

    public static string ReportDigest(RebuildReportView r)
    {
        var rr = r.RunRef;
        var iso = r.Isolation;
        return CoreUxText.Format("UxCode_Rebuild_ReportDigestFormat",
            r.Id, r.ReportDigest, r.OrderId, rr.RunId, rr.Revision, rr.RunDir,
            r.BaselineManifestDigest, r.RebuildManifestDigest, iso.Temp, iso.TempRootCleaned, iso.OriginalUnchanged);
    }

    public static string EntryLine(RebuildEntryView e) =>
        StateTag(e.State) + " kind=" + e.Kind + " key=" + e.Key +
        " slot=" + e.Slot + " path=" + e.Path +
        " old=" + Pair(e.Old) + " → new=" + Pair(e.New);

    public static string Blockers(IReadOnlyList<RebuildBlockerView> blockers)
    {
        if (blockers.Count == 0) return "";
        var lines = new List<string>();
        foreach (var b in blockers)
            lines.Add("[" + b.Code + "] path=" + b.Path + " slot=" + b.Slot + " · " + b.Message + " · fix: " + b.Fix);
        return string.Join("\n", lines);
    }

    public static string EntryDetail(RebuildEntryView e)
    {
        var line = StateTag(e.State) + " kind=" + e.Kind + " key=" + e.Key + " slot=" + e.Slot + " path=" + e.Path +
            " relative_path=" + e.RelativePath + "\nold=" + Pair(e.Old) + " → new=" + Pair(e.New);
        if (e.FirstDiff is { } fd)
        {
            line += "\nfirst_diff: offset=" + fd.Offset + " line=" + fd.Line + " encoding=" + fd.Encoding + " truncated=" + fd.Truncated +
                "\n  old: " + fd.Old + "\n  new: " + fd.New;
        }
        else if (e.State == "equal")
        {
            line += CoreUxText.Get("UxCode_Rebuild_EntryEqualNoDiffNote");
        }
        return line;
    }

    public static string Listing(RebuildReportListView l)
    {
        var lines = new List<string>
        {
            CoreUxText.Format("UxCode_Rebuild_ListingHeaderFormat", l.Count, l.Root),
        };
        foreach (var r in l.Reports)
        {
            lines.Add(r.Id + " · verdict=" + r.Verdict + " · valid=" + r.Valid + " issues=" + r.IssuesCount +
                " · order=" + r.OrderId + " run=" + r.RunId + " · report_digest=" + r.ReportDigest + " · " + r.Path);
        }
        foreach (var r in l.Invalid)
            lines.Add("[INVALID] id=" + r.Id + " code=" + r.Code + " message=" + r.Message);
        return string.Join("\n", lines);
    }

    public static string Verification(RebuildVerifyView v)
    {
        var lines = new List<string>
        {
            "ok=" + v.Ok + " valid=" + v.Valid + " report_id=" + v.ReportId + " report_verdict=" + v.ReportVerdict,
            "digest_match=" + v.DigestMatch + " id_match=" + v.IdMatch + " schema_ok=" + v.SchemaOk +
                " summary_ok=" + v.SummaryOk + " verdict_ok=" + v.VerdictOk + " entries_checked=" + v.EntriesChecked +
                " evidence_checked=" + v.EvidenceChecked,
            "report_digest=" + v.ReportDigest + " computed_digest=" + v.ComputedDigest + " verify_digest=" + v.VerifyDigest,
        };
        foreach (var i in v.Issues)
            lines.Add(CoreUxText.Format("UxCode_Rebuild_IssueLineFormat", i.Code, i.Path, i.Message, i.Fix));
        return string.Join("\n", lines);
    }

    public static string VerifyStatus(string verdict) => verdict == "identical"
        ? CoreUxText.Get("UxCode_Rebuild_VerifyStatusIdentical")
        : verdict == "different" ? CoreUxText.Get("UxCode_Rebuild_VerifyStatusDifferent")
        : CoreUxText.Get("UxCode_Rebuild_VerifyStatusBlocked");

    public static string SavedStatus(RebuildSaveView s) =>
        CoreUxText.Format("UxCode_Rebuild_SavedStatusFormat", s.Path, s.Already, s.ReportDigest);
}
