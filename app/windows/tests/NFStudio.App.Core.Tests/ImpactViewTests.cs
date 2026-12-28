using System.Text.Json;
using NFStudio.App.Core.Domain.Impact;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>A-02：ImpactPage typed view / parser / 文案 / ViewModel 边界单测（不依赖 core/UI）。</summary>
internal static class ImpactViewTests
{
    public static void Run(Action<bool, string> check)
    {
        try
        {
            CoreUxTextTestCatalog.InstallZh();
            ReportAndText(check);
            ApplyAndText(check);
            VerifyAndList(check);
            SaveAndText(check);
            EdgeCases(check);
            ViewModelShape(check);
        }
        catch (Exception ex)
        {
            check(false, "ImpactViewTests crashed: " + ex.Message);
        }
    }

    private static CoreResponse Resp(string resultJson) =>
        CoreResponse.Parse("{\"ok\":true,\"exit\":0,\"result\":" + resultJson + "}");

    private static JsonElement El(string json) => JsonDocument.Parse(json).RootElement.Clone();

    private static void Eq(Action<bool, string> check, string actual, string expected, string label) =>
        check(actual == expected, label + (actual == expected ? "" : " | actual=" + actual.Replace("\n", "\\n")));

    private const string ReportJson = """
        {
          "schema": "nf-change-impact/1",
          "id": "imp_0123456789abcdef",
          "mode": "proposed",
          "report_digest": "4049609c5cb2471d7245bf9d7f7cf845f885a84a1557761f9ed4b78aa97db466",
          "complete": true,
          "summary": {"affected": 2, "evaluated": 3, "evaluated_leaf_affected": 1,
            "by_kind": {"source": 1, "card": 1}, "by_form": {"cards": 1, "none": 1}},
          "unaffected": {"count": 4},
          "affected": [
            {"kind": "source", "form": null, "path": "sources[src_cost]", "id": "src_cost", "unit_id": null,
             "source_id": "pt_1",
             "old_digest": "d89b7431084c57f52bea6aa6f6290ba783951ebd5ee52bea5434077b0ed51173",
             "new_digest": "def5206c7acdcdc540c1809abd8dcf3598f49053fd56f033c8ea5399abef5bc2",
             "new_digest_state": "proposed", "reason": "source_digest_changed", "rebuild_op": "projection-reproject",
             "locator": null,
             "artifact": {"kind": "projection_graph", "id": "proj_1",
               "digest": "c8016281d399116da95fbd2bf54007810f585d6f8c460eb2fe90ba1571258122",
               "path": "projections/proj_1.json"}},
            "junk",
            {"kind": "card", "form": "cards", "path": "cards[0]", "id": "card_cover", "unit_id": "cards",
             "source_id": "proj_1",
             "old_digest": "c8016281d399116da95fbd2bf54007810f585d6f8c460eb2fe90ba1571258122",
             "new_digest": null, "new_digest_state": "unknown", "reason": "upstream_source_changed",
             "rebuild_op": "card-reproject", "locator": "projection_graph:proj_1",
             "artifact": {"kind": "card_deck", "id": "deck_1", "digest": null,
               "path": "card-decks/deck_1.json"}}
          ],
          "rebuild_plan": [
            {"order": 1, "rebuild_op": "projection-reproject", "artifact": {"kind": "projection_graph", "id": "proj_1"},
             "auto": true, "affected_ids": ["source:a", "source:b"],
             "expected_digest": "c8016281d399116da95fbd2bf54007810f585d6f8c460eb2fe90ba1571258122"},
            {"order": 2, "rebuild_op": "preview-build", "artifact": {"kind": "preview", "id": "preview:proj_1"},
             "auto": false, "affected_ids": [], "expected_digest": null},
            "skip-plan"
          ],
          "warnings": [{"code": "NF-CI-043", "path": "$.change.old_digest", "message": "m1", "fix": "f1"}, "skip-warn"],
          "blockers": [{"code": "NF-CI-099", "path": "$.x", "message": "blocked", "fix": "fix-block"}]
        }
        """;

