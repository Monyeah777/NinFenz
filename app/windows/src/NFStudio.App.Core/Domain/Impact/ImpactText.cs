namespace NFStudio.App.Core.Domain.Impact;

/// <summary>A-02：ImpactPage 旧展示文案逐字搬运；页面只拿 typed view 调用这里，不再手拼 JSON 节点。</summary>
public static class ImpactText
{
    public const string NoAffected = "（affected 为空：explicit none——只代表已扫描并对上的引用为空，不代表未来新增引用也安全；见 warnings）";
    public const string RebuildPlanEmpty = "rebuild_plan：（空：无受影响可重建项）";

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
        "影响面报告 " + r.Id + " · mode=" + r.Mode + " · report_digest=" + r.ReportDigest +
        " · complete=" + r.Complete + " · affected=" + r.Summary.Affected + " evaluated=" + r.Summary.Evaluated +
        " leaf_affected=" + r.Summary.EvaluatedLeafAffected + " unaffected=" + r.UnaffectedCount +
        " · by_kind=" + r.Summary.ByKind + " · by_form=" + r.Summary.ByForm;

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
        return plan.Count == 0 ? RebuildPlanEmpty : "rebuild_plan（只受影响项）：\n" + string.Join("\n", plan);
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
        "已预演：" + affectedCount + " 条 affected（只读未写任何字节）；确认后再 apply";

    public static string Detail(ImpactAffectedView a) =>
        "选中项：form=" + a.Form + " kind=" + a.Kind + " unit_id=" + a.UnitId + " path=" + a.Path +
        " id=" + a.Id + " source_id=" + a.SourceId +
        " old_digest=" + a.OldDigest + " → new_digest=" + a.NewDigest + " (" + a.NewDigestState + ")" +
        " reason=" + a.Reason + " rebuild_op=" + a.RebuildOp +
        " artifact=" + a.Artifact.Kind + ":" + a.Artifact.Id + " digest=" + a.Artifact.Digest + " path=" + a.Artifact.Path +
        " locator=" + a.Locator;

    public static string SourceLocation(string path, string locator) =>
        path + (locator.Length > 0 ? " · " + locator : "");

    public static string SourceDetail(ImpactAffectedView a) =>
        "来源位置（source 跳转）：" + SourceLocation(a.Artifact.Path, a.Locator) +
        " · artifact=" + a.Artifact.Kind + ":" + a.Artifact.Id + " · digest=" + a.Artifact.Digest +
        " · 对应 projection/card/qa 页面可按该 id 打开来源制品；本页只读展示真实路径，不伪造来源";

    public static string SourceStatus(ImpactAffectedView a) =>
        "已定位来源：" + SourceLocation(a.Artifact.Path, a.Locator);

    public static string ShownStatus(string id) => "已显示报告 " + id + "（只读）";

    public static string ApplyResult(ImpactApplyView r)
    {
        var lines = new List<string>
        {
            "apply 结果 " + r.Id + " · applied=" + r.Applied + " · report=" + r.ReportId + " · result_digest=" + r.ResultDigest,
            "changed_artifacts: " + r.ChangedArtifacts + " · untouched_count=" + r.UntouchedCount,
        };
        foreach (var op in r.Ops)
        {
            lines.Add("op " + op.RebuildOp + " " + op.Artifact.Kind + ":" + op.Artifact.Id + " already=" + op.Already +
                " changed=" + op.ChangedCount + " ids=" + op.ChangedIds + " untouched=" + op.Untouched +
                " before=" + ShortDigest(op.DigestBefore) + " after=" + ShortDigest(op.DigestAfter));
        }
        if (r.HasNotExecutedArray) lines.Add("not_executed（手工/不落盘项，apply 不自动执行）：" + r.NotExecuted);
        lines.Add("reanalysis（同 changes 重析）：affected=" + (r.Reanalysis?.Affected ?? "") + " complete=" + (r.Reanalysis?.Complete ?? "") +
            " by_kind=" + (r.Reanalysis?.ByKind ?? "{}") + " report_digest=" + (r.Reanalysis?.ReportDigest ?? ""));
        return string.Join("\n", lines);
    }

    public static string ApplyStatus(ImpactApplyView r) =>
        "已重建：applied=" + r.Applied + " · 重析 affected=" + (r.Reanalysis?.Affected ?? "") + "（手工项未自动执行，见 not_executed）";

    public static string Verify(ImpactVerifyView v) =>
        "报告复核 " + v.ReportId + " · ok=" + v.Ok + " valid=" + v.Valid + " stale=" + v.Stale +
        " · digest_match=" + v.DigestMatch + " id_match=" + v.IdMatch + " schema_ok=" + v.SchemaOk +
        " · snapshot_checked=" + v.SnapshotChecked + " snapshot_matches=" + v.SnapshotMatches +
        " · current_snapshot_digest=" + v.CurrentSnapshotDigest + " · verify_digest=" + v.VerifyDigest +
        " · issues=" + v.Issues + (v.StaleTruth ? " · 证据快照已变 stale：报告是当时证据，不是当前状态 → 重新 analyze" : "");

    public static string VerifyStatus(ImpactVerifyView v) =>
        "已复核：valid=" + v.Valid + " stale=" + v.Stale;

    public static string ReportList(ImpactListView l)
    {
        var lines = new List<string> { "影响报告列表 count=" + l.Count + " invalid=" + l.Invalid };
        foreach (var r in l.Reports)
        {
            lines.Add(r.Id + " mode=" + r.Mode + " valid=" + r.Valid + " affected=" + r.Affected + " complete=" + r.Complete +
                " digest=" + ShortDigest(r.ReportDigest) + " path=" + r.Path);
        }
        return string.Join("\n", lines);
    }

    public static string ListStatus(ImpactListView l) =>
        "已列出：" + l.Count + " 份已保存报告（invalid=" + l.InvalidCountText + "）";

    public static string SaveResult(ImpactSaveView s) =>
        "保存回执 " + s.ReportId + " · saved=" + s.Saved + " already=" + s.Already + " path=" + s.Path + " · report_digest=" + s.ReportDigest;

    public static string SaveStatus(ImpactSaveView s) =>
        "已保存：" + s.Path + " already=" + s.Already;
}
