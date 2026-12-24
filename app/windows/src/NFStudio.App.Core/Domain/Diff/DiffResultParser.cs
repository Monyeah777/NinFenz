using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.Diff;

/// <summary>A-02：diff verify/list/save/accept/acceptance-list/source 的 CoreResponse → typed view。</summary>
public static partial class DiffViewParser
{
    public static DiffVerifyView? Verify(CoreResponse response) => Read(response, ParseVerify);
    public static DiffReportListView? ReportList(CoreResponse response) => Read(response, ParseReportList);
    public static DiffSaveView? Save(CoreResponse response) => Read(response, ParseSave);
    public static DiffAcceptView? Accept(CoreResponse response) => Read(response, ParseAccept);
    public static DiffAcceptanceListView? AcceptanceList(CoreResponse response) => Read(response, ParseAcceptanceList);
    public static DiffSourceView? Source(CoreResponse response) => Read(response, ParseSource);

    private static DiffVerifyView ParseVerify(JsonElement o)
    {
        var checks = new List<DiffVerifyInput>();
        foreach (var c in DiffRead.Array(o, "inputs_checked"))
        {
            if (c.ValueKind != JsonValueKind.Object) continue;
            checks.Add(new DiffVerifyInput
            {
                Side = DiffText.Str(c, "side"),
                Resolved = DiffText.Str(c, "resolved"),
                Match = DiffText.Str(c, "match"),
                Recorded = DiffText.Str(c, "recorded"),
                Current = DiffText.Str(c, "current"),
                Error = DiffText.Str(c, "error"),
            });
        }
        return new DiffVerifyView
        {
            ReportId = DiffText.Str(o, "report_id"),
            Valid = DiffText.Str(o, "valid"),
            Current = DiffText.Str(o, "current"),
            Stale = DiffText.Str(o, "stale"),
            ReportDigest = DiffText.Str(o, "report_digest"),
            RecomputedDigest = DiffText.Str(o, "recomputed_digest"),
            VerifyDigest = DiffText.Str(o, "verify_digest"),
            InputsChecked = checks,
            Issues = ParseIssues(o),
        };
    }

    private static DiffReportListView ParseReportList(JsonElement doc)
    {
        var reports = new List<DiffReportRow>();
        foreach (var r in DiffRead.Array(doc, "reports"))
        {
            if (r.ValueKind != JsonValueKind.Object) continue;
            reports.Add(new DiffReportRow
            {
                Id = DiffText.Str(r, "id"),
                Valid = DiffText.Str(r, "valid"),
                IssuesCount = DiffText.Str(r, "issues_count"),
                From = DiffRead.Object(r, "from") is { } f ? ParseInputSide(f) : null,
                To = DiffRead.Object(r, "to") is { } t ? ParseInputSide(t) : null,
                Summary = DiffRead.Object(r, "summary") is { } sm ? ParseSummary(sm) : null,
                ReportDigest = DiffText.Str(r, "report_digest"),
                CreatedAt = DiffText.Str(r, "created_at"),
                Path = DiffText.Str(r, "path"),
            });
        }
        return new DiffReportListView
        {
            Count = DiffText.Str(doc, "count"),
            InvalidCount = DiffRead.ArrayCount(doc, "invalid"),
            Reports = reports,
            Invalid = ParseInvalid(doc),
        };
    }

    private static DiffSaveView ParseSave(JsonElement o) => new()
    {
        Path = DiffText.Str(o, "path"),
        ReportId = DiffText.Str(o, "report_id"),
        Already = DiffText.Str(o, "already"),
        ReportDigest = DiffText.Str(o, "report_digest"),
    };

    private static DiffAcceptView ParseAccept(JsonElement rec) => new()
    {
        Id = DiffText.Str(rec, "id"),
        ReportId = DiffText.Str(rec, "report_id"),
        ReportDigest = DiffText.Str(rec, "report_digest"),
        Side = DiffText.Str(rec, "side"),
        Chosen = DiffRead.Object(rec, "chosen") is { } chosen ? ParseChosen(chosen) : null,
        AcceptedBy = DiffText.Str(rec, "accepted_by"),
        At = DiffText.Str(rec, "at"),
        AcceptDigest = DiffText.Str(rec, "accept_digest"),
    };

    private static DiffChosen ParseChosen(JsonElement chosen) => new()
    {
        Kind = DiffText.Str(chosen, "kind"),
        Ref = DiffText.Str(chosen, "ref"),
    };