    private const string ApplyJson = """
        {
          "id": "impa_632af0de9d896c19", "applied": true, "report_id": "imp_4049609c5cb2471d",
          "result_digest": "632af0de9d896c19f1d17123ff9f51c7dc4f2b16ba9759e0a908bef2e9a9ca1f",
          "changed_artifacts": [{"id": "a"}], "untouched_count": 5,
          "ops": [
            {"rebuild_op": "projection-reproject",
             "artifact": {"kind": "projection_graph", "id": "proj_1",
               "digest_before": "c8016281d399116da95fbd2bf54007810f585d6f8c460eb2fe90ba1571258122",
               "digest_after": "e09952ebf60e495206054be9c2b09d13984f37d4295bea9ecd180906f24fa601"},
             "already": false, "changed_count": 3, "changed_ids": ["pl_1", "pl_2"], "untouched": 5},
            "skip-op"
          ],
          "not_executed": [{"rebuild_op": "preview-build"}],
          "reanalysis": {"affected": 0, "complete": true, "by_kind": {},
            "report_digest": "ca402aaeef3e69cbe5175876d122e0a3c61734feb466e818859c3474e387458b"}
        }
        """;

    private const string VerifyJson = """
        {"report_id": "imp_1", "ok": true, "valid": true, "stale": false, "digest_match": true,
         "id_match": true, "schema_ok": true, "snapshot_checked": true, "snapshot_matches": false,
         "current_snapshot_digest": null, "verify_digest": "vd",
         "issues": [{"code": "NF-CI-050"}]}
        """;

    private const string ListJson = """
        {"count": 2, "invalid": [{"path": "bad.json"}, "junk"],
         "reports": [
           {"id": "imp_1", "mode": "proposed", "valid": true, "affected": 2, "complete": true,
            "report_digest": "4049609c5cb2471d7245bf9d7f7cf845f885a84a1557761f9ed4b78aa97db466",
            "path": "impact-reports/imp_1.json"},
           "skip",
           {"id": "imp_2", "mode": "stored", "valid": false}
         ]}
        """;

    private const string SaveJson = """
        {"report_id": "imp_1", "saved": true, "already": false, "path": "impact-reports/imp_1.json",
         "report_digest": "rd"}
        """;

