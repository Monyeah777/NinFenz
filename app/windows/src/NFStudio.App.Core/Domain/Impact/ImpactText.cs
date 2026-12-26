namespace NFStudio.App.Core.Domain.Impact;

/// <summary>A-02：ImpactPage 旧展示文案逐字搬运；页面只拿 typed view 调用这里，不再手拼 JSON 节点。</summary>
public static class ImpactText
{
    public static string NoAffected => CoreUxText.Get("UxCode_Impact_NoAffected");
    public static string RebuildPlanEmpty => CoreUxText.Get("UxCode_Impact_RebuildPlanEmpty");

    public static string StateTag(string kind) => kind switch
    {
        "slot" => "[SLOT]",
        "segment" => "[SEGMENT]",
        "card" => "[CARD]",
        "qa" => "[QA]",
        "preview" => "[PREVIEW]",
        "consistency" => "[CONSISTENCY]",
        "output" => "[OUTPUT]",
        "source" => "[SOURCE]",
        "point" => "[POINT]",
        "computed" => "[COMPUTED]",
        "dataset" => "[DATASET]",
        "order" => "[ORDER]",
        _ => "[" + kind.ToUpperInvariant() + "]",
    };

    /// <summary>旧页 Short(...)：缺失为空 → "unknown"；>12 取前 12 + "…"。</summary>
    public static string ShortDigest(string value) =>
        value.Length > 12 ? value.Substring(0, 12) + "…" : (value.Length == 0 ? "unknown" : value);

    public static string Summary(ImpactReportView r) =>
        CoreUxText.Format("UxCode_Impact_SummaryFormat", r.Id, r.Mode, r.ReportDigest, r.Complete,
            r.Summary.Affected, r.Summary.Evaluated, r.Summary.EvaluatedLeafAffected, r.UnaffectedCount,
            r.Summary.ByKind, r.Summary.ByForm);

    public static string AffectedLine(ImpactAffectedView a) =>
        StateTag(a.Kind) + " form=" + a.DisplayForm + " kind=" + a.Kind + " path=" + a.Path +
        " id=" + a.Id + " source=" + a.SourceId +
        " old=" + ShortDigest(a.OldDigest) + " → new=" + ShortDigest(a.NewDigest) + " (" + a.NewDigestState + ")" +
        " reason=" + a.Reason + " op=" + a.RebuildOp + " artifact=" + a.Artifact.Kind + ":" + a.Artifact.Id;

    public static string AffectedListItem(ImpactAffectedView a) => "[" + a.DisplayForm + "] " + AffectedLine(a);

    public static string RebuildPlan(ImpactReportView r)
    {
        var plan = new List<string>();
        foreach (var p in r.RebuildPlan) plan.Add(RebuildPlanItem(p));
        return plan.Count == 0 ? RebuildPlanEmpty : CoreUxText.Format("UxCode_Impact_RebuildPlanHeaderFormat", string.Join("\n", plan));
    }

    public static string RebuildPlanItem(ImpactRebuildPlanItemView p) =>
        "#" + p.Order + " " + p.RebuildOp + " " + p.Artifact.Kind + ":" + p.Artifact.Id +
        " auto=" + p.Auto + " affected_ids=" + p.AffectedIds + " expected=" + ShortDigest(p.ExpectedDigest);

    public static string Warnings(ImpactReportView r)
    {
        var warn = new List<string>();
        foreach (var w in r.Warnings) warn.Add(WarningLine("warnings", w));
        foreach (var w in r.Blockers) warn.Add(WarningLine("blockers", w));
        return string.Join("\n", warn);
    }

    public static string WarningLine(string source, ImpactWarningView w) =>
        "! [" + source + "] " + w.Code + " path=" + w.Path + " · " + w.Message + " · fix: " + w.Fix;

    public static string PreviewStatus(int affectedCount) =>
        CoreUxText.Format("UxCode_Impact_PreviewStatusFormat", affectedCount);

    public static string Detail(ImpactAffectedView a) =>
        CoreUxText.Get("UxCode_Impact_DetailPrefix") + a.Form + " kind=" + a.Kind + " unit_id=" + a.UnitId + " path=" + a.Path +
        " id=" + a.Id + " source_id=" + a.SourceId +
        " old_digest=" + a.OldDigest + " → new_digest=" + a.NewDigest + " (" + a.NewDigestState + ")" +
        " reason=" + a.Reason + " rebuild_op=" + a.RebuildOp +
        " artifact=" + a.Artifact.Kind + ":" + a.Artifact.Id + " digest=" + a.Artifact.Digest + " path=" + a.Artifact.Path +
        " locator=" + a.Locator;

