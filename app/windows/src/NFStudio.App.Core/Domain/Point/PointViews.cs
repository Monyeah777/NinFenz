using System.Text.Json;
using System.Text.Json.Serialization;

namespace NFStudio.App.Core.Domain.Point;

/// <summary>A-02：PointPage 的 typed 读面。核心响应只在 Domain/Point 解析；页面只读这些视图，不接触 JSON 节点。</summary>
public sealed class PointIssueView
{
    [JsonPropertyName("code")] public string? Code { get; init; }
    [JsonPropertyName("path")] public string? Path { get; init; }
    [JsonPropertyName("message")] public string? Message { get; init; }
    [JsonPropertyName("fix")] public string? Fix { get; init; }
}

/// <summary>point-list / point-usage 的 invalid 行。</summary>
public sealed class PointInvalidView
{
    [JsonPropertyName("path")] public string? Path { get; init; }
    [JsonPropertyName("message")] public string? Message { get; init; }
}

public sealed class PointByFormView
{
    [JsonPropertyName("longform")] public long? Longform { get; init; }
    [JsonPropertyName("card")] public long? Card { get; init; }
    [JsonPropertyName("qa")] public long? Qa { get; init; }
}

/// <summary>usage 计数（point-list 的 usage 与 point-usage 的 summary 同形）。</summary>
public sealed class PointUsageSummaryView
{
    [JsonPropertyName("total")] public long? Total { get; init; }
    [JsonPropertyName("fresh")] public long? Fresh { get; init; }
    [JsonPropertyName("stale")] public long? Stale { get; init; }
    [JsonPropertyName("by_form")] public PointByFormView? ByForm { get; init; }
}

public sealed class PointListItemView
{
    [JsonPropertyName("id")] public string? Id { get; init; }
    [JsonPropertyName("title")] public string? Title { get; init; }
    [JsonPropertyName("statement")] public string? Statement { get; init; }
    /// <summary>labels 是 JSON 数组；旧页面用 S() 显示为 JSON 文本。</summary>
    [JsonPropertyName("labels")] public JsonElement? Labels { get; init; }
    [JsonPropertyName("version")] public long? Version { get; init; }
    [JsonPropertyName("point_digest")] public string? PointDigest { get; init; }
    [JsonPropertyName("state")] public string? State { get; init; }
    [JsonPropertyName("updated_at")] public string? UpdatedAt { get; init; }
    [JsonPropertyName("usage")] public PointUsageSummaryView? Usage { get; init; }
}

public sealed class PointListView
{
    [JsonPropertyName("points")] public List<PointListItemView?>? Points { get; init; }
    [JsonPropertyName("count")] public long? Count { get; init; }
    [JsonPropertyName("scanned")] public long? Scanned { get; init; }
    [JsonPropertyName("invalid")] public List<PointInvalidView?>? Invalid { get; init; }
}

/// <summary>source 的 claim_refs / input_refs 条目；同一个 typed 形状覆盖两种引用。</summary>
public sealed class PointSourceRefView
{
    [JsonPropertyName("ledger_id")] public string? LedgerId { get; init; }
    [JsonPropertyName("claim_id")] public string? ClaimId { get; init; }
    [JsonPropertyName("evidence_sha256")] public string? EvidenceSha256 { get; init; }
    [JsonPropertyName("ledger_sha256")] public string? LedgerSha256 { get; init; }
    [JsonPropertyName("ledger_path")] public string? LedgerPath { get; init; }
    [JsonPropertyName("kind")] public string? Kind { get; init; }
    [JsonPropertyName("id")] public string? Id { get; init; }
    [JsonPropertyName("digest")] public string? Digest { get; init; }
    [JsonPropertyName("locator")] public string? Locator { get; init; }

    /// <summary>该条目来自哪个数组："claim"（claim_refs）或 "input"（input_refs）；仅域内拍平用。</summary>
    [JsonIgnore] public string ListKind { get; init; } = "";
}

