using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.Rebuild;

/// <summary>A-02：RebuildService 的 CoreResponse -> typed view 的唯一边界。
/// 形状不符（result 不是 JSON 对象/不可解析）返回 null，由页面沿用旧的通用 Err 文案；
/// 字段级读取与旧页面的 S / as 对象 / is 数组 容错语义一致，非对象数组条目按旧展示跳过。</summary>
public static class RebuildViewParser
{
    public static RebuildReportView? Report(CoreResponse response)
    {
        var root = RebuildJson.Root(response);
        return root is { } r ? ParseReport(r) : null;
    }

    public static RebuildReportListView? Listing(CoreResponse response)
    {
        var root = RebuildJson.Root(response);
        if (root is not { } r) return null;
        var reports = new List<RebuildReportRowView>();
        foreach (var item in RebuildJson.ObjectItems(r, "reports")) reports.Add(ParseReportRow(item));
        var invalid = new List<RebuildInvalidReportRowView>();
        foreach (var item in RebuildJson.ObjectItems(r, "invalid")) invalid.Add(ParseInvalidRow(item));
        return new RebuildReportListView
        {
            Count = RebuildJson.Text(r, "count"),
            Root = RebuildJson.Text(r, "root"),
            Reports = reports,
            Invalid = invalid,
        };
    }

    public static RebuildVerifyView? Verification(CoreResponse response)
    {
        var root = RebuildJson.Root(response);
        if (root is not { } r) return null;
        var issues = new List<RebuildVerifyIssueView>();
        foreach (var item in RebuildJson.ObjectItems(r, "issues"))
        {
            issues.Add(new RebuildVerifyIssueView
            {
                Code = RebuildJson.Text(item, "code"),
                Path = RebuildJson.Text(item, "path"),
                Message = RebuildJson.Text(item, "message"),
                Fix = RebuildJson.Text(item, "fix"),
            });
        }
        return new RebuildVerifyView
        {
            Ok = RebuildJson.Text(r, "ok"),
            IsOk = RebuildJson.Truth(r, "ok"),
            Valid = RebuildJson.Text(r, "valid"),
            ReportId = RebuildJson.Text(r, "report_id"),
            ReportVerdict = RebuildJson.Text(r, "report_verdict"),
            DigestMatch = RebuildJson.Text(r, "digest_match"),
            IdMatch = RebuildJson.Text(r, "id_match"),
            SchemaOk = RebuildJson.Text(r, "schema_ok"),
            SummaryOk = RebuildJson.Text(r, "summary_ok"),
            VerdictOk = RebuildJson.Text(r, "verdict_ok"),
            EntriesChecked = RebuildJson.Text(r, "entries_checked"),
            EvidenceChecked = RebuildJson.Text(r, "evidence_checked"),
            ReportDigest = RebuildJson.Text(r, "report_digest"),
            ComputedDigest = RebuildJson.Text(r, "computed_digest"),
            VerifyDigest = RebuildJson.Text(r, "verify_digest"),
            Issues = issues,
        };
    }

    public static RebuildSaveView? Saved(CoreResponse response)
    {
        var root = RebuildJson.Root(response);
        if (root is not { } r) return null;
        return new RebuildSaveView
        {
            Path = RebuildJson.Text(r, "path"),
            Already = RebuildJson.Text(r, "already"),
            ReportDigest = RebuildJson.Text(r, "report_digest"),
        };
    }

    private static RebuildReportView ParseReport(JsonElement r)
    {
        var entries = new List<RebuildEntryView>();
        foreach (var item in RebuildJson.ObjectItems(r, "entries")) entries.Add(ParseEntry(item));
        var blockers = new List<RebuildBlockerView>();
        foreach (var item in RebuildJson.ObjectItems(r, "blockers")) blockers.Add(ParseBlocker(item));
        return new RebuildReportView
        {
            Id = RebuildJson.Text(r, "id"),
            Verdict = RebuildJson.Text(r, "verdict"),
            ReportDigest = RebuildJson.Text(r, "report_digest"),
            OrderId = RebuildJson.Text(r, "order_id"),
            BaselineManifestDigest = RebuildJson.Text(r, "baseline_manifest_digest"),
            RebuildManifestDigest = RebuildJson.Text(r, "rebuild_manifest_digest"),
            Summary = RebuildJson.Object(r, "summary") is { } summary ? ParseSummary(summary) : new RebuildReportSummaryView(),
            Isolation = RebuildJson.Object(r, "isolation") is { } iso ? ParseIsolation(iso) : new RebuildIsolationView(),
            RunRef = RebuildJson.Object(r, "run_ref") is { } run ? ParseRunRef(run) : new RebuildRunRefView(),
            Entries = entries,
            Blockers = blockers,
            Payload = RebuildReportPayload.FromRaw(r.GetRawText()),
        };
    }

