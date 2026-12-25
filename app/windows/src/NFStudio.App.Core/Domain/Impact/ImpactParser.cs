using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.Impact;

/// <summary>A-02：核心响应 → Impact typed view 的唯一边界；只读 JsonElement，不构造/改写业务 JSON。
/// 结果根不是 JSON object 时返回 null，由页面沿用旧 Err(res) 文案；数组只取 object 条目（复刻旧跳过非 object 的语义）。
/// 报告只在 schema=nf-change-impact/1 时给出（旧页 Render 的条件）；apply/verify/list/save 只要求结果是 object。</summary>
public static class ImpactParser
{
    private const string ReportSchema = "nf-change-impact/1";

    /// <summary>impact-analyze / impact-report-show 的报告读面（schema 不符返回 null）。</summary>
    public static ImpactReportView? Report(CoreResponse response)
    {
        var root = ImpactJson.Root(response);
        return root is null ? null : ParseReport(root.Value);
    }

    /// <summary>报告 typed 读面 + 只供既有 Save/Apply 原样转发的报告原文 Payload。</summary>
    public static ImpactReportDocument? Document(CoreResponse response)
    {
        var root = ImpactJson.Root(response);
        if (root is null) return null;
        var view = ParseReport(root.Value);
        if (view is null) return null;
        var payload = ImpactReportPayload.Capture(response);
        return payload is null ? null : new ImpactReportDocument(view, payload);
    }

    /// <summary>impact-apply 的结果视图（只要结果根是 object）。</summary>
    public static ImpactApplyView? Apply(CoreResponse response)
    {
        var root = ImpactJson.Root(response);
        if (root is null) return null;
        var r = root.Value;
        var reanalysis = ImpactJson.Object(r, "reanalysis");
        var view = new ImpactApplyView
        {
            Id = ImpactJson.Read(r, "id"),
            Applied = ImpactJson.Read(r, "applied"),
            ReportId = ImpactJson.Read(r, "report_id"),
            ResultDigest = ImpactJson.Read(r, "result_digest"),
            ChangedArtifacts = ImpactJson.Compact(r, "changed_artifacts", "[]"),
            UntouchedCount = ImpactJson.Read(r, "untouched_count"),
            HasNotExecutedArray = ImpactJson.IsArray(r, "not_executed"),
            NotExecuted = ImpactJson.Compact(r, "not_executed", "[]"),
            Reanalysis = reanalysis is null ? null : new ImpactReanalysisView
            {
                Affected = ImpactJson.Read(reanalysis, "affected"),
                Complete = ImpactJson.Read(reanalysis, "complete"),
                ByKind = ImpactJson.Compact(reanalysis, "by_kind", "{}"),
                ReportDigest = ImpactJson.Read(reanalysis, "report_digest"),
            },
        };
        foreach (var el in ImpactJson.ObjectItems(r, "ops")) view.Ops.Add(ParseApplyOp(el));
        return view;
    }

    /// <summary>impact-report-verify 的结果视图（只要结果根是 object）。</summary>
    public static ImpactVerifyView? Verify(CoreResponse response)
    {
        var root = ImpactJson.Root(response);
        if (root is null) return null;
        var r = root.Value;
        return new ImpactVerifyView
        {
            ReportId = ImpactJson.Read(r, "report_id"),
            Ok = ImpactJson.Read(r, "ok"),
            Valid = ImpactJson.Read(r, "valid"),
            Stale = ImpactJson.Read(r, "stale"),
            DigestMatch = ImpactJson.Read(r, "digest_match"),
            IdMatch = ImpactJson.Read(r, "id_match"),
            SchemaOk = ImpactJson.Read(r, "schema_ok"),
            SnapshotChecked = ImpactJson.Read(r, "snapshot_checked"),
            SnapshotMatches = ImpactJson.Read(r, "snapshot_matches"),
            CurrentSnapshotDigest = ImpactJson.Read(r, "current_snapshot_digest"),
            VerifyDigest = ImpactJson.Read(r, "verify_digest"),
            Issues = ImpactJson.Compact(r, "issues", "[]"),
            StaleTruth = ImpactJson.Truth(r, "stale"),
        };
    }

    /// <summary>impact-report-list 的结果视图（只要结果根是 object）。</summary>
    public static ImpactListView? List(CoreResponse response)
    {
        var root = ImpactJson.Root(response);
        if (root is null) return null;
        var r = root.Value;
        var view = new ImpactListView
        {
            Count = ImpactJson.Read(r, "count"),
            Invalid = ImpactJson.Compact(r, "invalid", "[]"),
            InvalidCountText = ImpactJson.ArrayCount(r, "invalid").ToString(),
        };
        foreach (var el in ImpactJson.ObjectItems(r, "reports")) view.Reports.Add(ParseReportRow(el));
        return view;
    }

    /// <summary>impact-report-save 的结果视图（只要结果根是 object）。</summary>
    public static ImpactSaveView? Save(CoreResponse response)
    {
        var root = ImpactJson.Root(response);
        if (root is null) return null;
        var r = root.Value;
        return new ImpactSaveView
        {
            ReportId = ImpactJson.Read(r, "report_id"),
            Saved = ImpactJson.Read(r, "saved"),
            Already = ImpactJson.Read(r, "already"),
            Path = ImpactJson.Read(r, "path"),
            ReportDigest = ImpactJson.Read(r, "report_digest"),
        };
    }