public sealed class PointSourceView
{
    [JsonPropertyName("claim_refs")] public List<PointSourceRefView?>? ClaimRefs { get; init; }
    [JsonPropertyName("input_refs")] public List<PointSourceRefView?>? InputRefs { get; init; }
}

/// <summary>nf-point-unit/1 的展示字段。</summary>
public sealed class PointUnitView
{
    [JsonPropertyName("id")] public string? Id { get; init; }
    [JsonPropertyName("version")] public long? Version { get; init; }
    [JsonPropertyName("title")] public string? Title { get; init; }
    [JsonPropertyName("statement")] public string? Statement { get; init; }
    [JsonPropertyName("labels")] public JsonElement? Labels { get; init; }
    [JsonPropertyName("source")] public PointSourceView? Source { get; init; }
    [JsonPropertyName("created_at")] public string? CreatedAt { get; init; }
    [JsonPropertyName("updated_at")] public string? UpdatedAt { get; init; }
    [JsonPropertyName("by")] public string? By { get; init; }
    [JsonPropertyName("point_digest")] public string? PointDigest { get; init; }
}

public sealed class PointVersionView
{
    [JsonPropertyName("version")] public long? Version { get; init; }
    [JsonPropertyName("point_digest")] public string? PointDigest { get; init; }
    [JsonPropertyName("updated_at")] public string? UpdatedAt { get; init; }
    [JsonPropertyName("by")] public string? By { get; init; }
    [JsonPropertyName("is_current")] public bool? IsCurrent { get; init; }
}

/// <summary>point-show 的响应：point 为 null 时页面沿用旧的 Err 回退。</summary>
public sealed class PointShowView
{
    [JsonPropertyName("found")] public bool? Found { get; init; }
    [JsonPropertyName("point")] public PointUnitView? Point { get; init; }
    [JsonPropertyName("state")] public string? State { get; init; }
    [JsonPropertyName("issues")] public List<PointIssueView?>? Issues { get; init; }
    [JsonPropertyName("current_version")] public long? CurrentVersion { get; init; }
    [JsonPropertyName("is_current")] public bool? IsCurrent { get; init; }
    [JsonPropertyName("versions")] public List<PointVersionView?>? Versions { get; init; }

    /// <summary>claim_refs 在前、input_refs 在后的拍平来源清单（旧页 _sources 的顺序）。</summary>
    [JsonIgnore] public List<PointSourceRefView> Sources { get; internal set; } = new();
}

public sealed class PointUsageRowView
{
    [JsonPropertyName("form")] public string? Form { get; init; }
    [JsonPropertyName("view_id")] public string? ViewId { get; init; }
    [JsonPropertyName("doc")] public string? Doc { get; init; }
    [JsonPropertyName("path")] public string? Path { get; init; }
    [JsonPropertyName("state")] public string? State { get; init; }
    [JsonPropertyName("stale")] public bool? Stale { get; init; }
    [JsonPropertyName("point_version")] public long? PointVersion { get; init; }
    [JsonPropertyName("point_digest")] public string? PointDigest { get; init; }
    [JsonPropertyName("render_digest")] public string? RenderDigest { get; init; }
    [JsonPropertyName("locator")] public string? Locator { get; init; }
    [JsonPropertyName("address")] public string? Address { get; init; }
}

/// <summary>point-usage 的响应；used_by 必须存在且为数组页面才展示（否则按旧逻辑 Err）。</summary>
public sealed class PointUsageView
{
    [JsonPropertyName("point_id")] public string? PointId { get; init; }
    [JsonPropertyName("point_version")] public long? PointVersion { get; init; }
    [JsonPropertyName("point_digest")] public string? PointDigest { get; init; }
    [JsonPropertyName("point_state")] public string? PointState { get; init; }
    [JsonPropertyName("by_form")] public PointByFormView? ByForm { get; init; }
    [JsonPropertyName("summary")] public PointUsageSummaryView? Summary { get; init; }
    [JsonPropertyName("used_by")] public List<PointUsageRowView?>? UsedBy { get; init; }
    [JsonPropertyName("scope")] public JsonElement? Scope { get; init; }
    [JsonPropertyName("usage_digest")] public string? UsageDigest { get; init; }
    [JsonPropertyName("invalid")] public List<PointInvalidView?>? Invalid { get; init; }
}

