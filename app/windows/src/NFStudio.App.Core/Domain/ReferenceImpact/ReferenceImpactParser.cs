using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.ReferenceImpact;

/// <summary>A-02：核心响应 → ReferenceImpact typed view 的唯一边界；只读 JsonElement，不构造/改写业务 JSON。
/// 结果根不是 JSON object 时返回 null，由页面沿用旧 Err(res) 文案；数组只取 object 条目（复刻旧跳过非 object 的语义）。</summary>
public static class ReferenceImpactParser
{
    /// <summary>reference-impact 报告（WhoUses 的 result；verify.current 同形）。</summary>
    public static ReferenceImpactReportView? Report(CoreResponse response)
    {
        var root = ReferenceImpactJson.Root(response);
        return root is null ? null : ParseReport(root.Value);
    }

    /// <summary>verify.current 已是 JSON object，不再套 CoreResponse。</summary>
    public static ReferenceImpactReportView? ReportFromElement(JsonElement? element)
    {
        if (element is null || element.Value.ValueKind != JsonValueKind.Object) return null;
        return ParseReport(element.Value);
    }

    public static ReferenceImpactLocateView? Locate(CoreResponse response)
    {
        var root = ReferenceImpactJson.Root(response);
        if (root is null) return null;
        var r = root.Value;
        ReferenceImpactIssueView? firstIssue = null;
        var issues = ReferenceImpactJson.Property(r, "issues");
        if (issues is not null && issues.Value.ValueKind == JsonValueKind.Array && issues.Value.GetArrayLength() > 0)
        {
            var first = issues.Value[0];
            if (first.ValueKind == JsonValueKind.Object) firstIssue = ParseIssue(first);
        }
        var view = new ReferenceImpactLocateView
        {
            Ok = ReferenceImpactJson.Truth(r, "ok"),
            SourceKind = ReferenceImpactJson.Read(r, "source_kind"),
            SourceId = ReferenceImpactJson.Read(r, "source_id"),
            File = ReferenceImpactJson.Read(r, "file"),
            JsonPointer = ReferenceImpactJson.Read(r, "json_pointer"),
            ValueDigest = ReferenceImpactJson.Read(r, "value_digest"),
            Address = ReferenceImpactJson.Read(r, "address"),
            Value = ReferenceImpactJson.Read(r, "value"),
            FirstIssue = firstIssue,
        };
        foreach (var el in ReferenceImpactJson.ObjectItems(r, "issues")) view.Issues.Add(ParseIssue(el));
        return view;
    }

    public static ReferenceImpactSaveView? Save(CoreResponse response)
    {
        var root = ReferenceImpactJson.Root(response);
        if (root is null) return null;
        var r = root.Value;
        var saved = ReferenceImpactJson.Object(r, "saved");
        return new ReferenceImpactSaveView
        {
            ReportId = ReferenceImpactJson.Read(r, "report_id"),
            Saved = saved is null ? null : new ReferenceImpactSavedView
            {
                Path = ReferenceImpactJson.Read(saved, "path"),
                Bytes = ReferenceImpactJson.Read(saved, "bytes"),
                Sha256 = ReferenceImpactJson.Read(saved, "sha256"),
            },
            AlreadySaved = ReferenceImpactJson.Read(r, "already_saved"),
            ReportDigest = ReferenceImpactJson.Read(r, "report_digest"),
        };
    }

    public static ReferenceImpactVerifyView? Verify(CoreResponse response)
    {
        var root = ReferenceImpactJson.Root(response);
        if (root is null) return null;
        var r = root.Value;
        var current = ReferenceImpactJson.Object(r, "current");
        var view = new ReferenceImpactVerifyView
        {
            Verdict = ReferenceImpactJson.Read(r, "verdict"),
            Ok = ReferenceImpactJson.Read(r, "ok"),
            DigestMatch = ReferenceImpactJson.Read(r, "digest_match"),
            Stale = ReferenceImpactJson.Read(r, "stale"),
            ReportDigest = ReferenceImpactJson.Read(r, "report_digest"),
            ComputedReportDigest = ReferenceImpactJson.Read(r, "computed_report_digest"),
            SavedIndexDigest = ReferenceImpactJson.Read(r, "saved_index_digest"),
            CurrentIndexDigest = ReferenceImpactJson.Read(r, "current_index_digest"),
            Current = current is not null && ReferenceImpactJson.Read(current, "schema") == "nf-reference-impact/1"
                ? ParseReport(current.Value)
                : null,
            StaleTruth = ReferenceImpactJson.Truth(r, "stale"),
        };
        foreach (var el in ReferenceImpactJson.ObjectItems(r, "issues")) view.Issues.Add(ParseIssue(el));
        return view;
    }