    private static ImpactReportView? ParseReport(JsonElement r)
    {
        if (ImpactJson.Read(r, "schema") != ReportSchema) return null;
        var summary = ImpactJson.Object(r, "summary");
        var unaffected = ImpactJson.Object(r, "unaffected");
        var view = new ImpactReportView
        {
            Schema = ImpactJson.Read(r, "schema"),
            Id = ImpactJson.Read(r, "id"),
            Mode = ImpactJson.Read(r, "mode"),
            ReportDigest = ImpactJson.Read(r, "report_digest"),
            Complete = ImpactJson.Read(r, "complete"),
            Summary = new ImpactSummaryView
            {
                Affected = ImpactJson.Read(summary, "affected"),
                Evaluated = ImpactJson.Read(summary, "evaluated"),
                EvaluatedLeafAffected = ImpactJson.Read(summary, "evaluated_leaf_affected"),
                ByKind = ImpactJson.Compact(summary, "by_kind", "{}"),
                ByForm = ImpactJson.Compact(summary, "by_form", "{}"),
            },
            UnaffectedCount = ImpactJson.Read(unaffected, "count"),
        };
        foreach (var el in ImpactJson.ObjectItems(r, "affected")) view.Affected.Add(ParseAffected(el));
        foreach (var el in ImpactJson.ObjectItems(r, "rebuild_plan")) view.RebuildPlan.Add(ParseRebuildPlanItem(el));
        foreach (var el in ImpactJson.ObjectItems(r, "warnings")) view.Warnings.Add(ParseWarning(el));
        foreach (var el in ImpactJson.ObjectItems(r, "blockers")) view.Blockers.Add(ParseWarning(el));
        return view;
    }

    private static ImpactAffectedView ParseAffected(JsonElement el) => new()
    {
        Kind = ImpactJson.Read(el, "kind"),
        Form = ImpactJson.Read(el, "form"),
        Path = ImpactJson.Read(el, "path"),
        Id = ImpactJson.Read(el, "id"),
        UnitId = ImpactJson.Read(el, "unit_id"),
        SourceId = ImpactJson.Read(el, "source_id"),
        OldDigest = ImpactJson.Read(el, "old_digest"),
        NewDigest = ImpactJson.Read(el, "new_digest"),
        NewDigestState = ImpactJson.Read(el, "new_digest_state"),
        Reason = ImpactJson.Read(el, "reason"),
        RebuildOp = ImpactJson.Read(el, "rebuild_op"),
        Locator = ImpactJson.Read(el, "locator"),
        Artifact = ParseArtifact(el, "artifact"),
    };

    private static ImpactRebuildPlanItemView ParseRebuildPlanItem(JsonElement el) => new()
    {
        Order = ImpactJson.Read(el, "order"),
        RebuildOp = ImpactJson.Read(el, "rebuild_op"),
        Artifact = ParseArtifact(el, "artifact"),
        Auto = ImpactJson.Read(el, "auto"),
        AffectedIds = ImpactJson.Compact(el, "affected_ids", "[]"),
        ExpectedDigest = ImpactJson.Read(el, "expected_digest"),
    };

    private static ImpactWarningView ParseWarning(JsonElement el) => new()
    {
        Code = ImpactJson.Read(el, "code"),
        Path = ImpactJson.Read(el, "path"),
        Message = ImpactJson.Read(el, "message"),
        Fix = ImpactJson.Read(el, "fix"),
    };

    private static ImpactApplyOpView ParseApplyOp(JsonElement el)
    {
        var artifact = ImpactJson.Object(el, "artifact");
        return new ImpactApplyOpView
        {
            RebuildOp = ImpactJson.Read(el, "rebuild_op"),
            Artifact = ParseArtifact(el, "artifact"),
            Already = ImpactJson.Read(el, "already"),
            ChangedCount = ImpactJson.Read(el, "changed_count"),
            ChangedIds = ImpactJson.Compact(el, "changed_ids", "[]"),
            Untouched = ImpactJson.Read(el, "untouched"),
            DigestBefore = ImpactJson.Read(artifact, "digest_before"),
            DigestAfter = ImpactJson.Read(artifact, "digest_after"),
        };
    }

    private static ImpactReportRowView ParseReportRow(JsonElement el) => new()
    {
        Id = ImpactJson.Read(el, "id"),
        Mode = ImpactJson.Read(el, "mode"),
        Valid = ImpactJson.Read(el, "valid"),
        Affected = ImpactJson.Read(el, "affected"),
        Complete = ImpactJson.Read(el, "complete"),
        ReportDigest = ImpactJson.Read(el, "report_digest"),
        Path = ImpactJson.Read(el, "path"),
    };

    private static ImpactArtifactView ParseArtifact(JsonElement owner, string name)
    {
        var artifact = ImpactJson.Object(owner, name);
        if (artifact is null) return new ImpactArtifactView();
        return new ImpactArtifactView
        {
            Kind = ImpactJson.Read(artifact, "kind"),
            Id = ImpactJson.Read(artifact, "id"),
            Digest = ImpactJson.Read(artifact, "digest"),
            Path = ImpactJson.Read(artifact, "path"),
        };
    }
}
