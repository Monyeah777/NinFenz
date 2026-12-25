using System.Text.Json;
using NFStudio.CoreClient;
using static NFStudio.App.Core.Domain.PackageSource.PackageSourceText;

namespace NFStudio.App.Core.Domain.PackageSource;

/// <summary>A-02：PackageSourceService 的 CoreResponse → typed view 的唯一边界。
/// Result 为空/不是 JSON 对象/不可解析返回 null（页面按旧逻辑回退 Err 文案）；
/// 字段级缺失/类型不符按旧 S 与旧页面的对象/数组判型、TryGetValue 语义降级为默认值。</summary>
public static class PackageSourceViewParser
{
    private static T? Read<T>(CoreResponse response, Func<JsonElement, T> parse) where T : class
    {
        var raw = response.Result?.ToJsonString();
        if (string.IsNullOrEmpty(raw)) return null;
        try
        {
            using var doc = JsonDocument.Parse(raw);
            if (doc.RootElement.ValueKind != JsonValueKind.Object) return null;
            return parse(doc.RootElement);
        }
        catch (JsonException) { return null; }
        catch (NotSupportedException) { return null; }
    }

    public static PackageSourceListView? SourceList(CoreResponse response) => Read(response, ParseSourceList);
    public static PackageSourceInstalledListView? InstalledList(CoreResponse response) => Read(response, ParseInstalledList);
    public static PackageSourceDetailView? SourceShow(CoreResponse response) => Read(response, ParseDetail);
    public static PackageSourceDetailView? Show(CoreResponse response) => Read(response, ParseDetail);
    public static PackageSourceVerifyView? Verify(CoreResponse response) => Read(response, ParseVerify);
    public static PackageSourceOperationView? Operation(CoreResponse response) => Read(response, ParseOperation);
    public static PackageSourceAuditListView? Audit(CoreResponse response) => Read(response, ParseAuditList);

    private static PackageSourceSignature ParseSignature(JsonElement e) => new()
    {
        Status = Str(e, "status"),
        Signer = Str(e, "signer"),
        Fingerprint = Str(e, "fingerprint"),
        TrustRootDigest = Str(e, "trust_root_digest"),
        Reason = Str(e, "reason"),
    };

    private static PackageSourceSignature? SignatureOf(JsonElement? parent) =>
        Obj(parent, "signature") is { } sig ? ParseSignature(sig) : null;

    private static PackageSourceRef ParseRef(JsonElement? e) =>
        e is { } x && x.ValueKind == JsonValueKind.Object
            ? new PackageSourceRef { Kind = Str(x, "kind"), Location = Str(x, "location"), Digest = Str(x, "digest") }
            : new PackageSourceRef();

    private static PackageSourceIssue ParseIssue(JsonElement e) => new()
    {
        Code = Str(e, "code"),
        Path = Str(e, "path"),
        Message = Str(e, "message"),
        Fix = Str(e, "fix"),
    };

    private static PackageSourceListView ParseSourceList(JsonElement e)
    {
        var packages = new List<PackageSourcePackageItem>();
        foreach (var item in ObjectItems(e, "packages"))
        {
            packages.Add(new PackageSourcePackageItem
            {
                Id = Str(item, "id"),
                Version = Str(item, "version"),
                Kind = Str(item, "kind"),
                Digest = Str(item, "digest"),
                SourcePath = Str(item, "source_path"),
                Signature = SignatureOf(item),
                Valid = Str(item, "valid"),
                Installable = Str(item, "installable"),
            });
        }
        var invalid = new List<PackageSourceInvalidEntry>();
        foreach (var item in ObjectItems(e, "invalid"))
            invalid.Add(new PackageSourceInvalidEntry(Str(item, "source_path"), Str(item, "message")));
        return new PackageSourceListView
        {
            Source = ParseRef(Obj(e, "source")),
            SourceDigest = Str(e, "source_digest"),
            PackagesCount = ArrayCount(e, "packages"),
            InvalidCount = ArrayCount(e, "invalid"),
            Packages = packages,
            Invalid = invalid,
        };
    }