    private static RebuildEntryView ParseEntry(JsonElement e) => new()
    {
        State = RebuildJson.Text(e, "state"),
        Kind = RebuildJson.Text(e, "kind"),
        Key = RebuildJson.Text(e, "key"),
        Slot = RebuildJson.Text(e, "slot"),
        Path = RebuildJson.Text(e, "path"),
        RelativePath = RebuildJson.Text(e, "relative_path"),
        Old = ParsePair(RebuildJson.Property(e, "old")),
        New = ParsePair(RebuildJson.Property(e, "new")),
        FirstDiff = RebuildJson.Object(e, "first_diff") is { } fd ? ParseFirstDiff(fd) : null,
    };

    private static RebuildPairView ParsePair(JsonElement? p)
    {
        if (p is not { } pair || pair.ValueKind != JsonValueKind.Object) return new RebuildPairView();
        return new RebuildPairView
        {
            IsObject = true,
            Digest = RebuildJson.Text(pair, "digest"),
            Bytes = RebuildJson.Text(pair, "bytes"),
        };
    }

    private static RebuildFirstDiffView ParseFirstDiff(JsonElement fd) => new()
    {
        Offset = RebuildJson.Text(fd, "offset"),
        Line = RebuildJson.Text(fd, "line"),
        Encoding = RebuildJson.Text(fd, "encoding"),
        Truncated = RebuildJson.Text(fd, "truncated"),
        Old = RebuildJson.Text(fd, "old"),
        New = RebuildJson.Text(fd, "new"),
    };

    private static RebuildBlockerView ParseBlocker(JsonElement b) => new()
    {
        Code = RebuildJson.Text(b, "code"),
        Path = RebuildJson.Text(b, "path"),
        Slot = RebuildJson.Text(b, "slot"),
        Message = RebuildJson.Text(b, "message"),
        Fix = RebuildJson.Text(b, "fix"),
    };

    private static RebuildReportSummaryView ParseSummary(JsonElement s)
    {
        var byKind = RebuildJson.Object(s, "by_kind");
        return new RebuildReportSummaryView
        {
            Total = RebuildJson.Text(s, "total"),
            Equal = RebuildJson.Text(s, "equal"),
            Different = RebuildJson.Text(s, "different"),
            Missing = RebuildJson.Text(s, "missing"),
            Extra = RebuildJson.Text(s, "extra"),
            Slot = byKind is { } k ? RebuildJson.Text(k, "slot") : "",
            File = byKind is { } f ? RebuildJson.Text(f, "file") : "",
            Output = byKind is { } o ? RebuildJson.Text(o, "output") : "",
        };
    }

    private static RebuildIsolationView ParseIsolation(JsonElement iso) => new()
    {
        Temp = RebuildJson.Text(iso, "temp"),
        TempRootCleaned = RebuildJson.Text(iso, "temp_root_cleaned"),
        OriginalUnchanged = RebuildJson.Text(iso, "original_unchanged"),
    };

    private static RebuildRunRefView ParseRunRef(JsonElement rr) => new()
    {
        RunId = RebuildJson.Text(rr, "run_id"),
        Revision = RebuildJson.Text(rr, "revision"),
        RunDir = RebuildJson.Text(rr, "run_dir"),
    };

    private static RebuildReportRowView ParseReportRow(JsonElement r) => new()
    {
        Id = RebuildJson.Text(r, "id"),
        Verdict = RebuildJson.Text(r, "verdict"),
        Valid = RebuildJson.Text(r, "valid"),
        IssuesCount = RebuildJson.Text(r, "issues_count"),
        OrderId = RebuildJson.Text(r, "order_id"),
        RunId = RebuildJson.Text(r, "run_id"),
        ReportDigest = RebuildJson.Text(r, "report_digest"),
        Path = RebuildJson.Text(r, "path"),
    };

    private static RebuildInvalidReportRowView ParseInvalidRow(JsonElement r) => new()
    {
        Id = RebuildJson.Text(r, "id"),
        Code = RebuildJson.Text(r, "code"),
        Message = RebuildJson.Text(r, "message"),
    };
}
