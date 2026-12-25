namespace NFStudio.App.Core.Domain.ReferenceImpact;

/// <summary>A-02：ReferenceImpactPage 旧展示文案逐字搬运；页面只拿 typed view 调用这里，不再手拼 JSON 节点。</summary>
public static class ReferenceImpactText
{
    public const string SaveStatus = "保存完成；可点「复核报告」确认报告是否仍然有效。";
    public const string StaleRefreshedStatus = "旧报告 stale：已用当前重算结果刷新列表（旧报告仍保留在盘，不再当作当前结论）。";
    public const string LocatePathFallbackSuffix = " · 该源 kind 无 V6-07 顶层地址，用 path_fallback 文件+JSON Pointer 定位（上方已校验）。";

    public static string ShortDigest(string v) => v.Length > 16 ? v.Substring(0, 16) + "…" : v;

    public static string LookupStatus(ReferenceImpactReportView r) =>
        "查询完成（只读）：" + r.TargetKind + ":" + r.TargetId + " · report_digest=" + r.ReportDigest;

    public static string Summary(ReferenceImpactReportView r)
    {
        var parts = new List<string>();
        foreach (var kv in r.Summary.ByKind) parts.Add(kv.Key + "=" + kv.Value);
        return "受影响对象 " + r.Summary.AffectedObjects + " · 位置 " + r.Summary.Locations +
            " · unresolved " + r.Summary.Unresolved + " · possible_missing " + r.Summary.PossibleMissing +
            " · 按类型：" + (parts.Count == 0 ? "（无）" : string.Join(" ", parts));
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
        return "scope=" + c.Scope + " · complete=" + c.Complete + " · 已扫：" + string.Join(" ", scanned) +
            " · 未扫：" + string.Join(",", c.NotScannedKinds) + " · failures=" + c.FailureCount +
            " · unsupported_shapes=" + c.UnsupportedShapeCount + " · warnings=" + c.WarningCount;
    }

    public static string Unresolved(ReferenceImpactUnresolvedView u) =>
        "? " + u.SourceKind + ":" + u.SourceId + " path=" + u.Path +
        " reason=" + u.Reason + " possible_missing=" + u.PossibleMissing +
        " raw=" + ShortDigest(u.Raw) + " · fix=" + u.Fix;

    public static string Affected(ReferenceImpactAffectedView a, bool transitive)
    {
        var rev = a.HasRevision ? "@r" + a.Revision : "";
        var state = a.State.Length == 0 ? "-" : a.State;
        return "[" + a.Kind + "] " + a.Id + rev + " · state=" + state +
            " · " + a.LocationsCount + " 处 · " + (transitive ? "含转导(transitive)" : "直接(direct)") +
            " · " + (a.Address.Length > 0 ? a.Address : a.Locator);
    }

    public static string AffectedCount(int shown, int total) => "显示 " + shown + " / 总 " + total + " 个受影响对象";

    public static string AffectedDetail(ReferenceImpactAffectedView a, int count) =>
        "已选受影响对象 " + a.Kind + ":" + a.Id + "；位置 " + count + " 处。选一个位置后点「跳转到受影响对象 / 字段」。";

    public static string Location(ReferenceImpactLocationView lo) =>
        lo.Path + " · via=" + lo.Via + " · relation=" + lo.Relation +
        (lo.Through is null ? "" : " · through=" + lo.Through.Kind + ":" + lo.Through.Id) +
        " · pointer=" + lo.JsonPointer + " · locator=" + lo.Locator;

    public static string LocationDetail(ReferenceImpactLocationView lo) =>
        "path=" + lo.Path + " · via=" + lo.Via + " · relation=" + lo.Relation +
        " · value=" + lo.Value + " · source_digest=" + ShortDigest(lo.SourceDigest) +
        " · evidence_digest=" + ShortDigest(lo.EvidenceDigest) + "；可点「跳转」或「复制 locator」。";

    public static string LocateSucceeded(ReferenceImpactLocateView lr) =>
        "已定位 " + lr.SourceKind + ":" + lr.SourceId + " · " + lr.File +
        " · pointer=" + lr.JsonPointer + " · value_digest=" + lr.ValueDigest +
        " · address=" + (lr.Address.Length == 0 ? "(path_fallback)" : lr.Address) +
        " · value=" + lr.Value;

    public static string LocateDocumentSuffix(string address) =>
        " · 文档块/字段已按 locator 校验；V6-07 地址 " + (address.Length == 0 ? "(无，path_fallback)" : address) + " 可在 IADE 文档页打开。";

    public static string LocateSourceMissingSuffix(string path) => " · 源文件不在盘：" + path;

    public static string LocateOrderStatus(string path) => "打开受影响生产单（字段位置见上方 pointer）：" + path;

    public static string LocateFailed(ReferenceImpactIssueView? first) =>
        "定位失败（" + (first?.Code ?? "") + "）：" + (first?.Message ?? "") + " · 修复：" + (first?.Fix ?? "");

    public static string SaveResult(ReferenceImpactSaveView sv) =>
        "已保存 " + sv.ReportId + " → " + (sv.Saved?.Path ?? "") + " · " + (sv.Saved?.Bytes ?? "") +
        " bytes · sha256=" + ShortDigest(sv.Saved?.Sha256 ?? "") + " · already_saved=" + sv.AlreadySaved +
        " · report_digest=" + sv.ReportDigest;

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
        "\n当前重算：affected_objects=" + cur.Summary.AffectedObjects + " · report_digest=" + cur.ReportDigest;
}
