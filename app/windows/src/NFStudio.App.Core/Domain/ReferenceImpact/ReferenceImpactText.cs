namespace NFStudio.App.Core.Domain.ReferenceImpact;

/// <summary>A-02：ReferenceImpactPage 旧展示文案逐字搬运；页面只拿 typed view 调用这里，不再手拼 JSON 节点。</summary>
public static class ReferenceImpactText
{
    public static string SaveStatus => CoreUxText.Get("UxCode_ReferenceImpact_SaveStatus");
    public static string StaleRefreshedStatus => CoreUxText.Get("UxCode_ReferenceImpact_StaleRefreshedStatus");
    public static string LocatePathFallbackSuffix => CoreUxText.Get("UxCode_ReferenceImpact_LocatePathFallbackSuffix");

    public static string ShortDigest(string v) => v.Length > 16 ? v.Substring(0, 16) + "…" : v;

    public static string LookupStatus(ReferenceImpactReportView r) =>
        CoreUxText.Format("UxCode_ReferenceImpact_LookupStatusFormat", r.TargetKind, r.TargetId, r.ReportDigest);

    public static string Summary(ReferenceImpactReportView r)
    {
        var parts = new List<string>();
        foreach (var kv in r.Summary.ByKind) parts.Add(kv.Key + "=" + kv.Value);
        return CoreUxText.Format("UxCode_ReferenceImpact_SummaryFormat",
            r.Summary.AffectedObjects, r.Summary.Locations, r.Summary.Unresolved, r.Summary.PossibleMissing,
            parts.Count == 0 ? CoreUxText.Get("UxCode_ReferenceImpact_SummaryByKindNone") : string.Join(" ", parts));
    }

    public static string Digest(ReferenceImpactReportView r) =>
        "report_digest=" + r.ReportDigest + " · index_digest=" + r.Index.IndexDigest +
        " · files=" + r.Index.FilesScanned + " objects=" + r.Index.ObjectsScanned +
        " edges=" + r.Index.EdgesScanned;

    public static string Coverage(ReferenceImpactReportView r)
    {
        var c = r.Coverage;
        var scanned = new List<string>();
        foreach (var kv in c.ScannedByKind) scanned.Add(kv.Key + ":" + kv.Value);
        return CoreUxText.Format("UxCode_ReferenceImpact_CoverageFormat",
            c.Scope, c.Complete, string.Join(" ", scanned), string.Join(",", c.NotScannedKinds),
            c.FailureCount, c.UnsupportedShapeCount, c.WarningCount);
    }

    public static string Unresolved(ReferenceImpactUnresolvedView u) =>
        "? " + u.SourceKind + ":" + u.SourceId + " path=" + u.Path +
        " reason=" + u.Reason + " possible_missing=" + u.PossibleMissing +
        " raw=" + ShortDigest(u.Raw) + " · fix=" + u.Fix;

    public static string Affected(ReferenceImpactAffectedView a, bool transitive)
    {
        var rev = a.HasRevision ? "@r" + a.Revision : "";
        var state = a.State.Length == 0 ? "-" : a.State;
        return CoreUxText.Format("UxCode_ReferenceImpact_AffectedFormat",
            a.Kind, a.Id, rev, state, a.LocationsCount,
            transitive ? CoreUxText.Get("UxCode_ReferenceImpact_AffectedTransitive") : CoreUxText.Get("UxCode_ReferenceImpact_AffectedDirect"),
            a.Address.Length > 0 ? a.Address : a.Locator);
    }

    public static string AffectedCount(int shown, int total) =>
        CoreUxText.Format("UxCode_ReferenceImpact_AffectedCountFormat", shown, total);

    public static string AffectedDetail(ReferenceImpactAffectedView a, int count) =>
        CoreUxText.Format("UxCode_ReferenceImpact_AffectedDetailFormat", a.Kind, a.Id, count);

    public static string Location(ReferenceImpactLocationView lo) =>
        lo.Path + " · via=" + lo.Via + " · relation=" + lo.Relation +
        (lo.Through is null ? "" : " · through=" + lo.Through.Kind + ":" + lo.Through.Id) +
        " · pointer=" + lo.JsonPointer + " · locator=" + lo.Locator;

    public static string LocationDetail(ReferenceImpactLocationView lo) =>
        CoreUxText.Format("UxCode_ReferenceImpact_LocationDetailFormat",
            lo.Path, lo.Via, lo.Relation, lo.Value, ShortDigest(lo.SourceDigest), ShortDigest(lo.EvidenceDigest));

    public static string LocateSucceeded(ReferenceImpactLocateView lr) =>
        CoreUxText.Format("UxCode_ReferenceImpact_LocateSucceededFormat",
            lr.SourceKind, lr.SourceId, lr.File, lr.JsonPointer, lr.ValueDigest,
            lr.Address.Length == 0 ? "(path_fallback)" : lr.Address, lr.Value);

    public static string LocateDocumentSuffix(string address) =>
        CoreUxText.Format("UxCode_ReferenceImpact_LocateDocumentSuffixFormat",
            address.Length == 0 ? CoreUxText.Get("UxCode_ReferenceImpact_LocateNoAddressFallback") : address);

    public static string LocateSourceMissingSuffix(string path) =>
        CoreUxText.Format("UxCode_ReferenceImpact_LocateSourceMissingSuffixFormat", path);

    public static string LocateOrderStatus(string path) =>
        CoreUxText.Format("UxCode_ReferenceImpact_LocateOrderStatusFormat", path);

    public static string LocateFailed(ReferenceImpactIssueView? first) =>
        CoreUxText.Format("UxCode_ReferenceImpact_LocateFailedFormat",
            first?.Code ?? "", first?.Message ?? "", first?.Fix ?? "");

    public static string SaveResult(ReferenceImpactSaveView sv) =>
        CoreUxText.Format("UxCode_ReferenceImpact_SaveResultFormat",
            sv.ReportId, sv.Saved?.Path ?? "", sv.Saved?.Bytes ?? "", ShortDigest(sv.Saved?.Sha256 ?? ""),
            sv.AlreadySaved, sv.ReportDigest);

    public static string Verify(ReferenceImpactVerifyView v)
    {
        var lines = new List<string>
        {
            "verdict=" + v.Verdict + " · ok=" + v.Ok + " · digest_match=" + v.DigestMatch + " · stale=" + v.Stale,
            "report_digest=" + v.ReportDigest + " · computed=" + v.ComputedReportDigest,
            "index_digest saved=" + v.SavedIndexDigest + " · current=" + v.CurrentIndexDigest,
        };
        foreach (var it in v.Issues)
            lines.Add("! " + it.Code + " " + it.Path + ": " + it.Message + " · fix=" + it.Fix);
        return string.Join("\n", lines);
    }

    public static string VerifyCurrentSuffix(ReferenceImpactReportView cur) =>
        CoreUxText.Format("UxCode_ReferenceImpact_VerifyCurrentSuffixFormat", cur.Summary.AffectedObjects, cur.ReportDigest);
}
