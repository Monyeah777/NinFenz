using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.Environment;

/// <summary>A-02：EnvironmentService 的 CoreResponse -> typed view 的唯一边界。
/// 形状不符（result 不是 JSON 对象/不可解析）返回 null，由页面沿用旧的通用 Err 文案；
/// 字段级读取与旧页面的 S / as 对象 / is 数组 容错语义一致，非对象数组条目按旧展示跳过。</summary>
public static class EnvironmentViewParser
{
    public static EnvironmentFingerprintView? Fingerprint(CoreResponse response)
    {
        var root = EnvironmentJson.Root(response);
        return root is { } r ? ParseFingerprint(r) : null;
    }

    public static EnvironmentDiffView? Diff(CoreResponse response)
    {
        var root = EnvironmentJson.Root(response);
        return root is { } r ? ParseDiff(r) : null;
    }

    public static EnvironmentListView? Listing(CoreResponse response)
    {
        var root = EnvironmentJson.Root(response);
        return root is { } r ? ParseListing(r) : null;
    }

    public static EnvironmentRebuildView? Rebuild(CoreResponse response)
    {
        var root = EnvironmentJson.Root(response);
        return root is { } r ? ParseRebuild(r) : null;
    }

    public static EnvironmentSaveView? Save(CoreResponse response)
    {
        var root = EnvironmentJson.Root(response);
        if (root is not { } r) return null;
        return new EnvironmentSaveView
        {
            Path = EnvironmentJson.Text(r, "path"),
            Already = EnvironmentJson.Text(r, "already"),
            EnvironmentDigest = EnvironmentJson.Text(r, "environment_digest"),
        };
    }

    private static string TextOf(JsonElement? parent, string name) =>
        parent is { } value ? EnvironmentJson.Text(value, name) : "";

    private static List<string> TextsOf(JsonElement? parent, string name) =>
        parent is { } value ? EnvironmentJson.TextItems(value, name) : new List<string>();

    private static EnvironmentFingerprintView ParseFingerprint(JsonElement o)
    {
        var os = EnvironmentJson.Object(o, "os");
        var rt = EnvironmentJson.Object(o, "runtime");
        var fi = EnvironmentJson.Object(o, "fonts_info");
        var ov = EnvironmentJson.Object(o, "overrides");
        var fonts = new List<EnvironmentFontEntry>();
        foreach (var f in EnvironmentJson.ObjectItems(o, "fonts"))
            fonts.Add(new EnvironmentFontEntry { Name = EnvironmentJson.Text(f, "name"), Source = EnvironmentJson.Text(f, "source") });
        return new EnvironmentFingerprintView
        {
            Id = EnvironmentJson.Text(o, "id"),
            EnvironmentDigest = EnvironmentJson.Text(o, "environment_digest"),
            CapturedAt = EnvironmentJson.Text(o, "captured_at"),
            Schema = EnvironmentJson.Text(o, "schema"),
            OsFamily = TextOf(os, "family"),
            OsVersion = TextOf(os, "version"),
            Arch = EnvironmentJson.Text(o, "arch"),
            RuntimeCore = TextOf(rt, "core"),
            Locale = EnvironmentJson.Text(o, "locale"),
            LocaleSource = EnvironmentJson.Text(o, "locale_source"),
            Timezone = EnvironmentJson.Text(o, "timezone"),
            TimezoneSource = EnvironmentJson.Text(o, "timezone_source"),
            OverrideLocale = TextOf(ov, "locale"),
            OverrideTimezone = TextOf(ov, "timezone"),
            OverrideSource = TextOf(ov, "source"),
            FontsAvailable = TextOf(fi, "available"),
            FontsReturned = TextOf(fi, "returned"),
            FontsTotal = TextOf(fi, "total"),
            FontsLimit = TextOf(fi, "limit"),
            FontsTruncated = TextOf(fi, "truncated"),
            FontsSource = TextOf(fi, "source"),
            FontsReason = TextOf(fi, "reason"),
            Fonts = fonts,
            RawJson = o.GetRawText(),
        };
    }

    private static EnvironmentDiffField ParseDiffField(JsonElement f) => new()
    {
        State = EnvironmentJson.Text(f, "state"),
        Field = EnvironmentJson.Text(f, "field"),
        Old = EnvironmentJson.Text(f, "old"),
        New = EnvironmentJson.Text(f, "new"),
    };

    private static EnvironmentDiffSummary ParseDiffSummary(JsonElement sm) => new()
    {
        Total = EnvironmentJson.Text(sm, "total"),
        Equal = EnvironmentJson.Text(sm, "equal"),
        Diff = EnvironmentJson.Text(sm, "diff"),
        State = EnvironmentJson.Text(sm, "state"),
        ChangedFields = EnvironmentJson.Text(sm, "changed_fields"),
        EffectiveChangedFields = EnvironmentJson.Text(sm, "effective_changed_fields"),
    };

