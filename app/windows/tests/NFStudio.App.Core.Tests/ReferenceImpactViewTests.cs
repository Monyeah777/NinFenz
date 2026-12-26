using NFStudio.App.Core.Domain.ReferenceImpact;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>A-02：ReferenceImpactPage typed view / parser / 文案 / ViewModel 边界单测（不依赖 core/UI）。</summary>
internal static class ReferenceImpactViewTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            CoreUxTextTestCatalog.InstallZh();
            ReportAndText(check);
            AffectedAndLocations(check);
            Locate(check);
            Save(check);
            Verify(check);
            EdgeCases(check);
            ViewModelShape(check);
        }
        catch (Exception ex)
        {
            check(false, "ReferenceImpactViewTests crashed: " + ex.Message);
        }
    }

    private static CoreResponse Resp(string resultJson) =>
        CoreResponse.Parse("{\"ok\":true,\"exit\":0,\"result\":" + resultJson + "}");

    private static void Eq(Action<bool, string> check, string actual, string expected, string label) =>
        check(actual == expected, label + (actual == expected ? "" : " | actual=" + actual.Replace("\n", "\\n")));

    private const string ReportJson = """
        {
          "report_digest": "rd0123456789abcdef0123456789abcdef",
          "target": {"kind": "module", "id": "mod-alpha"},
          "summary": {"affected_objects": 3, "locations": 4, "unresolved": 1, "possible_missing": 2,
            "by_kind": {"module": 1, "asset": "2", "flag": true}},
          "index": {"index_digest": "idx-1", "files_scanned": 12, "objects_scanned": 34, "edges_scanned": 56},
          "coverage": {"scope": "data_root", "complete": true,
            "scanned_by_kind": {"module": 5, "asset": "x"},
            "not_scanned_kinds": ["workbench", "domain_pack"],
            "failures": [1, 2], "unsupported_shapes": [{}], "warnings": [1, 2, 3]},
          "unresolved": [
            {"source_kind": "document", "source_id": "doc-1", "path": "docs/a.md", "reason": "missing_source",
             "possible_missing": true, "raw": "0123456789abcdefXYZ", "fix": "补文档"},
            "skip-me"
          ],
          "affected": [
            {"kind": "module", "id": "mod-beta", "revision": 3, "state": "released", "locations_count": 2,
             "address": "nf://module/mod-beta@3", "locator": "module:mod-beta", "source_file": "modules/mod-beta.json",
             "locations": [
               {"path": "slots.0.body", "via": "ref", "relation": "direct", "json_pointer": "/slots/0/body",
                "locator": "nf://module/mod-alpha#/slots/0/body", "value": "see mod-beta",
                "source_digest": "s0123456789abcdef0123456789abcdef", "evidence_digest": "e0123456789abcdef0123456789abcdef",
                "through": {"kind": "template", "id": "tpl-1"}},
               "skip-location",
               {"path": "slots.1.body", "via": "ref2", "relation": "transitive", "locator": "nf://module/mod-alpha#/slots/1/body",
                "through": "not-object"}
             ]},
            {"kind": "asset", "id": "asset-1", "revision": null, "state": "", "locations_count": 0, "address": "",
             "locator": "path:assets/a.json#/x", "locations": []},
            "junk-affected"
          ]
        }
        """;

    private const string LocateOkJson = """
        {"ok": true, "source_kind": "order", "source_id": "ORD-1", "file": "orders/ORD-1.json",
         "json_pointer": "/slots/0/body", "value_digest": "vd-1", "address": "nf://order/ORD-1@2", "value": "pay"}
        """;

    private const string LocateFailJson = """
        {"ok": false, "issues": [{"code": "NF-REF-013", "path": "/x", "message": "bad locator", "fix": "换一个"}]}
        """;

    private const string SaveJson = """
        {"report_id": "ref_0123456789abcdef", "saved": {"path": "reference-reports/ref_x.json",
         "bytes": 1234, "sha256": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"},
         "already_saved": false, "report_digest": "rd-1"}
        """;

    private const string VerifyFreshJson = """
        {"verdict": "fresh", "ok": true, "digest_match": true, "stale": false,
         "report_digest": "rd-1", "computed_report_digest": "rd-1", "saved_index_digest": "idx-1", "current_index_digest": "idx-1",
         "issues": [{"code": "NF-REF-014", "path": "/x", "message": "m", "fix": "f"}, "skip"],
         "current": {"schema": "nf-reference-impact/1", "report_digest": "rd-1",
           "summary": {"affected_objects": 2}, "affected": [], "target": {"kind": "module", "id": "x"}}}
        """;

    private const string VerifyStaleJson = """
        {"verdict": "stale", "ok": false, "digest_match": true, "stale": true,
         "report_digest": "rd-1", "computed_report_digest": "rd-2", "saved_index_digest": "idx-1", "current_index_digest": "idx-2",
         "current": {"schema": "nf-reference-impact/1", "summary": {"affected_objects": 5}, "report_digest": "rd-3",
           "affected": [{"kind": "module", "id": "m", "locations": []}]}}
        """;

    private static void ReportAndText(Action<bool, string> check)
    {
        var r = ReferenceImpactParser.Report(Resp(ReportJson));
        check(r is not null, "report parses");
        if (r is null) return;
        Eq(check, r.TargetKind, "module", "report target kind");
        Eq(check, r.TargetId, "mod-alpha", "report target id");
        Eq(check, r.ReportDigest, "rd0123456789abcdef0123456789abcdef", "report digest raw");
        Eq(check, r.Summary.AffectedObjects, "3", "summary affected_objects text");
        Eq(check, r.Summary.Locations, "4", "summary locations text");
        Eq(check, r.Summary.Unresolved, "1", "summary unresolved text");
        Eq(check, r.Summary.PossibleMissing, "2", "summary possible_missing text");
        check(r.Summary.ByKind.Count == 3, "by_kind keeps all entries");
        Eq(check, r.Summary.ByKind[0].Key + "=" + r.Summary.ByKind[0].Value, "module=1", "by_kind number value");
        Eq(check, r.Summary.ByKind[1].Key + "=" + r.Summary.ByKind[1].Value, "asset=2", "by_kind string value");
        Eq(check, r.Summary.ByKind[2].Key + "=" + r.Summary.ByKind[2].Value, "flag=true", "by_kind bool value");
        Eq(check, r.Index.IndexDigest, "idx-1", "index digest");
        Eq(check, r.Index.FilesScanned, "12", "index files");
        Eq(check, r.Index.ObjectsScanned, "34", "index objects");
        Eq(check, r.Index.EdgesScanned, "56", "index edges");
        Eq(check, r.Coverage.Scope, "data_root", "coverage scope");
        Eq(check, r.Coverage.Complete, "true", "coverage complete");
        check(r.Coverage.ScannedByKind.Count == 2, "scanned_by_kind keeps all entries");
        Eq(check, r.Coverage.NotScannedKinds.Count == 2 ? string.Join(",", r.Coverage.NotScannedKinds) : "?", "workbench,domain_pack", "not_scanned_kinds text");
        check(r.Coverage.FailureCount == 2 && r.Coverage.UnsupportedShapeCount == 1 && r.Coverage.WarningCount == 3, "coverage raw array counts");
        check(r.Unresolved.Count == 1, "unresolved skips non-object entries");
        var u = r.Unresolved[0];
        Eq(check, u.SourceKind + ":" + u.SourceId, "document:doc-1", "unresolved source");
        Eq(check, u.PossibleMissing, "true", "unresolved possible_missing text");
        Eq(check, ReferenceImpactText.ShortDigest(u.Raw), "0123456789abcdef…", "ShortDigest truncates raw at 16");
        Eq(check, ReferenceImpactText.ShortDigest("0123456789abcdef"), "0123456789abcdef", "ShortDigest 16 stays whole");

        Eq(check, ReferenceImpactText.Summary(r),
            "受影响对象 3 · 位置 4 · unresolved 1 · possible_missing 2 · 按类型：module=1 asset=2 flag=true",
            "summary copy");
        Eq(check, ReferenceImpactText.Digest(r),
            "report_digest=rd0123456789abcdef0123456789abcdef · index_digest=idx-1 · files=12 objects=34 edges=56",
            "digest copy");
        Eq(check, ReferenceImpactText.Coverage(r),
            "scope=data_root · complete=true · 已扫：module:5 asset:x · 未扫：workbench,domain_pack · failures=2 · unsupported_shapes=1 · warnings=3",
            "coverage copy");
        Eq(check, ReferenceImpactText.Unresolved(u),
            "? document:doc-1 path=docs/a.md reason=missing_source possible_missing=true raw=0123456789abcdef… · fix=补文档",
            "unresolved copy");
        Eq(check, ReferenceImpactText.LookupStatus(r),
            "查询完成（只读）：module:mod-alpha · report_digest=rd0123456789abcdef0123456789abcdef",
            "lookup status copy");
    }

    private static void AffectedAndLocations(Action<bool, string> check)
    {
        var r = ReferenceImpactParser.Report(Resp(ReportJson));
        check(r is not null, "report parses for affected");
        if (r is null) return;
        check(r.AffectedTotal == 3, "affected total is raw array length");
        check(r.Affected.Count == 2, "affected skips non-object entries");
        var a = r.Affected[0];
        Eq(check, a.Kind, "module", "affected kind");
        Eq(check, a.Id, "mod-beta", "affected id");
        Eq(check, a.Revision, "3", "affected revision text");
        check(a.HasRevision, "numeric revision counts as present");
        Eq(check, a.State, "released", "affected state");
        Eq(check, a.LocationsCount, "2", "affected locations_count text");
        Eq(check, a.Address, "nf://module/mod-beta@3", "affected address");
        Eq(check, a.Locator, "module:mod-beta", "affected locator");
        Eq(check, a.SourceFile, "modules/mod-beta.json", "affected source_file");
        check(a.Locations.Count == 2, "affected locations skip non-object entries");
        check(a.HasTransitiveLocation, "transitive relation detected among locations");
        Eq(check, a.Locations[0].Path, "slots.0.body", "location path");
        Eq(check, a.Locations[0].Relation, "direct", "location relation");
        check(a.Locations[0].Through is not null, "object through parsed");
        var through = a.Locations[0].Through;
        Eq(check, through is null ? "?" : through.Kind + ":" + through.Id, "template:tpl-1", "through kind:id");
        check(a.Locations[1].Through is null, "non-object through becomes null");
        var b = r.Affected[1];
        Eq(check, b.Revision, "", "null revision text");
        check(!b.HasRevision, "null revision not present");
        check(!b.HasTransitiveLocation, "no locations means no transitive");
        Eq(check, ReferenceImpactText.Affected(a, true),
            "[module] mod-beta@r3 · state=released · 2 处 · 含转导(transitive) · nf://module/mod-beta@3",
            "affected line transitive");
        Eq(check, ReferenceImpactText.Affected(b, false),
            "[asset] asset-1 · state=- · 0 处 · 直接(direct) · path:assets/a.json#/x",
            "affected line direct locator fallback");
        Eq(check, ReferenceImpactText.AffectedCount(2, 3), "显示 2 / 总 3 个受影响对象", "filter count copy");
        Eq(check, ReferenceImpactText.AffectedDetail(a, 2),
            "已选受影响对象 module:mod-beta；位置 2 处。选一个位置后点「跳转到受影响对象 / 字段」。",
            "affected detail copy");
        Eq(check, ReferenceImpactText.Location(a.Locations[0]),
            "slots.0.body · via=ref · relation=direct · through=template:tpl-1 · pointer=/slots/0/body · locator=nf://module/mod-alpha#/slots/0/body",
            "location line with through");
        Eq(check, ReferenceImpactText.Location(a.Locations[1]),
            "slots.1.body · via=ref2 · relation=transitive · pointer= · locator=nf://module/mod-alpha#/slots/1/body",
            "location line without through");
        Eq(check, ReferenceImpactText.LocationDetail(a.Locations[0]),
            "path=slots.0.body · via=ref · relation=direct · value=see mod-beta · source_digest=s0123456789abcde… · evidence_digest=e0123456789abcde…；可点「跳转」或「复制 locator」。",
            "location detail copy");
    }

    private static void Locate(Action<bool, string> check)
    {
        var ok = ReferenceImpactParser.Locate(Resp(LocateOkJson));
        check(ok is not null && ok.Ok, "locate ok parsed");
        if (ok is null) return;
        Eq(check, ok.SourceKind + ":" + ok.SourceId, "order:ORD-1", "locate source");
        Eq(check, ok.File, "orders/ORD-1.json", "locate file");
        Eq(check, ok.JsonPointer, "/slots/0/body", "locate json pointer");
        Eq(check, ok.ValueDigest, "vd-1", "locate value digest");
        Eq(check, ok.Address, "nf://order/ORD-1@2", "locate address");
        Eq(check, ok.Value, "pay", "locate value");
        check(ok.Issues.Count == 0 && ok.FirstIssue is null, "locate ok has no issues");
        Eq(check, ReferenceImpactText.LocateSucceeded(ok),
            "已定位 order:ORD-1 · orders/ORD-1.json · pointer=/slots/0/body · value_digest=vd-1 · address=nf://order/ORD-1@2 · value=pay",
            "locate success copy");

        var fallback = ReferenceImpactParser.Locate(Resp("{\"ok\":true,\"source_kind\":\"document\",\"source_id\":\"d1\",\"file\":\"docs/d.md\"}"));
        check(fallback is not null && fallback.Address == "", "locate without address parsed");
        if (fallback is not null)
            Eq(check, ReferenceImpactText.LocateSucceeded(fallback),
                "已定位 document:d1 · docs/d.md · pointer= · value_digest= · address=(path_fallback) · value=",
                "locate success copy without address");
        Eq(check, ReferenceImpactText.LocateDocumentSuffix(""),
            " · 文档块/字段已按 locator 校验；V6-07 地址 (无，path_fallback) 可在 IADE 文档页打开。",
            "document suffix without address");
        Eq(check, ReferenceImpactText.LocateDocumentSuffix("nf://doc/d1"),
            " · 文档块/字段已按 locator 校验；V6-07 地址 nf://doc/d1 可在 IADE 文档页打开。",
            "document suffix with address");
        Eq(check, ReferenceImpactText.LocatePathFallbackSuffix,
            " · 该源 kind 无 V6-07 顶层地址，用 path_fallback 文件+JSON Pointer 定位（上方已校验）。",
            "path fallback suffix");
        Eq(check, ReferenceImpactText.LocateSourceMissingSuffix("/root/a.json"), " · 源文件不在盘：/root/a.json", "order missing suffix");
        Eq(check, ReferenceImpactText.LocateOrderStatus("/root/a.json"), "打开受影响生产单（字段位置见上方 pointer）：/root/a.json", "order status copy");

        var bad = ReferenceImpactParser.Locate(Resp(LocateFailJson));
        check(bad is not null && !bad.Ok, "locate failure parsed");
        if (bad is null) return;
        check(bad.FirstIssue is not null, "failure first object issue parsed");
        Eq(check, bad.FirstIssue is null ? "?" : bad.FirstIssue.Code, "NF-REF-013", "failure issue code");
        Eq(check, ReferenceImpactText.LocateFailed(bad.FirstIssue),
            "定位失败（NF-REF-013）：bad locator · 修复：换一个", "locate failure copy");
        check(bad.Issues.Count == 1, "failure issues object-only");

        var firstNonObject = ReferenceImpactParser.Locate(Resp("{\"ok\":false,\"issues\":[\"junk\",{\"code\":\"C\",\"message\":\"M\",\"fix\":\"F\"}]}"));
        check(firstNonObject is not null && firstNonObject.FirstIssue is null, "first issue only when issues[0] is object");
        if (firstNonObject is not null)
        {
            check(firstNonObject.Issues.Count == 1, "object-only issues still collected");
            Eq(check, ReferenceImpactText.LocateFailed(firstNonObject.FirstIssue), "定位失败（）： · 修复：", "locate failure copy without first object");
        }
        var noIssues = ReferenceImpactParser.Locate(Resp("{\"ok\":false}"));
        check(noIssues is not null && noIssues.FirstIssue is null, "missing issues -> null first issue");
        if (noIssues is not null) Eq(check, ReferenceImpactText.LocateFailed(noIssues.FirstIssue), "定位失败（）： · 修复：", "locate failure copy without issues");
        var stringTrue = ReferenceImpactParser.Locate(Resp("{\"ok\":\"TRUE\"}"));
        check(stringTrue is not null && stringTrue.Ok, "Truth accepts string true (PageUi.Truth parity)");
        var numberTrue = ReferenceImpactParser.Locate(Resp("{\"ok\":1}"));
        check(numberTrue is not null && !numberTrue.Ok, "Truth rejects number 1");
    }

    private static void Save(Action<bool, string> check)
    {
        var sv = ReferenceImpactParser.Save(Resp(SaveJson));
        check(sv is not null, "save parsed");
        if (sv is null) return;
        Eq(check, sv.ReportId, "ref_0123456789abcdef", "save report id");
        check(sv.Saved is not null, "saved object parsed");
        Eq(check, sv.Saved?.Path ?? "?", "reference-reports/ref_x.json", "saved path");
        Eq(check, sv.Saved?.Bytes ?? "?", "1234", "saved bytes text");
        Eq(check, sv.AlreadySaved, "false", "save already_saved text");
        Eq(check, sv.ReportDigest, "rd-1", "save report digest");
        Eq(check, ReferenceImpactText.SaveResult(sv),
            "已保存 ref_0123456789abcdef → reference-reports/ref_x.json · 1234 bytes · sha256=0123456789abcdef… · already_saved=false · report_digest=rd-1",
            "save result copy");
        Eq(check, ReferenceImpactText.SaveStatus, "保存完成；可点「复核报告」确认报告是否仍然有效。", "save status copy");

        var bare = ReferenceImpactParser.Save(Resp("{\"report_id\":\"ref_1\"}"));
        check(bare is not null && bare.Saved is null, "missing saved -> null saved view");
        if (bare is not null)
            Eq(check, ReferenceImpactText.SaveResult(bare), "已保存 ref_1 →  ·  bytes · sha256= · already_saved= · report_digest=", "save result copy without saved object");
        Eq(check, ReferenceImpactText.ShortDigest(""), "", "ShortDigest empty");
    }

    private static void Verify(Action<bool, string> check)
    {
        var fresh = ReferenceImpactParser.Verify(Resp(VerifyFreshJson));
        check(fresh is not null, "verify fresh parsed");
        if (fresh is null) return;
        Eq(check, fresh.Verdict, "fresh", "verify verdict");
        Eq(check, fresh.Ok, "true", "verify ok text");
        Eq(check, fresh.DigestMatch, "true", "verify digest_match text");
        Eq(check, fresh.Stale, "false", "verify stale text");
        check(!fresh.StaleTruth, "verify stale truth false");
        Eq(check, fresh.ReportDigest, "rd-1", "verify report digest");
        Eq(check, fresh.ComputedReportDigest, "rd-1", "verify computed digest");
        Eq(check, fresh.SavedIndexDigest, "idx-1", "verify saved index digest");
        Eq(check, fresh.CurrentIndexDigest, "idx-1", "verify current index digest");
        Eq(check, ReferenceImpactText.Verify(fresh),
            "verdict=fresh · ok=true · digest_match=true · stale=false\nreport_digest=rd-1 · computed=rd-1\nindex_digest saved=idx-1 · current=idx-1\n! NF-REF-014 /x: m · fix=f",
            "verify copy with issues");
        check(fresh.Issues.Count == 1, "verify issues skip non-object");
        check(fresh.Current is not null, "current report parsed when schema matches");
        Eq(check, fresh.Current?.Summary.AffectedObjects ?? "?", "2", "current affected_objects");
        Eq(check, fresh.Current?.ReportDigest ?? "?", "rd-1", "current report digest");
        Eq(check, fresh.Current?.TargetKind ?? "?", "module", "current target kind");
        if (fresh.Current is not null)
        {
            Eq(check, ReferenceImpactText.Verify(fresh) + ReferenceImpactText.VerifyCurrentSuffix(fresh.Current),
                "verdict=fresh · ok=true · digest_match=true · stale=false\nreport_digest=rd-1 · computed=rd-1\nindex_digest saved=idx-1 · current=idx-1\n! NF-REF-014 /x: m · fix=f\n当前重算：affected_objects=2 · report_digest=rd-1",
                "verify copy with current suffix");
        }

        var stale = ReferenceImpactParser.Verify(Resp(VerifyStaleJson));
        check(stale is not null && stale.StaleTruth, "stale truth parsed");
        if (stale is not null)
        {
            Eq(check, stale.Stale, "true", "stale text");
            check(stale.Current is not null && stale.Current.Affected.Count == 1, "stale current report view parsed");
            Eq(check, stale.Current?.Summary.AffectedObjects ?? "?", "5", "stale current affected_objects");
            Eq(check, ReferenceImpactText.Verify(stale),
                "verdict=stale · ok=false · digest_match=true · stale=true\nreport_digest=rd-1 · computed=rd-2\nindex_digest saved=idx-1 · current=idx-2",
                "verify stale copy without issues");
            Eq(check, ReferenceImpactText.StaleRefreshedStatus,
                "旧报告 stale：已用当前重算结果刷新列表（旧报告仍保留在盘，不再当作当前结论）。", "stale refreshed status copy");
        }
        var stringStale = ReferenceImpactParser.Verify(Resp("{\"stale\":\"TRUE\"}"));
        check(stringStale is not null && stringStale.StaleTruth, "stale Truth accepts string TRUE");
        var falseStale = ReferenceImpactParser.Verify(Resp("{\"stale\":\"false\"}"));
        check(falseStale is not null && !falseStale.StaleTruth, "stale Truth rejects string false");
        var otherSchema = ReferenceImpactParser.Verify(Resp("{\"verdict\":\"fresh\",\"current\":{\"schema\":\"nf-other/1\",\"summary\":{\"affected_objects\":9}}}"));
        check(otherSchema is not null && otherSchema.Current is null, "current only when schema matches");
        if (otherSchema is not null)
            Eq(check, ReferenceImpactText.Verify(otherSchema),
                "verdict=fresh · ok= · digest_match= · stale=\nreport_digest= · computed=\nindex_digest saved= · current=", "verify copy for sparse result");
        var nonObjectCurrent = ReferenceImpactParser.Verify(Resp("{\"stale\":true,\"current\":[1,2]}"));
        check(nonObjectCurrent is not null && nonObjectCurrent.Current is null, "non-object current -> null current");
    }

    private static void EdgeCases(Action<bool, string> check)
    {
        var empty = ReferenceImpactParser.Report(Resp("{}"));
        check(empty is not null, "empty object report parses");
        if (empty is not null)
        {
            Eq(check, ReferenceImpactText.Summary(empty), "受影响对象  · 位置  · unresolved  · possible_missing  · 按类型：（无）", "empty summary copy");
            Eq(check, ReferenceImpactText.Digest(empty), "report_digest= · index_digest= · files= objects= edges=", "empty digest copy");
            Eq(check, ReferenceImpactText.Coverage(empty), "scope= · complete= · 已扫： · 未扫： · failures=0 · unsupported_shapes=0 · warnings=0", "empty coverage copy");
            Eq(check, ReferenceImpactText.LookupStatus(empty), "查询完成（只读）：: · report_digest=", "empty lookup status copy");
            Eq(check, ReferenceImpactText.AffectedCount(0, 0), "显示 0 / 总 0 个受影响对象", "empty filter count copy");
            check(empty.Affected.Count == 0 && empty.AffectedTotal == 0 && empty.Unresolved.Count == 0, "empty report collections");
        }
        var generated = ReferenceImpactParser.Report(Resp("{\"summary\":{\"by_kind\":[1,2]},\"coverage\":{\"not_scanned_kinds\":\"x\",\"failures\":{}},\"affected\":{\"x\":1}}"));
        check(generated is not null, "malformed containers still parse");
        if (generated is not null)
        {
            check(generated.Summary.ByKind.Count == 0, "non-object by_kind yields no entries");
            check(generated.Coverage.NotScannedKinds.Count == 0, "non-array not_scanned_kinds yields no items");
            check(generated.Coverage.FailureCount == 0, "non-array failures yields zero count");
            check(generated.Affected.Count == 0 && generated.AffectedTotal == 0, "non-array affected yields empty");
        }
        foreach (var json in new[] { "[]", "\"x\"", "null", "5", "true" })
        {
            check(ReferenceImpactParser.Report(Resp(json)) is null, "non-object report result -> null: " + json);
            check(ReferenceImpactParser.Locate(Resp(json)) is null, "non-object locate result -> null: " + json);
            check(ReferenceImpactParser.Save(Resp(json)) is null, "non-object save result -> null: " + json);
            check(ReferenceImpactParser.Verify(Resp(json)) is null, "non-object verify result -> null: " + json);
        }
        var noResult = CoreResponse.Parse("{\"ok\":false,\"exit\":1}");
        check(ReferenceImpactParser.Report(noResult) is null && ReferenceImpactParser.Locate(noResult) is null, "missing result -> null");
        check(ReferenceImpactParser.Save(noResult) is null && ReferenceImpactParser.Verify(noResult) is null, "missing result -> null (save/verify)");
        check(ReferenceImpactParser.ReportFromElement(null) is null, "ReportFromElement null -> null");
        check(ReferenceImpactJson.Truth(null) == false, "Truth null false");
        check(ReferenceImpactJson.NodeText(null) == "", "NodeText null empty");
        var emptyRevision = ReferenceImpactParser.Report(Resp("{\"affected\":[{\"kind\":\"module\",\"id\":\"m\",\"revision\":\"\"}]}"));
        check(emptyRevision is not null && emptyRevision.Affected.Count == 1 && emptyRevision.Affected[0].HasRevision, "empty-string revision still present");
        if (emptyRevision is not null)
            Eq(check, ReferenceImpactText.Affected(emptyRevision.Affected[0], false), "[module] m@r · state=- ·  处 · 直接(direct) · ", "empty revision and missing fields copy");
    }

    private static void ViewModelShape(Action<bool, string> check)
    {
        var vm = new ReferenceImpactPageViewModel(new ReferenceImpactService(null!, "root-x"));
        Eq(check, vm.Root, "root-x", "view model Root forwards service");
        check(typeof(ReferenceImpactCall<ReferenceImpactReportView>).IsGenericType, "typed call wrapper exists");
    }
}
