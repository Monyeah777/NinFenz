namespace NFStudio.App.Core.Domain.Induction;

/// <summary>A-02：InductionPage 的旧展示文案逐字组装（候选行/详情/证据/校验/入库）；页面只赋值，不再拼 JSON。</summary>
public static class InductionText
{
    public static string StartStatus(InductionDraftView? draft, int candidateCount) =>
        "已打开反推草案（state=" + (draft?.State ?? "") + "）· 候选 " + candidateCount + " 条；请逐条接受/修改/丢弃后 check";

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
        "选中 " + c.Kind + " 候选 " + c.Cid + " · status=" + c.Status +
        " · support=" + c.Support + " / coverage=" + c.Coverage + " · 候选不是事实，接受/修改才进最终做法";

    /// <summary>旧 UpdateDetail 的证据行：每条 object evidence 的 sid @ path（quote 非空才带引文）+ 非空 diff + 对象原提案。</summary>
    public static string EvidenceLine(InductionCandidateView c)
    {
        var ev = new List<string>();
        foreach (var e in c.Evidence)
            ev.Add(e.Sid + " @ " + e.Path + (e.Quote.Length > 0 ? " 引文：" + e.Quote : ""));
        return "证据（来源样例 + 块路径）：" + string.Join(" | ", ev) +
            (c.DiffIsNonEmptyArray ? " · diff=" + (c.DiffText ?? "") : "") +
            (c.OriginalProposalIsObject ? " · 原提案=" + c.OriginalProposalText : "");
    }

    public static string DecideStatus(string action, string cid) =>
        "已" + (action == "accept" ? "接受" : "丢弃") + " " + cid + "；改过候选后请重新 check（同形/摘要会重算）。";

    /// <summary>旧 `c2?["diff"]?.ToJsonString() ?? "[]"`：diff 缺失/JSON null → "[]"。</summary>
    public static string EditStatus(string cid, InductionCandidateView? candidate) =>
        "已修改 " + cid + " · status=" + (candidate?.Status ?? "") + " · diff=" + (candidate?.DiffText ?? "[]");

    public static string CheckStatus(InductionCheckReportView report)
    {
        var sc = report.ShapeCheck;
        return "verdict=" + report.Verdict + " · ok=" + report.Ok + " · state=" + report.State +
            " · induction_digest=" + report.InductionDigest +
            " · 空输入同形 same_shape=" + (sc?.SameShape ?? "") + " · same_text=" + (sc?.SameText ?? "") + "（同形≠同文）";
    }

    public static string ShapePreview(InductionCheckReportView report)
    {
        var sc = report.ShapeCheck;
        var sk = sc?.SkeletonMarkdown ?? "";
        var inst = new List<string>();
        if (sc is not null)
            foreach (var ic in sc.InstanceChecks) inst.Add(ic.Sid + ":" + ic.SameShape);
        return "空/占位输入生成骨架（不是最终成品）：\n" + sk + "\n样例实例回放同形：" + string.Join(" ", inst);
    }

    public static string IssueLine(InductionIssueView it) =>
        it.Code + " · " + it.Path + " · " + it.Message + " · fix: " + it.Fix;

    public static string ApplyStatus(InductionApplyView r) =>
        "已入库新做法：recipe=" + (r.Recipe?.Id ?? "") + " · template=" + (r.Template?.Id ?? "") +
        " · spec=" + (r.Spec?.Id ?? "") + " · induction_digest=" + r.InductionDigest +
        " · already_applied=" + r.AlreadyApplied;

    public static string AppliedText(InductionApplyView r) =>
        "新对象：" + (r.Recipe?.Path ?? "") + " · " + (r.Spec?.Path ?? "") + " · " + (r.Template?.Path ?? "") +
        " · " + (r.Graph?.Path ?? "") + "\n下一单：recipe start " + (r.Recipe?.Id ?? "") + " --spec " + (r.Spec?.Path ?? "") +
        " · 做法卡：recipe card " + (r.Recipe?.Id ?? "");
}