    private static void ReportAndText(Action<bool, string> check)
    {
        var r = ImpactParser.Report(Resp(ReportJson));
        check(r is not null, "report parses");
        if (r is null) return;
        Eq(check, r.Schema, "nf-change-impact/1", "report schema");
        Eq(check, r.Id, "imp_0123456789abcdef", "report id");
        Eq(check, r.Mode, "proposed", "report mode");
        Eq(check, r.ReportDigest, "4049609c5cb2471d7245bf9d7f7cf845f885a84a1557761f9ed4b78aa97db466", "report digest raw");
        Eq(check, r.Complete, "true", "report complete text");
        Eq(check, r.UnaffectedCount, "4", "unaffected count text");
        Eq(check, r.Summary.Affected, "2", "summary affected text");
        Eq(check, r.Summary.Evaluated, "3", "summary evaluated text");
        Eq(check, r.Summary.EvaluatedLeafAffected, "1", "summary leaf affected text");
        Eq(check, r.Summary.ByKind, "{\"source\":1,\"card\":1}", "by_kind compact ordered JSON");
        Eq(check, r.Summary.ByForm, "{\"cards\":1,\"none\":1}", "by_form compact ordered JSON");
        Eq(check, ImpactText.Summary(r),
            "影响面报告 imp_0123456789abcdef · mode=proposed · report_digest=4049609c5cb2471d7245bf9d7f7cf845f885a84a1557761f9ed4b78aa97db466" +
            " · complete=true · affected=2 evaluated=3 leaf_affected=1 unaffected=4" +
            " · by_kind={\"source\":1,\"card\":1} · by_form={\"cards\":1,\"none\":1}", "summary copy");

        check(r.Affected.Count == 2, "affected skips non-object entries");
        check(r.RebuildPlan.Count == 2, "rebuild_plan skips non-object entries");
        check(r.Warnings.Count == 1 && r.Blockers.Count == 1, "warnings/blockers skip non-object entries");

        var a = r.Affected[0];
        Eq(check, a.Kind, "source", "affected kind");
        Eq(check, a.Form, "", "null form text");
        Eq(check, a.DisplayForm, "none", "empty form display fallback");
        Eq(check, a.UnitId, "", "null unit_id text");
        Eq(check, a.Locator, "", "null locator text");
        Eq(check, a.Artifact.Kind + ":" + a.Artifact.Id, "projection_graph:proj_1", "artifact kind:id");
        Eq(check, a.Artifact.Path, "projections/proj_1.json", "artifact path");
        Eq(check, a.Artifact.Digest, "c8016281d399116da95fbd2bf54007810f585d6f8c460eb2fe90ba1571258122", "artifact digest");
        Eq(check, ImpactText.AffectedLine(a),
            "[SOURCE] form=none kind=source path=sources[src_cost] id=src_cost source=pt_1" +
            " old=d89b7431084c… → new=def5206c7acd… (proposed) reason=source_digest_changed" +
            " op=projection-reproject artifact=projection_graph:proj_1", "affected line");
        Eq(check, ImpactText.AffectedListItem(a), "[none] " + ImpactText.AffectedLine(a), "affected list item prefix");
        Eq(check, ImpactText.Detail(a),
            "选中项：form= kind=source unit_id= path=sources[src_cost] id=src_cost source_id=pt_1" +
            " old_digest=d89b7431084c57f52bea6aa6f6290ba783951ebd5ee52bea5434077b0ed51173" +
            " → new_digest=def5206c7acdcdc540c1809abd8dcf3598f49053fd56f033c8ea5399abef5bc2 (proposed)" +
            " reason=source_digest_changed rebuild_op=projection-reproject" +
            " artifact=projection_graph:proj_1" +
            " digest=c8016281d399116da95fbd2bf54007810f585d6f8c460eb2fe90ba1571258122" +
            " path=projections/proj_1.json locator=", "affected detail copy");
        Eq(check, ImpactText.SourceLocation(a.Artifact.Path, a.Locator), "projections/proj_1.json", "source location without locator");
        Eq(check, ImpactText.SourceDetail(a),
            "来源位置（source 跳转）：projections/proj_1.json · artifact=projection_graph:proj_1" +
            " · digest=c8016281d399116da95fbd2bf54007810f585d6f8c460eb2fe90ba1571258122" +
            " · 对应 projection/card/qa 页面可按该 id 打开来源制品；本页只读展示真实路径，不伪造来源", "source detail copy");
        Eq(check, ImpactText.SourceStatus(a), "已定位来源：projections/proj_1.json", "source status copy");

        var b = r.Affected[1];
        Eq(check, b.DisplayForm, "cards", "non-empty form display");
        Eq(check, ImpactText.AffectedLine(b),
            "[CARD] form=cards kind=card path=cards[0] id=card_cover source=proj_1" +
            " old=c8016281d399… → new=unknown (unknown) reason=upstream_source_changed" +
            " op=card-reproject artifact=card_deck:deck_1", "affected line with unknown digest");
        Eq(check, ImpactText.SourceLocation(b.Artifact.Path, b.Locator),
            "card-decks/deck_1.json · projection_graph:proj_1", "source location with locator");
        Eq(check, ImpactText.SourceStatus(b),
            "已定位来源：card-decks/deck_1.json · projection_graph:proj_1", "source status with locator");

        Eq(check, ImpactText.RebuildPlan(r),
            "rebuild_plan（只受影响项）：\n" +
            "#1 projection-reproject projection_graph:proj_1 auto=true affected_ids=[\"source:a\",\"source:b\"] expected=c8016281d399…\n" +
            "#2 preview-build preview:preview:proj_1 auto=false affected_ids=[] expected=unknown", "rebuild plan copy");
        Eq(check, ImpactText.Warnings(r),
            "! [warnings] NF-CI-043 path=$.change.old_digest · m1 · fix: f1\n" +
            "! [blockers] NF-CI-099 path=$.x · blocked · fix: fix-block", "warnings/blockers copy");
        Eq(check, ImpactText.PreviewStatus(r.Affected.Count),
            "已预演：2 条 affected（只读未写任何字节）；确认后再 apply", "preview status copy");
        Eq(check, ImpactText.ShownStatus(r.Id), "已显示报告 imp_0123456789abcdef（只读）", "shown status copy");
        Eq(check, ImpactText.StateTag("slot") + ImpactText.StateTag("segment") + ImpactText.StateTag("qa") +
            ImpactText.StateTag("preview") + ImpactText.StateTag("consistency") + ImpactText.StateTag("output") +
            ImpactText.StateTag("point") + ImpactText.StateTag("computed") + ImpactText.StateTag("dataset") +
            ImpactText.StateTag("order") + ImpactText.StateTag("weird") + ImpactText.StateTag(""),
            "[SLOT][SEGMENT][QA][PREVIEW][CONSISTENCY][OUTPUT][POINT][COMPUTED][DATASET][ORDER][WEIRD][]",
            "state tags preserved");
        Eq(check, ImpactText.ShortDigest(""), "unknown", "ShortDigest empty -> unknown");
        Eq(check, ImpactText.ShortDigest("0123456789ab"), "0123456789ab", "ShortDigest 12 stays whole");
        Eq(check, ImpactText.ShortDigest("0123456789abc"), "0123456789ab…", "ShortDigest 13 truncates at 12");
    }

