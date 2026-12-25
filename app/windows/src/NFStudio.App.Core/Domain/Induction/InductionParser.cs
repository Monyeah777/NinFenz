using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.Induction;

/// <summary>A-02：InductionPage 核心响应 → typed view 的唯一边界。根不是 object 返回 null，
/// 由页面沿用旧 Err / 未返回 report / no-op SetDraft 分支；所有嵌套读字段与旧页一致。</summary>
public static class InductionParser
{
    /// <summary>start / accept / reject / edit 的 result：旧页要求结果是对象 → 草案 view（非 object → null）。</summary>
    public static InductionDraftView? Draft(CoreResponse response)
    {
        var root = InductionJson.Root(response);
        return root is null ? null : ParseDraft(root.Value);
    }

    public static InductionDraftView ParseDraft(JsonElement draft)
    {
        var candidates = new List<InductionCandidateView>();
        foreach (var item in InductionJson.ObjectItems(draft, "candidates"))
            candidates.Add(ParseCandidate(item));
        return new InductionDraftView
        {
            Id = InductionJson.Read(draft, "id"),
            State = InductionJson.Read(draft, "state"),
            InductionDigest = InductionJson.Read(draft, "induction_digest"),
            Candidates = candidates,
        };
    }

    public static InductionCandidateView ParseCandidate(JsonElement c)
    {
        var evidence = new List<InductionEvidenceView>();
        foreach (var e in InductionJson.ObjectItems(c, "evidence"))
            evidence.Add(new InductionEvidenceView
            {
                Sid = InductionJson.Read(e, "sid"),
                Path = InductionJson.Read(e, "path"),
                Quote = InductionJson.Read(e, "quote"),
            });
        var original = InductionJson.Property(c, "original_proposal");
        var proposal = InductionJson.Property(c, "proposal");
        var proposalIsObject = proposal is not null && proposal.Value.ValueKind == JsonValueKind.Object;
        var diff = InductionJson.Property(c, "diff");
        return new InductionCandidateView
        {
            Kind = InductionJson.Read(c, "kind"),
            Cid = InductionJson.Read(c, "cid"),
            Status = InductionJson.Read(c, "status"),
            Support = InductionJson.Read(c, "support"),
            Coverage = InductionJson.Read(c, "coverage"),
            Evidence = evidence,
            HasOriginalProposal = !InductionJson.IsNull(original),
            OriginalProposalIsObject = original is not null && original.Value.ValueKind == JsonValueKind.Object,
            OriginalProposalText = original is not null && original.Value.ValueKind == JsonValueKind.Object ? InductionJson.Compact(original.Value) : "",
            ProposalIsObject = proposalIsObject,
            Proposal = proposalIsObject ? InductionProposal.FromElement(proposal.GetValueOrDefault()) : InductionProposal.Empty(),
            DiffIsNonEmptyArray = diff is not null && diff.Value.ValueKind == JsonValueKind.Array && diff.Value.GetArrayLength() > 0,
            DiffText = InductionJson.IsNull(diff) ? null : InductionJson.Compact(diff.GetValueOrDefault()),
        };
    }

    /// <summary>induction-check result：draft / report 都只在是 object 时存在。</summary>
    public static InductionCheckView? Check(CoreResponse response)
    {
        var root = InductionJson.Root(response);
        if (root is null) return null;
        var draft = InductionJson.Object(root, "draft");
        var report = InductionJson.Object(root, "report");
        return new InductionCheckView
        {
            Draft = draft is null ? null : ParseDraft(draft.Value),
            Report = report is null ? null : ParseReport(report.Value),
        };
    }

    public static InductionCheckReportView ParseReport(JsonElement report)
    {
        var shape = InductionJson.Object(report, "shape_check");
        var issues = new List<InductionIssueView>();
        foreach (var it in InductionJson.ObjectItems(report, "issues"))
            issues.Add(new InductionIssueView
            {
                Code = InductionJson.Read(it, "code"),
                Path = InductionJson.Read(it, "path"),
                Message = InductionJson.Read(it, "message"),
                Fix = InductionJson.Read(it, "fix"),
            });
        return new InductionCheckReportView
        {
            Verdict = InductionJson.Read(report, "verdict"),
            Ok = InductionJson.Read(report, "ok"),
            State = InductionJson.Read(report, "state"),
            InductionDigest = InductionJson.Read(report, "induction_digest"),
            ShapeCheck = shape is null ? null : ParseShapeCheck(shape.Value),
            Issues = issues,
        };
    }

    public static InductionShapeCheckView ParseShapeCheck(JsonElement sc)
    {
        var checks = new List<InductionInstanceCheckView>();
        foreach (var it in InductionJson.ObjectItems(sc, "instance_checks"))
            checks.Add(new InductionInstanceCheckView
            {
                Sid = InductionJson.Read(it, "sid"),
                SameShape = InductionJson.Read(it, "same_shape"),
            });
        return new InductionShapeCheckView
        {
            SameShape = InductionJson.Read(sc, "same_shape"),
            SameText = InductionJson.Read(sc, "same_text"),
            SkeletonMarkdown = InductionJson.Read(sc, "skeleton_markdown"),
            InstanceChecks = checks,
        };
    }

    /// <summary>induction-apply result：recipe/spec/template/graph 是 object 时才取 id/path；draft 是 object 时才刷新。</summary>
    public static InductionApplyView? Apply(CoreResponse response)
    {
        var root = InductionJson.Root(response);
        if (root is null) return null;
        var r = root.Value;
        return new InductionApplyView
        {
            Recipe = Ref(r, "recipe"),
            Spec = Ref(r, "spec"),
            Template = Ref(r, "template"),
            Graph = Ref(r, "graph"),
            InductionDigest = InductionJson.Read(r, "induction_digest"),
            AlreadyApplied = InductionJson.Read(r, "already_applied"),
            Draft = InductionJson.Object(r, "draft") is { } d ? ParseDraft(d) : null,
        };
    }

    private static InductionRefView? Ref(JsonElement root, string name)
    {
        var node = InductionJson.Object(root, name);
        if (node is null) return null;
        return new InductionRefView
        {
            Id = InductionJson.Read(node, "id"),
            Path = InductionJson.Read(node, "path"),
        };
    }
}
