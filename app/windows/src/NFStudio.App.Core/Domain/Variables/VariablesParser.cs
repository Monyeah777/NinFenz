using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.Variables;

/// <summary>A-02：VariablesService 的 CoreResponse -> typed view 的唯一边界。
/// 形状不符（result 不是 JSON 对象/不可解析）返回 null，由页面沿用旧的通用 Err 文案；
/// 字段级读取与旧页面的 S / as 对象 / is 数组 容错语义一致，非对象数组条目按旧展示跳过。</summary>
public static class VariablesViewParser
{
    public static VariableManifestView? Manifest(CoreResponse response)
    {
        var root = VariablesJson.Root(response);
        return root is { } r ? ParseManifest(r) : null;
    }

    public static VariableListView? Listing(CoreResponse response)
    {
        var root = VariablesJson.Root(response);
        return root is { } r ? ParseListing(r) : null;
    }

    public static VariableUsageView? Usage(CoreResponse response)
    {
        var root = VariablesJson.Root(response);
        return root is { } r ? ParseUsage(r) : null;
    }

    public static VariableAuditView? Audit(CoreResponse response)
    {
        var root = VariablesJson.Root(response);
        return root is { } r ? ParseAudit(r) : null;
    }

    public static VariableReceiptView? Receipt(CoreResponse response)
    {
        var root = VariablesJson.Root(response);
        if (root is not { } r) return null;
        return new VariableReceiptView
        {
            Action = VariablesJson.Text(r, "action"),
            Id = VariablesJson.Text(r, "id"),
            Changed = VariablesJson.Text(r, "changed"),
            Already = VariablesJson.Text(r, "already"),
            Revision = VariablesJson.Text(r, "revision"),
            VariablesDigest = VariablesJson.Text(r, "variables_digest"),
            Manifest = VariablesJson.Object(r, "manifest") is { } manifest ? ParseManifest(manifest) : null,
        };
    }

    private static VariableManifestView ParseManifest(JsonElement r)
    {
        var variables = new List<VariableEntryView>();
        var count = 0;
        if (VariablesJson.Property(r, "variables") is { } array && array.ValueKind == JsonValueKind.Array)
        {
            foreach (var item in array.EnumerateArray())
            {
                count++;
                if (item.ValueKind == JsonValueKind.Object) variables.Add(ParseVariable(item));
            }
        }
        return new VariableManifestView
        {
            Id = VariablesJson.Text(r, "id"),
            Schema = VariablesJson.Text(r, "schema"),
            VariablesDigest = VariablesJson.Text(r, "variables_digest"),
            CapturedAt = VariablesJson.Text(r, "captured_at"),
            Revision = VariablesJson.Text(r, "revision"),
            VariableCount = count,
            Variables = variables,
        };
    }

    private static VariableEntryView ParseVariable(JsonElement v)
    {
        var usedBy = new List<VariableUsedByView>();
        var hasUsedBy = false;
        if (VariablesJson.Property(v, "used_by") is { } array && array.ValueKind == JsonValueKind.Array)
        {
            hasUsedBy = true;
            foreach (var item in array.EnumerateArray())
                usedBy.Add(item.ValueKind == JsonValueKind.Object ? ParseUsedBy(item) : new VariableUsedByView());
        }
        return new VariableEntryView
        {
            Name = VariablesJson.Text(v, "name"),
            Value = VariablesJson.Text(v, "value"),
            Kind = VariablesJson.Text(v, "kind"),
            Frozen = VariablesJson.Text(v, "frozen"),
            Source = VariablesJson.Text(v, "source"),
            Timezone = VariablesJson.Text(v, "timezone"),
            Seed = VariablesJson.OptionalText(v, "seed"),
            Draw = VariablesJson.OptionalText(v, "draw"),
            Env = VariablesJson.Text(v, "env"),
            HasUsedBy = hasUsedBy,
            UsedBy = usedBy,
        };
    }

    private static VariableUsedByView ParseUsedBy(JsonElement e) => new()
    {
        IsObject = true,
        Slot = VariablesJson.Text(e, "slot"),
        Path = VariablesJson.Text(e, "path"),
        Artifact = VariablesJson.Text(e, "artifact"),
        Anchor = VariablesJson.Text(e, "anchor"),
    };

    private static VariableListView ParseListing(JsonElement r)
    {
        var snapshots = new List<VariableSnapshotRow>();
        foreach (var x in VariablesJson.ObjectItems(r, "snapshots")) snapshots.Add(ParseSnapshot(x));
        var runs = new List<VariableRunRow>();
        foreach (var x in VariablesJson.ObjectItems(r, "runs")) runs.Add(ParseRun(x));
        var invalid = new List<VariableInvalidRow>();
        foreach (var x in VariablesJson.ObjectItems(r, "invalid")) invalid.Add(ParseInvalid(x));
        return new VariableListView
        {
            Root = VariablesJson.Text(r, "root"),
            Count = VariablesJson.Text(r, "count"),
            ActiveId = VariablesJson.Text(r, "active_id"),
            ActiveValid = VariablesJson.Text(r, "active_valid"),
            RunsCount = VariablesJson.Text(r, "runs_count"),
            Snapshots = snapshots,
            Runs = runs,
            Invalid = invalid,
        };
    }

