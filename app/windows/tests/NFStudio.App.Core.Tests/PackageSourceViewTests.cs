using System.Text.Json;
using NFStudio.App.Core.Domain.PackageSource;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>A-02：PackageSourcePage typed view parser / 边界文案语义单测（不依赖 core/UI）。</summary>
internal static class PackageSourceViewTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            TextSemantics(check);
            SourceList(check);
            SourceListShapes(check);
            InstalledList(check);
            Detail(check);
            DetailShapes(check);
            Verify(check);
            Operation(check);
            Audit(check);
            Boundaries(check);
            CallRecord(check);
        }
        catch (Exception ex)
        {
            check(false, "PackageSourceViewTests crashed: " + ex.Message);
        }
    }

    private static CoreResponse Resp(string resultJson)
    {
        var envelope = "{\"ok\":true,\"exit\":0,\"result\":" + resultJson + "}";
        return CoreResponse.Parse(envelope);
    }

    private static void TextSemantics(Action<bool, string> check)
    {
        using var doc = JsonDocument.Parse("{\"s\":\"hi\",\"n\":12.5,\"b\":true,\"z\":null,\"o\":{\"a\":1},\"a\":[1,2],\"e\":\"\"}");
        var e = doc.RootElement;
        check(PackageSourceText.Str(e, "s") == "hi", "text string raw");
        check(PackageSourceText.Str(e, "n") == "12.5", "text number compact");
        check(PackageSourceText.Str(e, "b") == "true", "text bool lowercase");
        check(PackageSourceText.Str(e, "z") == "", "text json null empty");
        check(PackageSourceText.Str(e, "missing") == "", "text missing empty");
        check(PackageSourceText.Str(e, "e") == "", "text empty string");
        check(PackageSourceText.Str(e, "o") == "{\"a\":1}", "text object compact json");
        check(PackageSourceText.Str(e, "a") == "[1,2]", "text array compact json");
        check(PackageSourceText.NodeText(null) == "", "NodeText null empty");

        using var objs = JsonDocument.Parse("{\"a\":[{\"id\":\"x\"},7,{\"id\":\"y\"}],\"o\":{},\"s\":\"x\"}");
        check(PackageSourceText.ArrayCount(objs.RootElement, "a") == 3, "array count raw includes non-object");
        check(PackageSourceText.ArrayCount(objs.RootElement, "o") == 0, "array count non-array is 0");
        check(PackageSourceText.ArrayCount(objs.RootElement, "missing") == 0, "array count missing is 0");
        var list = PackageSourceText.ObjectItems(objs.RootElement, "a");
        check(list.Count == 2, "object items skip non-object");
        check(PackageSourceText.Str(list[1], "id") == "y", "object item field read");
        check(PackageSourceText.Obj(objs.RootElement, "o") is not null, "Obj object present");
        check(PackageSourceText.Obj(objs.RootElement, "s") is null, "Obj string is null");
        check(PackageSourceText.Str((JsonElement?)null, "x") == "", "Str null parent empty");

        using var bools = JsonDocument.Parse("{\"t\":true,\"f\":false,\"s\":\"true\",\"n\":1,\"z\":null}");
        check(PackageSourceText.StrictBool(bools.RootElement, "t"), "StrictBool true");
        check(!PackageSourceText.StrictBool(bools.RootElement, "f"), "StrictBool false");
        check(!PackageSourceText.StrictBool(bools.RootElement, "s"), "StrictBool string true is false");
        check(!PackageSourceText.StrictBool(bools.RootElement, "n"), "StrictBool number is false");
        check(!PackageSourceText.StrictBool(bools.RootElement, "z"), "StrictBool null is false");
        check(!PackageSourceText.StrictBool(bools.RootElement, "missing"), "StrictBool missing is false");

        using var strs = JsonDocument.Parse("{\"s\":\"v\",\"n\":1,\"b\":true,\"z\":null,\"e\":\"\"}");
        check(PackageSourceText.StringValue(strs.RootElement, "s") == "v", "StringValue string");
        check(PackageSourceText.StringValue(strs.RootElement, "e") == "", "StringValue empty string");
        check(PackageSourceText.StringValue(strs.RootElement, "n") is null, "StringValue number null");
        check(PackageSourceText.StringValue(strs.RootElement, "b") is null, "StringValue bool null");
        check(PackageSourceText.StringValue(strs.RootElement, "z") is null, "StringValue json null null");
        check(PackageSourceText.StringValue(strs.RootElement, "missing") is null, "StringValue missing null");

        using var raws = JsonDocument.Parse("{\"a\":[\"1.0\",\"2.0\"],\"s\":\"v\",\"z\":null,\"n\":3}");
        check(PackageSourceText.RawOr(raws.RootElement, "a", "[]") == "[\"1.0\",\"2.0\"]", "RawOr array compact");
        check(PackageSourceText.RawOr(raws.RootElement, "s", "[]") == "\"v\"", "RawOr string keeps quotes");
        check(PackageSourceText.RawOr(raws.RootElement, "z", "[]") == "[]", "RawOr json null fallback");
        check(PackageSourceText.RawOr(raws.RootElement, "missing", "[]") == "[]", "RawOr missing fallback");
        check(PackageSourceText.RawOr(raws.RootElement, "n", "[]") == "3", "RawOr number");
    }

    private static void SourceList(Action<bool, string> check)
    {
        var view = PackageSourceViewParser.SourceList(Resp("""
            {
              "schema": "nf-package-source/1",
              "source": {"kind":"folder","location":"/src","digest":"sd","trust_root_digest":null},
              "source_digest": "sd-1234567890abcdefXYZ",
              "packages": [
                {"id":"demo","version":"1.2.3","kind":"domain-pack","digest":"d0123456789abcdef0123",
                 "source_path":"demo/nf-package.json","valid":true,"installable":false,
                 "signature":{"status":"unknown","signer":null,"fingerprint":"f0123456789abcdef0123","trust_root_digest":null,"reason":""}},
                {"id":"signed","version":"2.0.0","kind":"template","digest":"x","source_path":"s/nf-package.json","valid":true,"installable":true,
                 "signature":{"status":"verified","signer":"alice","fingerprint":"short","trust_root_digest":"rootdigest","reason":"trusted"}},
                7,
                {"id":"nosig","version":"0.1","kind":"k","digest":"d","source_path":"p","valid":"true","installable":1}
              ],
              "invalid": [{"source_path":"bad/x","message":"缺字段"},42,{"source_path":"bad/y","message":"坏 JSON"}]
            }
            """));
        check(view is not null, "source list parsed");
        if (view is null) return;
        check(view.Source.Kind == "folder" && view.Source.Location == "/src" && view.Source.Digest == "sd", "source list source ref");
        check(view.SourceDigest == "sd-1234567890abcdefXYZ", "source list source_digest");
        check(view.PackagesCount == 4, "source list packages raw count includes non-object");
        check(view.InvalidCount == 3, "source list invalid raw count includes non-object");
        check(view.Packages.Count == 3, "source list package objects only");
        check(view.Invalid.Count == 2, "source list invalid objects only");
        var first = view.Packages[0];
        check(first.Id == "demo" && first.Version == "1.2.3" && first.Kind == "domain-pack", "source list package identity");
        check(first.Digest == "d0123456789abcdef0123" && first.SourcePath == "demo/nf-package.json", "source list package digest/path");
        check(first.Signature is { Status: "unknown", Signer: "", Fingerprint: "f0123456789abcdef0123", TrustRootDigest: "", Reason: "" }, "source list signature nulls empty");
        check(first.Valid == "true" && first.Installable == "false", "source list bool texts lowercase");
        check(view.Packages[1].Signature is { Status: "verified", Signer: "alice", Fingerprint: "short", TrustRootDigest: "rootdigest", Reason: "trusted" }, "source list signature fields");
        check(view.Packages[2].Signature is null, "source list missing signature is null");
        check(view.Packages[2].Valid == "true" && view.Packages[2].Installable == "1", "source list string/number display text");
        check(view.Invalid[0].SourcePath == "bad/x" && view.Invalid[0].Message == "缺字段", "source list invalid entry");
        check(view.Invalid[1].SourcePath == "bad/y" && view.Invalid[1].Message == "坏 JSON", "source list invalid skipped non-object");
    }

    private static void SourceListShapes(Action<bool, string> check)
    {
        var view = PackageSourceViewParser.SourceList(Resp("{\"source\":\"nope\",\"packages\":\"nope\",\"invalid\":null}"));
        check(view is not null, "source list non-object fields still object");
        if (view is null) return;
        check(view.Source.Kind == "" && view.Source.Location == "" && view.Source.Digest == "", "source list source non-object empty ref");
        check(view.Packages.Count == 0 && view.Invalid.Count == 0, "source list non-array lists empty");
        check(view.PackagesCount == 0 && view.InvalidCount == 0, "source list non-array counts 0");
        check(view.SourceDigest == "", "source list missing digest empty");

        var empty = PackageSourceViewParser.SourceList(Resp("{}"));
        check(empty is not null && empty.Packages.Count == 0 && empty.Source.Kind == "", "source list empty object defaults");
    }

    private static void InstalledList(Action<bool, string> check)
    {
        var view = PackageSourceViewParser.InstalledList(Resp("""
            {
              "schema": "nf-package-installed-list/1",
              "installed": [
                {"id":"demo","version":"1.0.0","state":"installed","origin":"v6-20","managed":true,"install_id":"pki_1","digest":"d1","path":"packages/store/pki_1",
                 "signature":{"status":"verified","signer":"alice","fingerprint":"fp","trust_root_digest":"rd","reason":"ok"}},
                {"id":"ext","version":"0.9","state":"installed","origin":"v6-17","managed":false,"install_id":null,"digest":"d2","path":"packages/x","signature":null},
                "junk"
              ],
              "upgrades": [
                {"id":"demo","from_version":"1.0.0","to_version":"2.0.0","release_version":2,"to_digest":"d3","installable":true,"signature_status":"verified"},
                null,
                {"id":"other","from_version":"0.1","to_version":"0.2","release_version":3,"to_digest":"d4","installable":false,"signature_status":"unknown"}
              ],
              "invalid": [{"source_path":"bad","message":"x"}]
            }
            """));
        check(view is not null, "installed list parsed");
        if (view is null) return;
        check(view.InstalledCount == 3 && view.UpgradesCount == 3, "installed list raw counts include non-objects");
        check(view.Installed.Count == 2 && view.Upgrades.Count == 2, "installed list object entries only");
        var first = view.Installed[0];
        check(first.Id == "demo" && first.Version == "1.0.0" && first.State == "installed", "installed item identity");
        check(first.Origin == "v6-20" && first.Managed == "true" && first.InstallId == "pki_1", "installed item flags");
        check(first.Digest == "d1" && first.Path == "packages/store/pki_1", "installed item digest/path");
        check(first.Signature is { Status: "verified", Signer: "alice", Fingerprint: "fp", TrustRootDigest: "rd", Reason: "ok" }, "installed item signature");
        check(view.Installed[1].Managed == "false" && view.Installed[1].InstallId == "" && view.Installed[1].Signature is null, "installed item nulls empty");
        var up = view.Upgrades[0];
        check(up.Id == "demo" && up.FromVersion == "1.0.0" && up.ToVersion == "2.0.0", "upgrade item versions");
        check(up.ReleaseVersion == "2" && up.ToDigest == "d3" && up.Installable == "true" && up.SignatureStatus == "verified", "upgrade item fields");
        check(view.Upgrades[1].Installable == "false" && view.Upgrades[1].SignatureStatus == "unknown", "upgrade item second");

        var empty = PackageSourceViewParser.InstalledList(Resp("{}"));
        check(empty is not null && empty.InstalledCount == 0 && empty.Upgrades.Count == 0, "installed list empty defaults");
    }

    private static void Detail(Action<bool, string> check)
    {
        var response = Resp("""
            {
              "schema": "nf-package-detail/1", "found": true, "context": "source",
              "package": {"id":"demo","kind":"domain-pack","version":"1.2.3","digest":"d","tree_digest":"t","release_version":4,"title":"Example","license":"MIT","created_at":"2026-01-01T00:00:00Z"},
              "source": {"kind":"folder","location":"/src","digest":"sd","trust_root_digest":"tr"},
              "source_path": "demo/nf-package.json", "valid": true, "installable": true, "installed_versions": ["1.0.0","1.1.0"], "upgrade_available": true,
              "signature": {"status":"verified","signer":"alice","fingerprint":"fp","trust_root_digest":"tr","reason":"ok"},
              "files": [{"path":"a.txt","sha256":"aa","size":12},null,{"path":"b.txt","sha256":"bb","size":0}],
              "issues": [{"code":"NF-PKG-1","path":"$.x","message":"m","fix":"f"},5],
              "record": {"id":"pki_1","install_digest":"idg","installed":{"state":"installed","at":"2026-01-02","by":"agent","path":"packages/store/pki_1"}}
            }
            """);
        var view = PackageSourceViewParser.SourceShow(response);
        check(view is not null, "detail parsed");
        if (view is null) return;
        check(view.Found && view.Context == "source", "detail found/context");
        check(view.Package.Id == "demo" && view.Package.Version == "1.2.3" && view.Package.Kind == "domain-pack", "detail package identity");
        check(view.Package.ReleaseVersion == "4" && view.Package.Digest == "d" && view.Package.TreeDigest == "t", "detail package digests");
        check(view.Package.Title == "Example" && view.Package.License == "MIT" && view.Package.CreatedAt == "2026-01-01T00:00:00Z", "detail package meta");
        check(view.Source.Kind == "folder" && view.Source.Location == "/src" && view.Source.Digest == "sd", "detail source");
        check(view.SourcePath == "demo/nf-package.json", "detail source_path");
        check(view.Valid == "true" && view.Installable == "true" && view.UpgradeAvailable == "true", "detail bool texts");
        check(view.InstalledVersionsJson == "[\"1.0.0\",\"1.1.0\"]", "detail installed_versions compact json");
        check(view.Files.Count == 2 && view.Files[0].Path == "a.txt" && view.Files[0].Sha256 == "aa" && view.Files[0].Size == "12", "detail files skip non-object");
        check(view.Files[1].Path == "b.txt" && view.Files[1].Size == "0", "detail file size number text");
        check(view.Issues.Count == 1 && view.Issues[0].Code == "NF-PKG-1" && view.Issues[0].Path == "$.x" && view.Issues[0].Message == "m" && view.Issues[0].Fix == "f", "detail issues skip non-object");
        check(view.Signature is { Status: "verified", Signer: "alice", Fingerprint: "fp", TrustRootDigest: "tr", Reason: "ok" }, "detail signature");
        check(view.Record is { Id: "pki_1", InstallDigest: "idg", State: "installed", InstalledAt: "2026-01-02", By: "agent", Path: "packages/store/pki_1" }, "detail record installed fields");

        var shown = PackageSourceViewParser.Show(response);
        check(shown is not null && shown.Found && shown.Package.Id == "demo" && shown.Record is not null, "installed show uses same detail parser");
    }

    private static void DetailShapes(Action<bool, string> check)
    {
        var notFound = PackageSourceViewParser.SourceShow(Resp("{\"found\":false,\"context\":\"installed\",\"package\":null,\"source\":null,\"installed_versions\":[],\"files\":[],\"issues\":[],\"record\":null}"));
        check(notFound is not null && !notFound.Found && notFound.Context == "installed", "detail not found");
        if (notFound is not null)
        {
            check(notFound.Package.Id == "" && notFound.Source.Kind == "" && notFound.Signature is null, "detail not found defaults");
            check(notFound.Record is null && notFound.InstalledVersionsJson == "[]", "detail not found record/versions");
        }

        var stringFound = PackageSourceViewParser.Show(Resp("{\"found\":\"true\",\"context\":\"c\"}"));
        check(stringFound is not null && !stringFound.Found, "detail found only strict json bool");

        var sparseRecord = PackageSourceViewParser.Show(Resp("{\"found\":true,\"record\":{\"id\":\"r\"},\"installed_versions\":null}"));
        check(sparseRecord is not null && sparseRecord.Record is { Id: "r", State: "", InstalledAt: "", By: "", Path: "", InstallDigest: "" }, "detail record missing installed fields empty");
        check(sparseRecord is not null && sparseRecord.InstalledVersionsJson == "[]", "detail json null installed_versions fallback");
        check(sparseRecord is not null && sparseRecord.Package.Id == "" && sparseRecord.Files.Count == 0 && sparseRecord.Signature is null, "detail sparse defaults");

        var weird = PackageSourceViewParser.Show(Resp("{\"found\":true,\"installed_versions\":\"v1\",\"files\":{\"x\":1},\"issues\":\"x\"}"));
        check(weird is not null && weird.InstalledVersionsJson == "\"v1\"", "detail installed_versions non-array raw json");
        check(weird is not null && weird.Files.Count == 0 && weird.Issues.Count == 0, "detail non-array files/issues empty");

        var empty = PackageSourceViewParser.Show(Resp("{}"));
        check(empty is not null && !empty.Found && empty.Context == "" && empty.Package.Kind == "", "detail empty object defaults");
    }

    private static void Verify(Action<bool, string> check)
    {
        var view = PackageSourceViewParser.Verify(Resp("""
            {
              "schema": "nf-package-verify/1", "ok": false, "verdict": "unverified", "target": "installed", "digest": "d",
              "checks": {"manifest":true,"files":true,"tree":true,"record":null,"signature":false},
              "signature": {"status":"unknown","signer":null,"fingerprint":null,"trust_root_digest":null,"reason":"no_trust_root"},
              "issues": [{"code":"NF-PKG-006","path":"$.signature","message":"未验证","fix":"提供信任根"},7]
            }
            """));
        check(view is not null, "verify parsed");
        if (view is null) return;
        check(view.Target == "installed" && view.Verdict == "unverified" && view.Ok == "false" && view.Digest == "d", "verify scalars");
        check(view.Checks.Manifest == "true" && view.Checks.Files == "true" && view.Checks.Tree == "true", "verify checks bool texts");
        check(view.Checks.Record == "" && view.Checks.Signature == "false", "verify checks record null empty");
        check(view.Signature is { Status: "unknown", Signer: "", Fingerprint: "", TrustRootDigest: "", Reason: "no_trust_root" }, "verify signature");
        check(view.Issues.Count == 1 && view.Issues[0].Code == "NF-PKG-006" && view.Issues[0].Path == "$.signature" && view.Issues[0].Message == "未验证" && view.Issues[0].Fix == "提供信任根", "verify issues");

        var empty = PackageSourceViewParser.Verify(Resp("{}"));
        check(empty is not null && empty.Checks.Manifest == "" && empty.Checks.Signature == "" && empty.Issues.Count == 0 && empty.Signature is null, "verify empty defaults");
        check(empty is not null && empty.Target == "" && empty.Verdict == "" && empty.Ok == "", "verify empty scalar defaults");
    }

    private static void Operation(Action<bool, string> check)
    {
        var install = PackageSourceViewParser.Operation(Resp("""
            {
              "schema": "nf-package-operation/1", "action": "install", "ok": true, "id": "demo", "version": "1.2.3", "from_version": null, "already": false,
              "record": {"id":"pki_1","install_digest":"idg","installed":{"state":"installed","path":"packages/store/pki_1"}},
              "removed": null,
              "audit": {"action":"install","at":"2026-01-01","by":"agent","event_digest":"ev1","package":{"id":"demo","version":"1.2.3","digest":"d"}},
              "warnings": [{"code":"NF-PKG-020","path":"$.sig","message":"msg","fix":"fix"},1],
              "dependents": [], "local_repo": {"schema":"x"},
              "lock_advisory": {"changed":false,"message":"旧单与旧锁不变"}
            }
            """));
        check(install is not null, "install operation parsed");
        if (install is null) return;
        check(install.Action == "install" && install.Ok == "true" && install.Id == "demo" && install.Version == "1.2.3", "install scalar fields");
        check(install.FromVersion == "" && install.Already == "false", "install null from_version empty / already text");
        check(install.Record is { Id: "pki_1", State: "installed", Path: "packages/store/pki_1", InstallDigest: "idg" }, "install record");
        check(install.Removed is null, "install removed null");
        check(install.LocalRepo is null, "install local_repo object does not yield string");
        check(install.LockAdvisory.Changed == "false" && install.LockAdvisory.Message == "旧单与旧锁不变", "install lock advisory");
        check(install.Warnings.Count == 1 && install.Warnings[0].Code == "NF-PKG-020" && install.Warnings[0].Message == "msg" && install.Warnings[0].Fix == "fix", "install warnings skip non-object");
        check(install.Dependents.Count == 0, "install dependents empty");
        check(install.Audit is { EventDigest: "ev1", At: "2026-01-01", By: "agent", Action: "install", PackageId: "demo", PackageVersion: "1.2.3", PackageDigest: "d" }, "install audit event");

        var uninstall = PackageSourceViewParser.Operation(Resp("""
            {
              "action": "uninstall", "ok": true, "id": "demo", "version": "1.2.3", "from_version": null, "already": false,
              "record": null,
              "removed": {"install_id":"pki_1","path":"packages/store/pki_1","record_path":"packages/installed/pki_1.json"},
              "local_repo": "packages/local_repo/index.json",
              "warnings": [],
              "dependents": [{"id":"other","version":"0.2"},"junk",{"id":"third","version":"3"}],
              "audit": {"event_digest":"ev2","at":"t","by":"agent"},
              "lock_advisory": {"changed":false,"message":"m"}
            }
            """));
        check(uninstall is not null, "uninstall operation parsed");
        if (uninstall is null) return;
        check(uninstall.Record is null, "uninstall record null");
        check(uninstall.Removed is { InstallId: "pki_1", Path: "packages/store/pki_1", RecordPath: "packages/installed/pki_1.json" }, "uninstall removed fields");
        check(uninstall.LocalRepo == "packages/local_repo/index.json", "uninstall local_repo string kept");
        check(uninstall.Dependents.Count == 2 && uninstall.Dependents[0].Id == "other" && uninstall.Dependents[0].Version == "0.2" && uninstall.Dependents[1].Id == "third" && uninstall.Dependents[1].Version == "3", "uninstall dependents skip non-object");
        check(uninstall.Audit is { EventDigest: "ev2", At: "t", By: "agent", Action: "", PackageId: "" }, "uninstall audit sparse");

        var upgrade = PackageSourceViewParser.Operation(Resp("{\"action\":\"upgrade\",\"ok\":true,\"id\":\"demo\",\"version\":\"2.0.0\",\"from_version\":\"1.0.0\",\"already\":false,\"local_repo\":false,\"lock_advisory\":{\"changed\":false,\"message\":\"m\"}}"));
        check(upgrade is not null && upgrade.Action == "upgrade" && upgrade.FromVersion == "1.0.0" && upgrade.Version == "2.0.0", "upgrade fields");
        check(upgrade is not null && upgrade.LocalRepo is null, "local_repo bool does not yield string");
        check(upgrade is not null && upgrade.Record is null && upgrade.Removed is null && upgrade.Audit is null && upgrade.Dependents.Count == 0 && upgrade.Warnings.Count == 0, "upgrade sparse optionals null");

        var sparse = PackageSourceViewParser.Operation(Resp("{}"));
        check(sparse is not null && sparse.Action == "" && sparse.Ok == "" && sparse.LockAdvisory.Changed == "" && sparse.LockAdvisory.Message == "", "operation empty defaults");
        check(sparse is not null && sparse.Record is null && sparse.Removed is null && sparse.LocalRepo is null && sparse.Audit is null, "operation empty optionals null");
    }

    private static void Audit(Action<bool, string> check)
    {
        var list = PackageSourceViewParser.Audit(Resp("""
            {
              "schema": "nf-package-audit-list/1", "count": 3,
              "events": [
                {"action":"install","install_id":"pki_1","at":"t1","by":"agent","event_digest":"ev1",
                 "package":{"id":"demo","version":"1.2.3","digest":"d0123456789abcdef"},
                 "signature":{"status":"verified","signer":"alice","fingerprint":"fp","trust_root_digest":"rd"}},
                "junk",
                {"action":"uninstall","install_id":"pki_2","at":"t2","by":"agent","event_digest":"ev2","package":null,"signature":null}
              ]
            }
            """));
        check(list is not null, "audit parsed");
        if (list is null) return;
        check(list.CountText == "3", "audit count number text");
        check(list.Events.Count == 2, "audit events skip non-object");
        var first = list.Events[0];
        check(first.Action == "install" && first.InstallId == "pki_1" && first.PackageId == "demo" && first.PackageVersion == "1.2.3" && first.PackageDigest == "d0123456789abcdef", "audit event fields");
        check(first.At == "t1" && first.By == "agent" && first.EventDigest == "ev1", "audit event time/by/digest");
        check(first.Signature is { Status: "verified", Signer: "alice", Fingerprint: "fp", TrustRootDigest: "rd", Reason: "" }, "audit event signature");
        check(list.Events[1].PackageId == "" && list.Events[1].PackageVersion == "" && list.Events[1].PackageDigest == "" && list.Events[1].Signature is null, "audit event null package/signature empty");

        var empty = PackageSourceViewParser.Audit(Resp("{}"));
        check(empty is not null && empty.CountText == "" && empty.Events.Count == 0, "audit empty defaults");
    }

    private static void Boundaries(Action<bool, string> check)
    {
        var entries = new (string name, Func<CoreResponse, object?> parse)[]
        {
            ("SourceList", r => PackageSourceViewParser.SourceList(r)),
            ("InstalledList", r => PackageSourceViewParser.InstalledList(r)),
            ("SourceShow", r => PackageSourceViewParser.SourceShow(r)),
            ("Show", r => PackageSourceViewParser.Show(r)),
            ("Verify", r => PackageSourceViewParser.Verify(r)),
            ("Operation", r => PackageSourceViewParser.Operation(r)),
            ("Audit", r => PackageSourceViewParser.Audit(r)),
        };
        foreach (var (name, parse) in entries)
        {
            check(parse(Resp("null")) is null, name + " null result is null");
            check(parse(Resp("[1,2]")) is null, name + " array result is null");
            check(parse(Resp("\"text\"")) is null, name + " scalar result is null");
            check(parse(Resp("3")) is null, name + " number result is null");
            check(parse(new CoreResponse(false, 1, null, null)) is null, name + " missing result is null");
            check(parse(Resp("{}")) is not null, name + " empty object result parsed");
            check(parse(Resp("{\"x\":{\"nested\":[1,2]}}")) is not null, name + " unknown fields parsed");
        }
    }

    private static void CallRecord(Action<bool, string> check)
    {
        var response = Resp("{}");
        var value = new PackageSourceListView();
        var call = new PackageSourceCall<PackageSourceListView>(value, response);
        check(ReferenceEquals(call.Value, value) && ReferenceEquals(call.Response, response), "typed call keeps value and original CoreResponse");
        var missing = new PackageSourceCall<PackageSourceListView>(null, response);
        check(missing.Value is null && ReferenceEquals(missing.Response, response), "typed call allows null value");
        foreach (var name in new[] { "SourceList", "Installed", "SourceShow", "Show", "Verify", "Install", "Upgrade", "Uninstall", "Audit" })
            check(typeof(PackageSourcePageViewModel).GetMethod(name) is not null, "view model exposes " + name);
    }
}