    private static void ApplyAndText(Action<bool, string> check)
    {
        var r = ImpactParser.Apply(Resp(ApplyJson));
        check(r is not null, "apply parses");
        if (r is null) return;
        Eq(check, r.Id, "impa_632af0de9d896c19", "apply id");
        Eq(check, r.Applied, "true", "apply applied text");
        Eq(check, r.ReportId, "imp_4049609c5cb2471d", "apply report id");
        Eq(check, r.ResultDigest, "632af0de9d896c19f1d17123ff9f51c7dc4f2b16ba9759e0a908bef2e9a9ca1f", "apply result digest");
        Eq(check, r.ChangedArtifacts, "[{\"id\":\"a\"}]", "changed_artifacts compact");
        Eq(check, r.UntouchedCount, "5", "untouched_count text");
        check(r.Ops.Count == 1, "apply ops skip non-object entries");
        check(r.HasNotExecutedArray, "not_executed array detected");
        Eq(check, r.NotExecuted, "[{\"rebuild_op\":\"preview-build\"}]", "not_executed compact");
        check(r.Reanalysis is not null, "reanalysis parsed");
        if (r.Reanalysis is not null)
        {
            Eq(check, r.Reanalysis.Affected, "0", "reanalysis affected");
            Eq(check, r.Reanalysis.Complete, "true", "reanalysis complete");
            Eq(check, r.Reanalysis.ByKind, "{}", "reanalysis by_kind");
            Eq(check, r.Reanalysis.ReportDigest, "ca402aaeef3e69cbe5175876d122e0a3c61734feb466e818859c3474e387458b", "reanalysis report digest");
        }
        if (r.Ops.Count == 1)
        {
            var op = r.Ops[0];
            Eq(check, op.RebuildOp, "projection-reproject", "apply op rebuild_op");
            Eq(check, op.Artifact.Kind + ":" + op.Artifact.Id, "projection_graph:proj_1", "apply op artifact");
            Eq(check, op.Already, "false", "apply op already");
            Eq(check, op.ChangedCount, "3", "apply op changed_count");
            Eq(check, op.ChangedIds, "[\"pl_1\",\"pl_2\"]", "apply op changed_ids compact");
            Eq(check, op.Untouched, "5", "apply op untouched");
            Eq(check, op.DigestBefore, "c8016281d399116da95fbd2bf54007810f585d6f8c460eb2fe90ba1571258122", "apply op digest_before");
            Eq(check, op.DigestAfter, "e09952ebf60e495206054be9c2b09d13984f37d4295bea9ecd180906f24fa601", "apply op digest_after");
        }
        Eq(check, ImpactText.ApplyResult(r),
            "apply 结果 impa_632af0de9d896c19 · applied=true · report=imp_4049609c5cb2471d" +
            " · result_digest=632af0de9d896c19f1d17123ff9f51c7dc4f2b16ba9759e0a908bef2e9a9ca1f\n" +
            "changed_artifacts: [{\"id\":\"a\"}] · untouched_count=5\n" +
            "op projection-reproject projection_graph:proj_1 already=false changed=3 ids=[\"pl_1\",\"pl_2\"] untouched=5" +
            " before=c8016281d399… after=e09952ebf60e…\n" +
            "not_executed（手工/不落盘项，apply 不自动执行）：[{\"rebuild_op\":\"preview-build\"}]\n" +
            "reanalysis（同 changes 重析）：affected=0 complete=true by_kind={} report_digest=ca402aaeef3e69cbe5175876d122e0a3c61734feb466e818859c3474e387458b",
            "apply result copy");
        Eq(check, ImpactText.ApplyStatus(r),
            "已重建：applied=true · 重析 affected=0（手工项未自动执行，见 not_executed）", "apply status copy");

        var sparse = ImpactParser.Apply(Resp("{\"applied\":false}"));
        check(sparse is not null && !sparse.HasNotExecutedArray && sparse.Reanalysis is null && sparse.Ops.Count == 0, "sparse apply defaults");
        if (sparse is not null)
        {
            Eq(check, ImpactText.ApplyResult(sparse),
                "apply 结果  · applied=false · report= · result_digest=\n" +
                "changed_artifacts: [] · untouched_count=\n" +
                "reanalysis（同 changes 重析）：affected= complete= by_kind={} report_digest=", "sparse apply copy");
            Eq(check, ImpactText.ApplyStatus(sparse),
                "已重建：applied=false · 重析 affected=（手工项未自动执行，见 not_executed）", "sparse apply status copy");
        }
        var nonArray = ImpactParser.Apply(Resp("{\"applied\":true,\"not_executed\":\"x\"}"));
        check(nonArray is not null && !nonArray.HasNotExecutedArray && nonArray.NotExecuted == "\"x\"", "non-array not_executed does not add line");
    }

