using System.Text.Json.Serialization;

namespace NFStudio.App.Core.Domain.Reflow;

/// <summary>A-02：ReflowPage 的 typed 读面（回槽草案/校验报告/入库结果）。页面只读这些视图，不再接触 JSON 节点。</summary>
public sealed class ReflowOrderRefView
{
    [JsonPropertyName("order_id")] public string? OrderId { get; init; }
    [JsonPropertyName("revision")] public long? Revision { get; init; }
}

public sealed class ReflowRunRefView
{
    [JsonPropertyName("run_dir")] public string? RunDir { get; init; }
}

public sealed class ReflowAnchorView
{
    [JsonPropertyName("start")] public long? Start { get; init; }
    [JsonPropertyName("end")] public long? End { get; init; }
}

public sealed class ReflowBlockView
{
    [JsonPropertyName("block_id")] public string? BlockId { get; init; }
    [JsonPropertyName("block_type")] public string? BlockType { get; init; }
    [JsonPropertyName("block_hash")] public string? BlockHash { get; init; }
    [JsonPropertyName("text")] public string? Text { get; init; }
    [JsonPropertyName("text_digest")] public string? TextDigest { get; init; }
    [JsonPropertyName("anchor")] public ReflowAnchorView? Anchor { get; init; }
}

public sealed class ReflowSourceView
{
    [JsonPropertyName("order_ref")] public ReflowOrderRefView? OrderRef { get; init; }
    [JsonPropertyName("run_ref")] public ReflowRunRefView? RunRef { get; init; }
    [JsonPropertyName("document_id")] public string? DocumentId { get; init; }
    [JsonPropertyName("blocks")] public List<ReflowBlockView>? Blocks { get; init; }
}

/// <summary>decision.slot 的展示字段（slot_id/name）。</summary>
public sealed class ReflowDecisionSlotView
{
    [JsonPropertyName("slot_id")] public string? SlotId { get; init; }
    [JsonPropertyName("name")] public string? Name { get; init; }
}

/// <summary>decision.asset 的展示字段（id）。</summary>
public sealed class ReflowDecisionAssetView
{
    [JsonPropertyName("id")] public string? Id { get; init; }
}

/// <summary>decision.rule 的展示字段（landing/applies_to）。</summary>
public sealed class ReflowDecisionRuleView
{
    [JsonPropertyName("landing")] public string? Landing { get; init; }
    [JsonPropertyName("applies_to")] public string? AppliesTo { get; init; }
}

public sealed class ReflowSelectorView
{
    [JsonPropertyName("block_id")] public string? BlockId { get; init; }
}

public sealed class ReflowDecisionView
{
    [JsonPropertyName("id")] public string? Id { get; init; }
    [JsonPropertyName("role")] public string? Role { get; init; }
    [JsonPropertyName("selector")] public ReflowSelectorView? Selector { get; init; }
    [JsonPropertyName("slot")] public ReflowDecisionSlotView? Slot { get; init; }
    [JsonPropertyName("asset")] public ReflowDecisionAssetView? Asset { get; init; }
    [JsonPropertyName("rule")] public ReflowDecisionRuleView? Rule { get; init; }
    [JsonPropertyName("reason")] public string? Reason { get; init; }
}

public sealed class ReflowReplayView
{
    [JsonPropertyName("compare_rule")] public string? CompareRule { get; init; }
    [JsonPropertyName("matched")] public bool? Matched { get; init; }
    [JsonPropertyName("expected_digest")] public string? ExpectedDigest { get; init; }
    [JsonPropertyName("actual_digest")] public string? ActualDigest { get; init; }
}

/// <summary>nf-recipe-reflow/1 草案的页面读面（id/state/digest/来源/决定/回放）。</summary>
public sealed class ReflowDraftView
{
    [JsonPropertyName("id")] public string? Id { get; init; }
    [JsonPropertyName("state")] public string? State { get; init; }
    [JsonPropertyName("reflow_digest")] public string? ReflowDigest { get; init; }
    [JsonPropertyName("source")] public ReflowSourceView? Source { get; init; }
    [JsonPropertyName("decisions")] public List<ReflowDecisionView>? Decisions { get; init; }
    [JsonPropertyName("replay")] public ReflowReplayView? Replay { get; init; }
}