/// <summary>nf-point-view-state/1（point-view-show 单条 response 或 views 数组元素）。</summary>
public sealed class PointViewStateView
{
    [JsonPropertyName("view")] public PointViewRecordView? View { get; init; }
    [JsonPropertyName("view_id")] public string? ViewId { get; init; }
    [JsonPropertyName("form")] public string? Form { get; init; }
    [JsonPropertyName("state")] public string? State { get; init; }
    [JsonPropertyName("stale")] public bool? Stale { get; init; }
    [JsonPropertyName("rendered_text")] public string? RenderedText { get; init; }
    [JsonPropertyName("render_digest")] public string? RenderDigest { get; init; }
    [JsonPropertyName("point_digest")] public string? PointDigest { get; init; }
    [JsonPropertyName("point_version")] public long? PointVersion { get; init; }
    [JsonPropertyName("current_point_version")] public long? CurrentPointVersion { get; init; }
    [JsonPropertyName("current_point_digest")] public string? CurrentPointDigest { get; init; }
}

/// <summary>view_state 里内嵌的原始 view 记录（页面只读 qa 的 question）。</summary>
public sealed class PointViewRecordView
{
    [JsonPropertyName("question")] public string? Question { get; init; }
}

/// <summary>point-view-show 的列表响应；views 缺失/非数组时 parser 返回 null。</summary>
public sealed class PointViewsView
{
    [JsonPropertyName("point_id")] public string? PointId { get; init; }
    [JsonPropertyName("views")] public List<PointViewStateView?>? Views { get; init; }
    [JsonPropertyName("count")] public long? Count { get; init; }
    [JsonPropertyName("invalid")] public List<PointInvalidView?>? Invalid { get; init; }
}

/// <summary>point-render / point-view-create 的响应（页面只读统计字段）。</summary>
public sealed class PointRenderView
{
    [JsonPropertyName("action")] public string? Action { get; init; }
    [JsonPropertyName("already")] public bool? Already { get; init; }
    [JsonPropertyName("changed")] public long? Changed { get; init; }
    [JsonPropertyName("total")] public long? Total { get; init; }
    [JsonPropertyName("point_id")] public string? PointId { get; init; }
    [JsonPropertyName("point_version")] public long? PointVersion { get; init; }
    [JsonPropertyName("point_digest")] public string? PointDigest { get; init; }
}

/// <summary>point-create / point-edit 的响应。</summary>
public sealed class PointOperationView
{
    [JsonPropertyName("action")] public string? Action { get; init; }
    [JsonPropertyName("ok")] public bool? Ok { get; init; }
    [JsonPropertyName("already")] public bool? Already { get; init; }
    [JsonPropertyName("point")] public PointUnitView? Point { get; init; }
    [JsonPropertyName("previous_version")] public long? PreviousVersion { get; init; }
    /// <summary>changed 是字符串数组；旧页面用 S() 显示为 JSON 文本。</summary>
    [JsonPropertyName("changed")] public JsonElement? Changed { get; init; }
}

/// <summary>三形态预览的全部控件文案（由 PointText.Preview 从 typed views 构建）。</summary>
public sealed class PointPreviewView
{
    public string Longform { get; init; } = "";
    public string Card { get; init; } = "";
    public string QaQuestion { get; init; } = "";
    public string QaAnswer { get; init; } = "";
    public string StateText { get; init; } = "";
    public string DigestText { get; init; } = "";
}