    private static VariableSnapshotRow ParseSnapshot(JsonElement s) => new()
    {
        Id = VariablesJson.Text(s, "id"),
        Valid = VariablesJson.Text(s, "valid"),
        IssuesCount = VariablesJson.Text(s, "issues_count"),
        Revision = VariablesJson.Text(s, "revision"),
        FrozenAll = VariablesJson.Text(s, "frozen_all"),
        VariablesDigest = VariablesJson.Text(s, "variables_digest"),
        Path = VariablesJson.Text(s, "path"),
    };

    private static VariableRunRow ParseRun(JsonElement r) => new()
    {
        RunId = VariablesJson.Text(r, "run_id"),
        RunDir = VariablesJson.Text(r, "run_dir"),
        HasRuntimeVariables = VariablesJson.Text(r, "has_runtime_variables"),
        Valid = VariablesJson.Text(r, "valid"),
        VariablesId = VariablesJson.Text(r, "variables_id"),
        VariablesDigest = VariablesJson.Text(r, "variables_digest"),
    };

    private static VariableInvalidRow ParseInvalid(JsonElement x) => new()
    {
        Path = VariablesJson.Text(x, "path"),
        Code = VariablesJson.Text(x, "code"),
        Message = VariablesJson.Text(x, "message"),
    };

    private static VariableUsageView ParseUsage(JsonElement r)
    {
        var locations = new List<VariableLocationView>();
        foreach (var l in VariablesJson.ObjectItems(r, "locations")) locations.Add(ParseLocation(l));
        return new VariableUsageView
        {
            Id = VariablesJson.Text(r, "id"),
            ArtifactChecked = VariablesJson.Text(r, "artifact_checked"),
            Summary = VariablesJson.Text(r, "summary"),
            Locations = locations,
        };
    }

    private static VariableLocationView ParseLocation(JsonElement l)
    {
        var resolved = VariablesJson.Property(l, "resolved");
        var hasResolved = resolved is not null && resolved.Value.ValueKind is not (JsonValueKind.Null or JsonValueKind.Undefined);
        return new VariableLocationView
        {
            Variable = VariablesJson.Text(l, "variable"),
            Value = VariablesJson.Text(l, "value"),
            Slot = VariablesJson.Text(l, "slot"),
            Path = VariablesJson.Text(l, "path"),
            Artifact = VariablesJson.Text(l, "artifact"),
            Anchor = VariablesJson.Text(l, "anchor"),
            HasResolved = hasResolved,
            ResolvedIsTrue = VariablesJson.Truth(resolved),
            Reason = VariablesJson.Text(l, "reason"),
            ArtifactPath = VariablesJson.Text(l, "artifact_path"),
        };
    }

    private static VariableAuditView ParseAudit(JsonElement r)
    {
        var matches = new List<VariableAuditMatchView>();
        foreach (var m in VariablesJson.ObjectItems(r, "matches"))
        {
            matches.Add(new VariableAuditMatchView
            {
                Declared = VariablesJson.Truth(m, "declared"),
                Variable = VariablesJson.Text(m, "variable"),
                Artifact = VariablesJson.Text(m, "artifact"),
                Occurrences = VariablesJson.Text(m, "occurrences"),
            });
        }
        var issues = new List<VariableAuditIssueView>();
        foreach (var i in VariablesJson.ObjectItems(r, "issues"))
        {
            issues.Add(new VariableAuditIssueView
            {
                Code = VariablesJson.Text(i, "code"),
                Message = VariablesJson.Text(i, "message"),
                Fix = VariablesJson.Text(i, "fix"),
            });
        }
        return new VariableAuditView
        {
            Id = VariablesJson.Text(r, "id"),
            Verdict = VariablesJson.Text(r, "verdict"),
            RunDir = VariablesJson.Text(r, "run_dir"),
            Summary = VariablesJson.Object(r, "summary") is { } summary ? ParseSummary(summary) : new VariableAuditSummaryView(),
            Matches = matches,
            Issues = issues,
        };
    }

    private static VariableAuditSummaryView ParseSummary(JsonElement s) => new()
    {
        Artifacts = VariablesJson.Text(s, "artifacts"),
        Occurrences = VariablesJson.Text(s, "occurrences"),
        Reported = VariablesJson.Text(s, "reported"),
        Unreported = VariablesJson.Text(s, "unreported"),
        Unresolved = VariablesJson.Text(s, "unresolved"),
        DeclaredMissing = VariablesJson.Text(s, "declared_missing"),
    };
}
