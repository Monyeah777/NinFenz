namespace NFStudio.App.Core.Domain.Induction;

/// <summary>A-02：InductionPage 的旧展示文案逐字组装（候选行/详情/证据/校验/入库）；页面只赋值，不再拼 JSON。</summary>
public static class InductionText
{
    public static string StartStatus(InductionDraftView? draft, int candidateCount) =>
        CoreUxText.Format("UxCode_Induction_StartStatusFormat", draft?.State ?? "", candidateCount);

    public static string DigestLine(InductionDraftView draft) =>
        "induction_id=" + draft.Id + " · state=" + draft.State + " · induction_digest=" + draft.InductionDigest;

    /// <summary>旧 SetDraft 的列表行：evidence 取 distinct 排序后的 sid（只有 object 条目），proposal 取紧凑 JSON 截 70 字。
    /// original_proposal 非 null → " (edited)"。</summary>
    public static string CandidateLine(InductionCandidateView c)
    {
        var ev = string.Join(",", c.Evidence.Select(x => x.Sid).Distinct().OrderBy(x => x));
        var orig = c.HasOriginalProposal ? " (edited)" : "";
        var prop = c.ProposalIsObject ? c.Proposal.CompactText : "";
        if (prop.Length > 70) prop = prop[..70] + "…";
        return c.Kind + " · " + c.Cid + " · " + c.Status + " · support=" + c.Support +
            " · coverage=" + c.Coverage + " · evidence=" + ev + orig + " · " + prop;
    }

    public static string CandidateDetail(InductionCandidateView c) =>
        CoreUxText.Format("UxCode_Induction_CandidateDetailFormat",
            c.Kind, c.Cid, c.Status, c.Support, c.Coverage);

    /// <summary>旧 UpdateDetail 的证据行：每条 object evidence 的 sid @ path（quote 非空才带引文）+ 非空 diff + 对象原提案。</summary>
    public static string EvidenceLine(InductionCandidateView c)
    {
        var ev = new List<string>();
        foreach (var e in c.Evidence)
            ev.Add(e.Sid + " @ " + e.Path + (e.Quote.Length > 0 ? CoreUxText.Format("UxCode_Induction_QuoteSuffixFormat", e.Quote) : ""));
        return CoreUxText.Get("UxCode_Induction_EvidenceHeader") + string.Join(" | ", ev) +
            (c.DiffIsNonEmptyArray ? " · diff=" + (c.DiffText ?? "") : "") +
            (c.OriginalProposalIsObject ? CoreUxText.Format("UxCode_Induction_OriginalProposalSuffixFormat", c.OriginalProposalText) : "");
    }

    public static string DecideStatus(string action, string cid) =>
        CoreUxText.Format("UxCode_Induction_DecideStatusFormat",
            action == "accept" ? CoreUxText.Get("UxCode_Induction_AcceptVerb") : CoreUxText.Get("UxCode_Induction_RejectVerb"), cid);

    /// <summary>旧 `c2?["diff"]?.ToJsonString() ?? "[]"`：diff 缺失/JSON null → "[]"。</summary>
    public static string EditStatus(string cid, InductionCandidateView? candidate) =>
        CoreUxText.Format("UxCode_Induction_EditStatusFormat", cid, candidate?.Status ?? "", candidate?.DiffText ?? "[]");

    public static string CheckStatus(InductionCheckReportView report)
    {
        var sc = report.ShapeCheck;
        return CoreUxText.Format("UxCode_Induction_CheckStatusFormat",
            report.Verdict, report.Ok, report.State, report.InductionDigest,
            sc?.SameShape ?? "", sc?.SameText ?? "");
    }

    public static string ShapePreview(InductionCheckReportView report)
    {
        var sc = report.ShapeCheck;
        var sk = sc?.SkeletonMarkdown ?? "";
        var inst = new List<string>();
        if (sc is not null)
            foreach (var ic in sc.InstanceChecks) inst.Add(ic.Sid + ":" + ic.SameShape);
        return CoreUxText.Format("UxCode_Induction_ShapePreviewFormat", sk, string.Join(" ", inst));
    }

    public static string IssueLine(InductionIssueView it) =>
        it.Code + " · " + it.Path + " · " + it.Message + " · fix: " + it.Fix;

    public static string ApplyStatus(InductionApplyView r) =>
        CoreUxText.Format("UxCode_Induction_ApplyStatusFormat",
            r.Recipe?.Id ?? "", r.Template?.Id ?? "", r.Spec?.Id ?? "", r.InductionDigest, r.AlreadyApplied);

    public static string AppliedText(InductionApplyView r) =>
        CoreUxText.Format("UxCode_Induction_AppliedTextFormat",
            r.Recipe?.Path ?? "", r.Spec?.Path ?? "", r.Template?.Path ?? "", r.Graph?.Path ?? "",
            r.Recipe?.Id ?? "", r.Spec?.Path ?? "", r.Recipe?.Id ?? "");
}