    private static EnvironmentDiffView ParseDiff(JsonElement r)
    {
        var fields = new List<EnvironmentDiffField>();
        foreach (var f in EnvironmentJson.ObjectItems(r, "fields")) fields.Add(ParseDiffField(f));
        var fonts = EnvironmentJson.Object(r, "fonts");
        return new EnvironmentDiffView
        {
            Id = EnvironmentJson.Text(r, "id"),
            Equal = EnvironmentJson.Text(r, "equal"),
            IsEqual = EnvironmentJson.Truth(r, "equal"),
            DiffDigest = EnvironmentJson.Text(r, "diff_digest"),
            OldId = EnvironmentJson.Text(r, "old_id"),
            NewId = EnvironmentJson.Text(r, "new_id"),
            Fields = fields,
            FontsAdded = TextsOf(fonts, "added"),
            FontsRemoved = TextsOf(fonts, "removed"),
            FontsChanged = TextsOf(fonts, "changed"),
            Summary = EnvironmentJson.Object(r, "summary") is { } sm ? ParseDiffSummary(sm) : null,
        };
    }

    private static EnvironmentListView ParseListing(JsonElement r)
    {
        var snapshots = new List<EnvironmentSnapshotRow>();
        foreach (var s in EnvironmentJson.ObjectItems(r, "snapshots"))
        {
            snapshots.Add(new EnvironmentSnapshotRow
            {
                Id = EnvironmentJson.Text(s, "id"),
                Valid = EnvironmentJson.Text(s, "valid"),
                IssuesCount = EnvironmentJson.Text(s, "issues_count"),
                Os = EnvironmentJson.Text(s, "os"),
                Arch = EnvironmentJson.Text(s, "arch"),
                Core = EnvironmentJson.Text(s, "core"),
                Locale = EnvironmentJson.Text(s, "locale"),
                Timezone = EnvironmentJson.Text(s, "timezone"),
                FontsCount = EnvironmentJson.Text(s, "fonts_count"),
                EnvironmentDigest = EnvironmentJson.Text(s, "environment_digest"),
                Path = EnvironmentJson.Text(s, "path"),
            });
        }
        var runs = new List<EnvironmentRunRow>();
        foreach (var x in EnvironmentJson.ObjectItems(r, "runs"))
        {
            runs.Add(new EnvironmentRunRow
            {
                RunId = EnvironmentJson.Text(x, "run_id"),
                RunDir = EnvironmentJson.Text(x, "run_dir"),
                HasEnvironment = EnvironmentJson.Text(x, "has_environment"),
                Valid = EnvironmentJson.Text(x, "valid"),
                EnvironmentId = EnvironmentJson.Text(x, "environment_id"),
                EnvironmentDigest = EnvironmentJson.Text(x, "environment_digest"),
            });
        }
        var invalid = new List<EnvironmentInvalidRow>();
        foreach (var x in EnvironmentJson.ObjectItems(r, "invalid"))
        {
            invalid.Add(new EnvironmentInvalidRow
            {
                Path = EnvironmentJson.Text(x, "path"),
                Code = EnvironmentJson.Text(x, "code"),
                Message = EnvironmentJson.Text(x, "message"),
            });
        }
        return new EnvironmentListView
        {
            Root = EnvironmentJson.Text(r, "root"),
            Count = EnvironmentJson.Text(r, "count"),
            RunsCount = EnvironmentJson.Text(r, "runs_count"),
            Snapshots = snapshots,
            Runs = runs,
            Invalid = invalid,
        };
    }

    private static EnvironmentRebuildView ParseRebuild(JsonElement r)
    {
        var blockers = new List<EnvironmentBlockerView>();
        foreach (var b in EnvironmentJson.ObjectItems(r, "blockers"))
        {
            blockers.Add(new EnvironmentBlockerView
            {
                Code = EnvironmentJson.Text(b, "code"),
                Path = EnvironmentJson.Text(b, "path"),
                Message = EnvironmentJson.Text(b, "message"),
                Fix = EnvironmentJson.Text(b, "fix"),
            });
        }
        return new EnvironmentRebuildView
        {
            Id = EnvironmentJson.Text(r, "id"),
            Classification = EnvironmentJson.Text(r, "classification"),
            Verdict = EnvironmentJson.Text(r, "verdict"),
            ReportDigest = EnvironmentJson.Text(r, "report_digest"),
            Environment = EnvironmentJson.Object(r, "environment") is { } e ? ParseRebuildEnvironment(e) : null,
            Blockers = blockers,
        };
    }

    private static EnvironmentRebuildEnvironment ParseRebuildEnvironment(JsonElement e)
    {
        EnvironmentRebuildDiff? diff = null;
        if (EnvironmentJson.Object(e, "diff") is { } d
            && EnvironmentJson.Property(d, "fields") is { } fields
            && fields.ValueKind == JsonValueKind.Array)
        {
            var list = new List<EnvironmentDiffField>();
            foreach (var f in fields.EnumerateArray())
                if (f.ValueKind == JsonValueKind.Object) list.Add(ParseDiffField(f));
            diff = new EnvironmentRebuildDiff
            {
                Fields = list,
                DiffDigest = EnvironmentJson.Text(d, "diff_digest"),
                SummaryText = EnvironmentJson.Text(d, "summary"),
            };
        }
        return new EnvironmentRebuildEnvironment
        {
            Comparison = EnvironmentJson.Text(e, "comparison"),
            EffectiveChangedFields = EnvironmentJson.Text(e, "effective_changed_fields"),
            Reason = EnvironmentJson.Text(e, "reason"),
            Baseline = EnvironmentJson.Object(e, "baseline") is { } b ? ParseFingerprint(b) : null,
            Rebuild = EnvironmentJson.Object(e, "rebuild") is { } rb ? ParseFingerprint(rb) : null,
            Diff = diff,
        };
    }
}
