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
        var meaning = verdict == "identical" ? "通过：同输入同字节，全部条目相等"
            : verdict == "different" ? "不同：按条目 path / first_diff 定位"
            : "阻断：见 blockers，错误码与 fix，不假通过";
        var s = r.Summary;
        return "verdict=" + verdict + "（" + meaning + "）" +
            " · summary: total=" + s.Total + " equal=" + s.Equal + " different=" + s.Different +
            " missing=" + s.Missing + " extra=" + s.Extra +
            " · by_kind: slot=" + s.Slot + " file=" + s.File + " output=" + s.Output;
    }

    public static string ReportDigest(RebuildReportView r)
    {
        var rr = r.RunRef;
        var iso = r.Isolation;
        return "报告 " + r.Id + " · report_digest=" + r.ReportDigest +
            " · order=" + r.OrderId + " run=" + rr.RunId + "@r" + rr.Revision + " run_dir=" + rr.RunDir +
            " · baseline_manifest_digest=" + r.BaselineManifestDigest + " rebuild_manifest_digest=" + r.RebuildManifestDigest +
            " · isolation: temp=" + iso.Temp + " temp_root_cleaned=" + iso.TempRootCleaned + " original_unchanged=" + iso.OriginalUnchanged;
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
            line += "\n（state=equal：old/new digest+bytes 相同，无差异）";
        }
        return line;
    }

    public static string Listing(RebuildReportListView l)
    {
        var lines = new List<string>
        {
            "已保存重建报告 " + l.Count + " 份（root=" + l.Root + "；旧报告不覆盖）",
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
            lines.Add("问题 [" + i.Code + "] " + i.Path + " · " + i.Message + " · fix: " + i.Fix);
        return string.Join("\n", lines);
    }

    public static string VerifyStatus(string verdict) => verdict == "identical"
        ? "已重建：通过 identical（同输入同字节）"
        : verdict == "different" ? "已重建：不同 different（见 entries 与 first_diff）"
        : "已重建：阻断 blocked（见 blockers）";

    public static string SavedStatus(RebuildSaveView s) =>
        "已保存：" + s.Path + "（already=" + s.Already + "，report_digest=" + s.ReportDigest + "）";
}