    private static DiffAcceptanceListView ParseAcceptanceList(JsonElement doc)
    {
        DiffAcceptCurrent? current = null;
        if (DiffRead.Object(doc, "current") is { } cur)
        {
            current = new DiffAcceptCurrent
            {
                Valid = DiffText.Str(cur, "valid"),
                Pointer = DiffRead.Object(cur, "pointer") is { } p ? ParsePointer(p) : null,
            };
        }
        var rows = new List<DiffAcceptRow>();
        foreach (var a in DiffRead.Array(doc, "acceptances"))
        {
            if (a.ValueKind != JsonValueKind.Object) continue;
            rows.Add(new DiffAcceptRow
            {
                Id = DiffText.Str(a, "id"),
                Valid = DiffText.Str(a, "valid"),
                IssuesCount = DiffText.Str(a, "issues_count"),
                ReportId = DiffText.Str(a, "report_id"),
                Side = DiffText.Str(a, "side"),
                AcceptedBy = DiffText.Str(a, "accepted_by"),
                At = DiffText.Str(a, "at"),
                Path = DiffText.Str(a, "path"),
            });
        }
        return new DiffAcceptanceListView
        {
            Count = DiffText.Str(doc, "count"),
            InvalidCount = DiffRead.ArrayCount(doc, "invalid"),
            Current = current,
            Acceptances = rows,
            Invalid = ParseInvalid(doc),
        };
    }

    private static DiffAcceptPointer ParsePointer(JsonElement p) => new()
    {
        AcceptanceId = DiffText.Str(p, "acceptance_id"),
        Side = DiffText.Str(p, "side"),
        ReportId = DiffText.Str(p, "report_id"),
        Chosen = DiffRead.Object(p, "chosen") is { } chosen ? ParseChosen(chosen) : null,
        At = DiffText.Str(p, "at"),
        AcceptedBy = DiffText.Str(p, "accepted_by"),
    };

    private static DiffSourceView ParseSource(JsonElement o)
    {
        DiffSourceSummary? summary = DiffRead.Object(o, "summary") is { } sm
            ? new DiffSourceSummary
            {
                Total = DiffText.Str(sm, "total"),
                Fresh = DiffText.Str(sm, "fresh"),
                Stale = DiffText.Str(sm, "stale"),
                Missing = DiffText.Str(sm, "missing"),
            }
            : null;
        var sources = new List<DiffSourceItem>();
        foreach (var s in DiffRead.Array(o, "sources"))
        {
            if (s.ValueKind != JsonValueKind.Object) continue;
            sources.Add(ParseSourceItem(s));
        }
        return new DiffSourceView
        {
            ChangeId = DiffText.Str(o, "change_id"),
            Kind = DiffText.Str(o, "kind"),
            Path = DiffText.Str(o, "path"),
            State = DiffText.Str(o, "state"),
            SourceDigest = DiffText.Str(o, "source_digest"),
            Summary = summary,
            Sources = sources,
            Issues = ParseIssues(o),
        };
    }

    private static DiffSourceItem ParseSourceItem(JsonElement s) => new()
    {
        State = DiffText.Str(s, "state"),
        Side = DiffText.Str(s, "side"),
        Kind = DiffText.Str(s, "kind"),
        Ref = DiffText.Str(s, "ref"),
        Path = DiffText.Str(s, "path"),
        Locator = DiffText.Str(s, "locator"),
        Digest = DiffText.Str(s, "digest"),
        Actual = DiffText.Str(s, "actual"),
        Excerpt = DiffText.Str(s, "excerpt"),
    };

    private static List<DiffIssue> ParseIssues(JsonElement doc)
    {
        var issues = new List<DiffIssue>();
        foreach (var it in DiffRead.Array(doc, "issues"))
        {
            if (it.ValueKind != JsonValueKind.Object) continue;
            issues.Add(new DiffIssue
            {
                Path = DiffText.Str(it, "path"),
                Code = DiffText.Str(it, "code"),
                Message = DiffText.Str(it, "message"),
                Fix = DiffText.Str(it, "fix"),
            });
        }
        return issues;
    }

    private static List<DiffInvalidFile> ParseInvalid(JsonElement doc)
    {
        var invalid = new List<DiffInvalidFile>();
        foreach (var x in DiffRead.Array(doc, "invalid"))
        {
            if (x.ValueKind != JsonValueKind.Object) continue;
            invalid.Add(new DiffInvalidFile
            {
                Path = DiffText.Str(x, "path"),
                Code = DiffText.Str(x, "code"),
                Message = DiffText.Str(x, "message"),
            });
        }
        return invalid;
    }
}