    private static PackageSourceInstalledListView ParseInstalledList(JsonElement e)
    {
        var installed = new List<PackageSourceInstalledItem>();
        foreach (var item in ObjectItems(e, "installed"))
        {
            installed.Add(new PackageSourceInstalledItem
            {
                Id = Str(item, "id"),
                Version = Str(item, "version"),
                State = Str(item, "state"),
                Origin = Str(item, "origin"),
                Managed = Str(item, "managed"),
                InstallId = Str(item, "install_id"),
                Digest = Str(item, "digest"),
                Signature = SignatureOf(item),
                Path = Str(item, "path"),
            });
        }
        var upgrades = new List<PackageSourceUpgradeItem>();
        foreach (var item in ObjectItems(e, "upgrades"))
        {
            upgrades.Add(new PackageSourceUpgradeItem
            {
                Id = Str(item, "id"),
                FromVersion = Str(item, "from_version"),
                ToVersion = Str(item, "to_version"),
                ReleaseVersion = Str(item, "release_version"),
                ToDigest = Str(item, "to_digest"),
                Installable = Str(item, "installable"),
                SignatureStatus = Str(item, "signature_status"),
            });
        }
        return new PackageSourceInstalledListView
        {
            InstalledCount = ArrayCount(e, "installed"),
            UpgradesCount = ArrayCount(e, "upgrades"),
            Installed = installed,
            Upgrades = upgrades,
        };
    }

    private static PackageSourceManifest ParseManifest(JsonElement e)
    {
        if (Obj(e, "package") is not { } p) return new PackageSourceManifest();
        return new PackageSourceManifest
        {
            Id = Str(p, "id"),
            Version = Str(p, "version"),
            Kind = Str(p, "kind"),
            ReleaseVersion = Str(p, "release_version"),
            Digest = Str(p, "digest"),
            TreeDigest = Str(p, "tree_digest"),
            Title = Str(p, "title"),
            License = Str(p, "license"),
            CreatedAt = Str(p, "created_at"),
        };
    }

    private static List<PackageSourceFile> ParseFiles(JsonElement e)
    {
        var files = new List<PackageSourceFile>();
        foreach (var item in ObjectItems(e, "files"))
        {
            files.Add(new PackageSourceFile
            {
                Path = Str(item, "path"),
                Sha256 = Str(item, "sha256"),
                Size = Str(item, "size"),
            });
        }
        return files;
    }

    private static List<PackageSourceIssue> ParseIssues(JsonElement e)
    {
        var issues = new List<PackageSourceIssue>();
        foreach (var item in ObjectItems(e, "issues")) issues.Add(ParseIssue(item));
        return issues;
    }

    private static PackageSourceRecord? ParseRecord(JsonElement e)
    {
        if (Obj(e, "record") is not { } r) return null;
        var inst = Obj(r, "installed");
        return new PackageSourceRecord
        {
            Id = Str(r, "id"),
            State = Str(inst, "state"),
            InstallDigest = Str(r, "install_digest"),
            InstalledAt = Str(inst, "at"),
            By = Str(inst, "by"),
            Path = Str(inst, "path"),
        };
    }

    private static PackageSourceDetailView ParseDetail(JsonElement e) => new()
    {
        Found = StrictBool(e, "found"),
        Context = Str(e, "context"),
        Package = ParseManifest(e),
        Source = ParseRef(Obj(e, "source")),
        SourcePath = Str(e, "source_path"),
        Valid = Str(e, "valid"),
        Installable = Str(e, "installable"),
        InstalledVersionsJson = RawOr(e, "installed_versions", "[]"),
        UpgradeAvailable = Str(e, "upgrade_available"),
        Signature = SignatureOf(e),
        Files = ParseFiles(e),
        Issues = ParseIssues(e),
        Record = ParseRecord(e),
    };