    public static string SourceLocation(string path, string locator) =>
        path + (locator.Length > 0 ? " · " + locator : "");

    public static string SourceDetail(ImpactAffectedView a) =>
        CoreUxText.Get("UxCode_Impact_SourceDetailPrefix") + SourceLocation(a.Artifact.Path, a.Locator) +
        " · artifact=" + a.Artifact.Kind + ":" + a.Artifact.Id + " · digest=" + a.Artifact.Digest +
        CoreUxText.Get("UxCode_Impact_SourceDetailSuffix");

    public static string SourceStatus(ImpactAffectedView a) =>
        CoreUxText.Get("UxCode_Impact_SourceStatusPrefix") + SourceLocation(a.Artifact.Path, a.Locator);

    public static string ShownStatus(string id) => CoreUxText.Format("UxCode_Impact_ShownStatusFormat", id);

    public static string ApplyResult(ImpactApplyView r)
    {
        var lines = new List<string>
        {
            CoreUxText.Format("UxCode_Impact_ApplyResultHeaderFormat", r.Id, r.Applied, r.ReportId, r.ResultDigest),
            "changed_artifacts: " + r.ChangedArtifacts + " · untouched_count=" + r.UntouchedCount,
        };
        foreach (var op in r.Ops)
        {
            lines.Add("op " + op.RebuildOp + " " + op.Artifact.Kind + ":" + op.Artifact.Id + " already=" + op.Already +
                " changed=" + op.ChangedCount + " ids=" + op.ChangedIds + " untouched=" + op.Untouched +
                " before=" + ShortDigest(op.DigestBefore) + " after=" + ShortDigest(op.DigestAfter));
        }
        if (r.HasNotExecutedArray) lines.Add(CoreUxText.Format("UxCode_Impact_NotExecutedLineFormat", r.NotExecuted));
        lines.Add(CoreUxText.Format("UxCode_Impact_ReanalysisLineFormat", r.Reanalysis?.Affected ?? "", r.Reanalysis?.Complete ?? "",
            r.Reanalysis?.ByKind ?? "{}", r.Reanalysis?.ReportDigest ?? ""));
        return string.Join("\n", lines);
    }

    public static string ApplyStatus(ImpactApplyView r) =>
        CoreUxText.Format("UxCode_Impact_ApplyStatusFormat", r.Applied, r.Reanalysis?.Affected ?? "");

    public static string Verify(ImpactVerifyView v) =>
        CoreUxText.Format("UxCode_Impact_VerifyHeaderFormat", v.ReportId, v.Ok, v.Valid, v.Stale,
            v.DigestMatch, v.IdMatch, v.SchemaOk, v.SnapshotChecked, v.SnapshotMatches,
            v.CurrentSnapshotDigest, v.VerifyDigest, v.Issues) +
        (v.StaleTruth ? CoreUxText.Get("UxCode_Impact_VerifyStaleSuffix") : "");

    public static string VerifyStatus(ImpactVerifyView v) =>
        CoreUxText.Format("UxCode_Impact_VerifyStatusFormat", v.Valid, v.Stale);

    public static string ReportList(ImpactListView l)
    {
        var lines = new List<string> { CoreUxText.Format("UxCode_Impact_ReportListHeaderFormat", l.Count, l.Invalid) };
        foreach (var r in l.Reports)
        {
            lines.Add(r.Id + " mode=" + r.Mode + " valid=" + r.Valid + " affected=" + r.Affected + " complete=" + r.Complete +
                " digest=" + ShortDigest(r.ReportDigest) + " path=" + r.Path);
        }
        return string.Join("\n", lines);
    }

    public static string ListStatus(ImpactListView l) =>
        CoreUxText.Format("UxCode_Impact_ListStatusFormat", l.Count, l.InvalidCountText);

    public static string SaveResult(ImpactSaveView s) =>
        CoreUxText.Format("UxCode_Impact_SaveResultFormat", s.ReportId, s.Saved, s.Already, s.Path, s.ReportDigest);

    public static string SaveStatus(ImpactSaveView s) =>
        CoreUxText.Format("UxCode_Impact_SaveStatusFormat", s.Path, s.Already);
}