    private static ReferenceImpactReportView ParseReport(JsonElement r)
    {
        var target = ReferenceImpactJson.Object(r, "target");
        var summary = ReferenceImpactJson.Object(r, "summary");
        var index = ReferenceImpactJson.Object(r, "index");
        var coverage = ReferenceImpactJson.Object(r, "coverage");
        var view = new ReferenceImpactReportView
        {
            TargetKind = ReferenceImpactJson.Read(target, "kind"),
            TargetId = ReferenceImpactJson.Read(target, "id"),
            ReportDigest = ReferenceImpactJson.Read(r, "report_digest"),
            Summary = new ReferenceImpactSummaryView
            {
                AffectedObjects = ReferenceImpactJson.Read(summary, "affected_objects"),
                Locations = ReferenceImpactJson.Read(summary, "locations"),
                Unresolved = ReferenceImpactJson.Read(summary, "unresolved"),
                PossibleMissing = ReferenceImpactJson.Read(summary, "possible_missing"),
                ByKind = ReferenceImpactJson.TextEntries(summary, "by_kind"),
            },
            Index = new ReferenceImpactIndexView
            {
                IndexDigest = ReferenceImpactJson.Read(index, "index_digest"),
                FilesScanned = ReferenceImpactJson.Read(index, "files_scanned"),
                ObjectsScanned = ReferenceImpactJson.Read(index, "objects_scanned"),
                EdgesScanned = ReferenceImpactJson.Read(index, "edges_scanned"),
            },
            Coverage = new ReferenceImpactCoverageView
            {
                Scope = ReferenceImpactJson.Read(coverage, "scope"),
                Complete = ReferenceImpactJson.Read(coverage, "complete"),
                ScannedByKind = ReferenceImpactJson.TextEntries(coverage, "scanned_by_kind"),
                NotScannedKinds = ReferenceImpactJson.TextItems(coverage, "not_scanned_kinds"),
                FailureCount = ReferenceImpactJson.ArrayCount(coverage, "failures"),
                UnsupportedShapeCount = ReferenceImpactJson.ArrayCount(coverage, "unsupported_shapes"),
                WarningCount = ReferenceImpactJson.ArrayCount(coverage, "warnings"),
            },
            AffectedTotal = ReferenceImpactJson.ArrayCount(r, "affected"),
        };
        foreach (var el in ReferenceImpactJson.ObjectItems(r, "affected")) view.Affected.Add(ParseAffected(el));
        foreach (var el in ReferenceImpactJson.ObjectItems(r, "unresolved")) view.Unresolved.Add(ParseUnresolved(el));
        return view;
    }

    private static ReferenceImpactAffectedView ParseAffected(JsonElement el)
    {
        var locations = new List<ReferenceImpactLocationView>();
        foreach (var item in ReferenceImpactJson.ObjectItems(el, "locations")) locations.Add(ParseLocation(item));
        var revision = ReferenceImpactJson.Property(el, "revision");
        return new ReferenceImpactAffectedView
        {
            Kind = ReferenceImpactJson.Read(el, "kind"),
            Id = ReferenceImpactJson.Read(el, "id"),
            Revision = ReferenceImpactJson.Read(el, "revision"),
            HasRevision = revision is not null && revision.Value.ValueKind != JsonValueKind.Null,
            State = ReferenceImpactJson.Read(el, "state"),
            LocationsCount = ReferenceImpactJson.Read(el, "locations_count"),
            Address = ReferenceImpactJson.Read(el, "address"),
            Locator = ReferenceImpactJson.Read(el, "locator"),
            SourceFile = ReferenceImpactJson.Read(el, "source_file"),
            Locations = locations,
            HasTransitiveLocation = locations.Any(l => l.Relation == "transitive"),
        };
    }

    private static ReferenceImpactLocationView ParseLocation(JsonElement el)
    {
        var through = ReferenceImpactJson.Object(el, "through");
        return new ReferenceImpactLocationView
        {
            Path = ReferenceImpactJson.Read(el, "path"),
            Via = ReferenceImpactJson.Read(el, "via"),
            Relation = ReferenceImpactJson.Read(el, "relation"),
            JsonPointer = ReferenceImpactJson.Read(el, "json_pointer"),
            Locator = ReferenceImpactJson.Read(el, "locator"),
            Value = ReferenceImpactJson.Read(el, "value"),
            SourceDigest = ReferenceImpactJson.Read(el, "source_digest"),
            EvidenceDigest = ReferenceImpactJson.Read(el, "evidence_digest"),
            Through = through is null ? null : new ReferenceImpactThroughView
            {
                Kind = ReferenceImpactJson.Read(through, "kind"),
                Id = ReferenceImpactJson.Read(through, "id"),
            },
        };
    }

    private static ReferenceImpactUnresolvedView ParseUnresolved(JsonElement el) => new()
    {
        SourceKind = ReferenceImpactJson.Read(el, "source_kind"),
        SourceId = ReferenceImpactJson.Read(el, "source_id"),
        Path = ReferenceImpactJson.Read(el, "path"),
        Reason = ReferenceImpactJson.Read(el, "reason"),
        PossibleMissing = ReferenceImpactJson.Read(el, "possible_missing"),
        Raw = ReferenceImpactJson.Read(el, "raw"),
        Fix = ReferenceImpactJson.Read(el, "fix"),
    };

    private static ReferenceImpactIssueView ParseIssue(JsonElement el) => new()
    {
        Code = ReferenceImpactJson.Read(el, "code"),
        Path = ReferenceImpactJson.Read(el, "path"),
        Message = ReferenceImpactJson.Read(el, "message"),
        Fix = ReferenceImpactJson.Read(el, "fix"),
    };
}