    private static void VerifyAndList(Action<bool, string> check)
    {
        var v = ImpactParser.Verify(Resp(VerifyJson));
        check(v is not null, "verify parses");
        if (v is null) return;
        Eq(check, v.ReportId, "imp_1", "verify report id");
        Eq(check, v.Ok, "true", "verify ok text");
        Eq(check, v.Valid, "true", "verify valid text");
        Eq(check, v.Stale, "false", "verify stale text");
        Eq(check, v.DigestMatch, "true", "verify digest_match text");
        Eq(check, v.IdMatch, "true", "verify id_match text");
        Eq(check, v.SchemaOk, "true", "verify schema_ok text");
        Eq(check, v.SnapshotChecked, "true", "verify snapshot_checked text");
        Eq(check, v.SnapshotMatches, "false", "verify snapshot_matches text");
        Eq(check, v.CurrentSnapshotDigest, "", "verify null snapshot digest text");
        Eq(check, v.VerifyDigest, "vd", "verify verify_digest text");
        Eq(check, v.Issues, "[{\"code\":\"NF-CI-050\"}]", "verify issues compact");
        check(!v.StaleTruth, "verify stale truth false");
        Eq(check, ImpactText.Verify(v),
            "报告复核 imp_1 · ok=true valid=true stale=false · digest_match=true id_match=true schema_ok=true" +
            " · snapshot_checked=true snapshot_matches=false · current_snapshot_digest= · verify_digest=vd" +
            " · issues=[{\"code\":\"NF-CI-050\"}]", "verify copy");
        Eq(check, ImpactText.VerifyStatus(v), "已复核：valid=true stale=false", "verify status copy");

        var stale = ImpactParser.Verify(Resp("{\"report_id\":\"imp_2\",\"valid\":false,\"stale\":\"TRUE\",\"issues\":[]}"));
        check(stale is not null && stale.StaleTruth, "stale truth accepts string TRUE");
        if (stale is not null)
        {
            Eq(check, ImpactText.Verify(stale),
                "报告复核 imp_2 · ok= valid=false stale=TRUE · digest_match= id_match= schema_ok=" +
                " · snapshot_checked= snapshot_matches= · current_snapshot_digest= · verify_digest=" +
                " · issues=[] · 证据快照已变 stale：报告是当时证据，不是当前状态 → 重新 analyze", "verify stale suffix copy");
            Eq(check, ImpactText.VerifyStatus(stale), "已复核：valid=false stale=TRUE", "stale verify status copy");
        }
        var falseString = ImpactParser.Verify(Resp("{\"stale\":\"false\"}"));
        check(falseString is not null && !falseString.StaleTruth, "stale truth rejects string false");
        var numberStale = ImpactParser.Verify(Resp("{\"stale\":1}"));
        check(numberStale is not null && !numberStale.StaleTruth, "stale truth rejects number 1");

        var l = ImpactParser.List(Resp(ListJson));
        check(l is not null, "list parses");
        if (l is null) return;
        Eq(check, l.Count, "2", "list count text");
        Eq(check, l.Invalid, "[{\"path\":\"bad.json\"},\"junk\"]", "list invalid compact");
        Eq(check, l.InvalidCountText, "2", "list invalid raw array length");
        check(l.Reports.Count == 2, "list reports skip non-object entries");
        if (l.Reports.Count == 2)
        {
            Eq(check, l.Reports[0].Id, "imp_1", "list report id");
            Eq(check, l.Reports[0].Mode, "proposed", "list report mode");
            Eq(check, l.Reports[0].Valid, "true", "list report valid");
            Eq(check, l.Reports[0].Affected, "2", "list report affected");
            Eq(check, l.Reports[0].Complete, "true", "list report complete");
            Eq(check, l.Reports[0].ReportDigest, "4049609c5cb2471d7245bf9d7f7cf845f885a84a1557761f9ed4b78aa97db466", "list report digest raw");
            Eq(check, l.Reports[0].Path, "impact-reports/imp_1.json", "list report path");
        }
        Eq(check, ImpactText.ReportList(l),
            "影响报告列表 count=2 invalid=[{\"path\":\"bad.json\"},\"junk\"]\n" +
            "imp_1 mode=proposed valid=true affected=2 complete=true digest=4049609c5cb2… path=impact-reports/imp_1.json\n" +
            "imp_2 mode=stored valid=false affected= complete= digest=unknown path=", "report list copy");
        Eq(check, ImpactText.ListStatus(l), "已列出：2 份已保存报告（invalid=2）", "list status copy");

        var nonArrayInvalid = ImpactParser.List(Resp("{\"count\":0,\"invalid\":\"x\"}"));
        check(nonArrayInvalid is not null && nonArrayInvalid.InvalidCountText == "0" && nonArrayInvalid.Invalid == "\"x\"", "non-array invalid count falls back to 0");
        if (nonArrayInvalid is not null)
        {
            Eq(check, ImpactText.ReportList(nonArrayInvalid), "影响报告列表 count=0 invalid=\"x\"", "non-array invalid list copy");
            Eq(check, ImpactText.ListStatus(nonArrayInvalid), "已列出：0 份已保存报告（invalid=0）", "non-array invalid status copy");
        }
    }