/// <summary>check report 的 issue 行。</summary>
public sealed class ReflowIssueView
{
    [JsonPropertyName("code")] public string? Code { get; init; }
    [JsonPropertyName("path")] public string? Path { get; init; }
    [JsonPropertyName("message")] public string? Message { get; init; }
    [JsonPropertyName("fix")] public string? Fix { get; init; }
}

public sealed class ReflowCoverageView
{
    [JsonPropertyName("covered")] public long? Covered { get; init; }
    [JsonPropertyName("total_blocks")] public long? TotalBlocks { get; init; }
    [JsonPropertyName("missing")] public List<string>? Missing { get; init; }
    [JsonPropertyName("overlap")] public List<string>? Overlap { get; init; }
}

/// <summary>nf-recipe-reflow-check/1 的页面读面。</summary>
public sealed class ReflowCheckReportView
{
    [JsonPropertyName("reflow_digest")] public string? ReflowDigest { get; init; }
    [JsonPropertyName("verdict")] public string? Verdict { get; init; }
    [JsonPropertyName("ok")] public bool? Ok { get; init; }
    [JsonPropertyName("state")] public string? State { get; init; }
    [JsonPropertyName("replay")] public ReflowReplayView? Replay { get; init; }
    [JsonPropertyName("coverage")] public ReflowCoverageView? Coverage { get; init; }
    [JsonPropertyName("issues")] public List<ReflowIssueView>? Issues { get; init; }
}

/// <summary>reflow-check 的响应：report + 可能回写的 draft。</summary>
public sealed class ReflowCheckView
{
    [JsonPropertyName("report")] public ReflowCheckReportView? Report { get; init; }
    [JsonPropertyName("reflow")] public ReflowDraftView? Reflow { get; init; }
}

/// <summary>入库产物条目（recipe/spec/template 共用；template 额外有 tree）。</summary>
public sealed class ReflowAppliedRefView
{
    [JsonPropertyName("id")] public string? Id { get; init; }
    [JsonPropertyName("version")] public string? Version { get; init; }
    [JsonPropertyName("digest")] public string? Digest { get; init; }
    [JsonPropertyName("path")] public string? Path { get; init; }
    [JsonPropertyName("tree")] public string? Tree { get; init; }
}

public sealed class ReflowAppliedAssetView
{
    [JsonPropertyName("id")] public string? Id { get; init; }
    [JsonPropertyName("kind")] public string? Kind { get; init; }
    [JsonPropertyName("digest")] public string? Digest { get; init; }
    [JsonPropertyName("path")] public string? Path { get; init; }
}

public sealed class ReflowAppliedRuleView
{
    [JsonPropertyName("id")] public string? Id { get; init; }
    [JsonPropertyName("severity")] public string? Severity { get; init; }
    [JsonPropertyName("description")] public string? Description { get; init; }
}

/// <summary>reflow-apply 的响应（页面展示的 recipe/template/spec/assets/rules + 回写 draft）。</summary>
public sealed class ReflowApplyView
{
    [JsonPropertyName("recipe")] public ReflowAppliedRefView? Recipe { get; init; }
    [JsonPropertyName("template")] public ReflowAppliedRefView? Template { get; init; }
    [JsonPropertyName("spec")] public ReflowAppliedRefView? Spec { get; init; }
    [JsonPropertyName("reflow_digest")] public string? ReflowDigest { get; init; }
    [JsonPropertyName("already_applied")] public bool? AlreadyApplied { get; init; }
    [JsonPropertyName("assets")] public List<ReflowAppliedAssetView>? Assets { get; init; }
    [JsonPropertyName("rules")] public List<ReflowAppliedRuleView>? Rules { get; init; }
    [JsonPropertyName("reflow")] public ReflowDraftView? Reflow { get; init; }
}
