namespace NFStudio.App.Core.Domain.Induction;

/// <summary>A-02：induction 草案（nf-recipe-induction/1）的 typed view。字符串字段沿用旧 S(...) 语义：缺失/JSON null 为空串。</summary>
public sealed class InductionDraftView
{
    public string Id { get; init; } = "";
    public string State { get; init; } = "";
    public string InductionDigest { get; init; } = "";
    public IReadOnlyList<InductionCandidateView> Candidates { get; init; } = Array.Empty<InductionCandidateView>();
}

/// <summary>候选的一条 evidence（只取 object 条目）：sid / 块路径 / 可选引文。</summary>
public sealed class InductionEvidenceView
{
    public string Sid { get; init; } = "";
    public string Path { get; init; } = "";
    public string Quote { get; init; } = "";
}

/// <summary>一条候选：kind/cid/status/support/coverage/evidence + 可编辑 proposal + diff/original_proposal 文本。</summary>
public sealed class InductionCandidateView
{
    public string Kind { get; init; } = "";
    public string Cid { get; init; } = "";
    public string Status { get; init; } = "";
    public string Support { get; init; } = "";
    public string Coverage { get; init; } = "";
    public IReadOnlyList<InductionEvidenceView> Evidence { get; init; } = Array.Empty<InductionEvidenceView>();

    /// <summary>旧 `c["original_proposal"] is null` 的否定：属性存在且不是 JSON null（空串/空对象也算 present）。</summary>
    public bool HasOriginalProposal { get; init; }
    public bool OriginalProposalIsObject { get; init; }
    public string OriginalProposalText { get; init; } = "";

    /// <summary>旧 `c["proposal"]` 是对象：false 时 Proposal 是空对象（旧 `?? new()`）。</summary>
    public bool ProposalIsObject { get; init; }
    public InductionProposal Proposal { get; init; } = InductionProposal.Empty();

    /// <summary>旧 `c["diff"]` 是非空数组（详情里才带 diff）。</summary>
    public bool DiffIsNonEmptyArray { get; init; }
    /// <summary>旧 `c["diff"]?.ToJsonString()`：diff 缺失或 JSON null 时为 null（旧 `?? "[]"` 由文案层处理）。</summary>
    public string? DiffText { get; init; }
}

public sealed class InductionIssueView
{
    public string Code { get; init; } = "";
    public string Path { get; init; } = "";
    public string Message { get; init; } = "";
    public string Fix { get; init; } = "";
}

public sealed class InductionInstanceCheckView
{
    public string Sid { get; init; } = "";
    public string SameShape { get; init; } = "";
}

/// <summary>shape_check 的读面：同形/同文文本、骨架 markdown、逐样例同形回放。</summary>
public sealed class InductionShapeCheckView
{
    public string SameShape { get; init; } = "";
    public string SameText { get; init; } = "";
    public string SkeletonMarkdown { get; init; } = "";
    public IReadOnlyList<InductionInstanceCheckView> InstanceChecks { get; init; } = Array.Empty<InductionInstanceCheckView>();
}

/// <summary>induction-check 的 report 读面（verdict/ok/state/induction_digest/shape_check/issues）。</summary>
public sealed class InductionCheckReportView
{
    public string Verdict { get; init; } = "";
    public string Ok { get; init; } = "";
    public string State { get; init; } = "";
    public string InductionDigest { get; init; } = "";
    public InductionShapeCheckView? ShapeCheck { get; init; }
    public IReadOnlyList<InductionIssueView> Issues { get; init; } = Array.Empty<InductionIssueView>();
}

/// <summary>induction-check 的 result 读面：draft（更新后的草案，可能缺失）与 report（可能缺失）。</summary>
public sealed class InductionCheckView
{
    public InductionDraftView? Draft { get; init; }
    public InductionCheckReportView? Report { get; init; }
}

/// <summary>apply 结果里的新对象引用（recipe / spec / template / graph）：id + path。</summary>
public sealed class InductionRefView
{
    public string Id { get; init; } = "";
    public string Path { get; init; } = "";
}

/// <summary>induction-apply 的 result 读面：新对象引用、digest、already_applied 与 applied draft。</summary>
public sealed class InductionApplyView
{
    public InductionRefView? Recipe { get; init; }
    public InductionRefView? Spec { get; init; }
    public InductionRefView? Template { get; init; }
    public InductionRefView? Graph { get; init; }
    public string InductionDigest { get; init; } = "";
    public string AlreadyApplied { get; init; } = "";
    public InductionDraftView? Draft { get; init; }
}