    private static void SaveAndText(Action<bool, string> check)
    {
        var s = ImpactParser.Save(Resp(SaveJson));
        check(s is not null, "save parses");
        if (s is null) return;
        Eq(check, s.ReportId, "imp_1", "save report id");
        Eq(check, s.Saved, "true", "save saved text");
        Eq(check, s.Already, "false", "save already text");
        Eq(check, s.Path, "impact-reports/imp_1.json", "save path");
        Eq(check, s.ReportDigest, "rd", "save report digest");
        Eq(check, ImpactText.SaveResult(s),
            "保存回执 imp_1 · saved=true already=false path=impact-reports/imp_1.json · report_digest=rd", "save result copy");
        Eq(check, ImpactText.SaveStatus(s), "已保存：impact-reports/imp_1.json already=false", "save status copy");
        var sparse = ImpactParser.Save(Resp("{}"));
        check(sparse is not null, "empty save object parses");
        if (sparse is not null)
        {
            Eq(check, ImpactText.SaveResult(sparse), "保存回执  · saved= already= path= · report_digest=", "sparse save copy");
            Eq(check, ImpactText.SaveStatus(sparse), "已保存： already=", "sparse save status copy");
        }
    }

    private static void EdgeCases(Action<bool, string> check)
    {
        var empty = ImpactParser.Report(Resp("{}"));
        check(empty is null, "report without schema is not rendered");
        var wrongSchema = ImpactParser.Report(Resp("{\"schema\":\"nf-other/1\"}"));
        check(wrongSchema is null, "report with other schema is null");
        var minimal = ImpactParser.Report(Resp("{\"schema\":\"nf-change-impact/1\"}"));
        check(minimal is not null, "schema-only report parses");
        if (minimal is not null)
        {
            Eq(check, ImpactText.Summary(minimal),
                "影响面报告  · mode= · report_digest= · complete= · affected= evaluated= leaf_affected= unaffected= · by_kind={} · by_form={}",
                "minimal summary copy");
            Eq(check, ImpactText.RebuildPlan(minimal), "rebuild_plan：（空：无受影响可重建项）", "empty rebuild_plan copy");
            Eq(check, ImpactText.Warnings(minimal), "", "empty warnings copy");
            Eq(check, ImpactText.PreviewStatus(0), "已预演：0 条 affected（只读未写任何字节）；确认后再 apply", "zero affected status copy");
            check(minimal.Affected.Count == 0 && minimal.RebuildPlan.Count == 0 && minimal.Warnings.Count == 0 && minimal.Blockers.Count == 0, "minimal collections");
            var doc = ImpactParser.Document(Resp("{\"schema\":\"nf-change-impact/1\",\"id\":\"imp_1\"}"));
            check(doc is not null && doc.Payload is not null && doc.View.Id == "imp_1", "document carries view + opaque payload");
        }
        var noAffectedCopy = ImpactText.NoAffected;
        Eq(check, noAffectedCopy,
            "没有发现受影响的引用——这只代表已扫描并对上的引用为空，不代表未来新增引用安全。请同时查看 warnings 和覆盖率是否完整（complete）。",
            "explicit-none copy preserved");

        var odd = ImpactParser.Report(Resp("{\"schema\":\"nf-change-impact/1\",\"summary\":{\"by_kind\":[1,2]},\"unaffected\":[1],\"affected\":[{}],\"rebuild_plan\":{\"x\":1},\"warnings\":\"x\"}"));
        check(odd is not null, "malformed containers still parse");
        if (odd is not null)
        {
            check(odd.Summary.ByKind == "[1,2]" && odd.UnaffectedCount == "" && odd.Affected.Count == 1, "malformed containers typed defaults");
            check(odd.RebuildPlan.Count == 0 && odd.Warnings.Count == 0, "non-array containers yield no items");
            Eq(check, ImpactText.AffectedLine(odd.Affected[0]), "[] form=none kind= path= id= source= old=unknown → new=unknown () reason= op= artifact=:", "empty affected line");
        }

        foreach (var json in new[] { "[]", "\"x\"", "null", "5", "true" })
        {
            check(ImpactParser.Report(Resp(json)) is null, "non-object report result -> null: " + json);
            check(ImpactParser.Document(Resp(json)) is null, "non-object document result -> null: " + json);
            check(ImpactParser.Apply(Resp(json)) is null, "non-object apply result -> null: " + json);
            check(ImpactParser.Verify(Resp(json)) is null, "non-object verify result -> null: " + json);
            check(ImpactParser.List(Resp(json)) is null, "non-object list result -> null: " + json);
            check(ImpactParser.Save(Resp(json)) is null, "non-object save result -> null: " + json);
        }
        var noResult = CoreResponse.Parse("{\"ok\":false,\"exit\":1}");
        check(ImpactParser.Report(noResult) is null && ImpactParser.Document(noResult) is null, "missing result -> null");
        check(ImpactParser.Apply(noResult) is null && ImpactParser.Verify(noResult) is null, "missing result -> null (apply/verify)");
        check(ImpactParser.List(noResult) is null && ImpactParser.Save(noResult) is null, "missing result -> null (list/save)");

        check(ImpactJson.Truth(El("true")), "Truth accepts JSON true");
        check(ImpactJson.Truth(El("\"TRUE\"")), "Truth accepts string TRUE");
        check(!ImpactJson.Truth(El("false")), "Truth rejects JSON false");
        check(!ImpactJson.Truth(El("1")), "Truth rejects number 1");
        check(!ImpactJson.Truth(null), "Truth null false");
        Eq(check, ImpactJson.NodeText(null), "", "NodeText null empty");
        var parent = El("{\"a\":null,\"b\":[1,2],\"c\":\"x\"}");
        Eq(check, ImpactJson.Compact(parent, "a", "FB"), "FB", "Compact null -> fallback");
        Eq(check, ImpactJson.Compact(parent, "missing", "FB"), "FB", "Compact missing -> fallback");
        Eq(check, ImpactJson.Compact(parent, "b", "FB"), "[1,2]", "Compact array text");
        Eq(check, ImpactJson.Compact(parent, "c", "FB"), "\"x\"", "Compact string keeps quotes");
        Eq(check, ImpactJson.Read(parent, "c"), "x", "Read string raw");
        Eq(check, ImpactJson.Read(parent, "b"), "[1,2]", "Read non-string compact");
        check(ImpactJson.IsArray(parent, "b") && !ImpactJson.IsArray(parent, "c"), "IsArray semantics");
        check(ImpactJson.ArrayCount(parent, "b") == 2 && ImpactJson.ArrayCount(parent, "c") == 0, "ArrayCount raw length");
        check(ImpactJson.ObjectItems(parent, "b").Count == 0, "ObjectItems skips non-object items");
    }

    private static void ViewModelShape(Action<bool, string> check)
    {
        var vm = new ImpactPageViewModel(new ImpactService(null!, "root-x"));
        Eq(check, vm.Root, "root-x", "view model Root forwards service");
        check(typeof(ImpactCall<ImpactReportView>).IsGenericType, "typed call wrapper exists");
        check(typeof(ImpactCall<ImpactReportDocument>).IsGenericType, "document call wrapper exists");
    }
}