    private static PackageSourceVerifyView ParseVerify(JsonElement e)
    {
        var checks = new PackageSourceVerifyChecks();
        if (Obj(e, "checks") is { } c)
        {
            checks = new PackageSourceVerifyChecks
            {
                Manifest = Str(c, "manifest"),
                Files = Str(c, "files"),
                Tree = Str(c, "tree"),
                Record = Str(c, "record"),
                Signature = Str(c, "signature"),
            };
        }
        var issues = new List<PackageSourceIssue>();
        foreach (var item in ObjectItems(e, "issues")) issues.Add(ParseIssue(item));
        return new PackageSourceVerifyView
        {
            Target = Str(e, "target"),
            Verdict = Str(e, "verdict"),
            Ok = Str(e, "ok"),
            Checks = checks,
            Signature = SignatureOf(e),
            Digest = Str(e, "digest"),
            Issues = issues,
        };
    }

    private static PackageSourceAuditEvent ParseAuditEvent(JsonElement e)
    {
        var pkg = Obj(e, "package");
        return new PackageSourceAuditEvent
        {
            Action = Str(e, "action"),
            InstallId = Str(e, "install_id"),
            PackageId = Str(pkg, "id"),
            PackageVersion = Str(pkg, "version"),
            PackageDigest = Str(pkg, "digest"),
            Signature = SignatureOf(e),
            At = Str(e, "at"),
            By = Str(e, "by"),
            EventDigest = Str(e, "event_digest"),
        };
    }

    private static PackageSourceOperationView ParseOperation(JsonElement e)
    {
        var advisory = new PackageSourceLockAdvisory();
        if (Obj(e, "lock_advisory") is { } adv)
            advisory = new PackageSourceLockAdvisory { Changed = Str(adv, "changed"), Message = Str(adv, "message") };
        PackageSourceOperationRecord? record = null;
        if (Obj(e, "record") is { } rec)
        {
            var inst = Obj(rec, "installed");
            record = new PackageSourceOperationRecord
            {
                Id = Str(rec, "id"),
                State = Str(inst, "state"),
                Path = Str(inst, "path"),
                InstallDigest = Str(rec, "install_digest"),
            };
        }
        PackageSourceRemoved? removed = null;
        if (Obj(e, "removed") is { } rem)
            removed = new PackageSourceRemoved
            {
                InstallId = Str(rem, "install_id"),
                Path = Str(rem, "path"),
                RecordPath = Str(rem, "record_path"),
            };
        var warnings = new List<PackageSourceIssue>();
        foreach (var item in ObjectItems(e, "warnings")) warnings.Add(ParseIssue(item));
        var dependents = new List<PackageSourcePackageRef>();
        foreach (var item in ObjectItems(e, "dependents"))
            dependents.Add(new PackageSourcePackageRef(Str(item, "id"), Str(item, "version")));
        return new PackageSourceOperationView
        {
            Action = Str(e, "action"),
            Ok = Str(e, "ok"),
            Id = Str(e, "id"),
            Version = Str(e, "version"),
            FromVersion = Str(e, "from_version"),
            Already = Str(e, "already"),
            LockAdvisory = advisory,
            Record = record,
            Removed = removed,
            LocalRepo = StringValue(e, "local_repo"),
            Warnings = warnings,
            Dependents = dependents,
            Audit = Obj(e, "audit") is { } audit ? ParseAuditEvent(audit) : null,
        };
    }

    private static PackageSourceAuditListView ParseAuditList(JsonElement e)
    {
        var events = new List<PackageSourceAuditEvent>();
        foreach (var item in ObjectItems(e, "events")) events.Add(ParseAuditEvent(item));
        return new PackageSourceAuditListView
        {
            CountText = Str(e, "count"),
            Events = events,
        };
    }
}
