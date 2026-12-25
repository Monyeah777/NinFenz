using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.Json.Serialization;

namespace NFStudio.App.Core.Domain.Number;

/// <summary>A-02：NumberPage 的 typed 读面。核心响应只在 Domain/Number 解析；页面只读这些视图，不接触 JSON 节点。</summary>
public sealed class NumberIssueView
{
    [JsonPropertyName("code")] public string? Code { get; init; }
    [JsonPropertyName("path")] public string? Path { get; init; }
    [JsonPropertyName("message")] public string? Message { get; init; }
    [JsonPropertyName("fix")] public string? Fix { get; init; }
}

/// <summary>数字结果：value/display 是 canonical 字符串（由 Rust 核心给出，页面不重算）。</summary>
public sealed class NumberResultView
{
    [JsonPropertyName("display")] public string? Display { get; init; }
    [JsonPropertyName("value")] public string? Value { get; init; }
    [JsonPropertyName("unit")] public string? Unit { get; init; }
    [JsonPropertyName("locale")] public string? Locale { get; init; }
}

/// <summary>number-list 的节点摘要行。</summary>
public sealed class NumberListItemView
{
    [JsonPropertyName("id")] public string? Id { get; init; }
    [JsonPropertyName("name")] public string? Name { get; init; }
    [JsonPropertyName("slot")] public string? Slot { get; init; }
    [JsonPropertyName("dataset_id")] public string? DatasetId { get; init; }
    [JsonPropertyName("dataset_digest")] public string? DatasetDigest { get; init; }
    [JsonPropertyName("result")] public NumberResultView? Result { get; init; }
    [JsonPropertyName("formula_text")] public string? FormulaText { get; init; }
    [JsonPropertyName("formula_digest")] public string? FormulaDigest { get; init; }
    [JsonPropertyName("value_digest")] public string? ValueDigest { get; init; }
    [JsonPropertyName("computed_digest")] public string? ComputedDigest { get; init; }
    [JsonPropertyName("stale")] public bool? Stale { get; init; }
    [JsonPropertyName("path")] public string? Path { get; init; }
}

public sealed class NumberListView
{
    [JsonPropertyName("nodes")] public List<NumberListItemView>? Nodes { get; init; }
    /// <summary>核心 nodes 数组的条目数（旧页面用数组 Count 显示）。</summary>
    [JsonIgnore] public int Count { get; init; }
}

/// <summary>number-show 的响应：found 为真且有 node 时页面才加载。</summary>
public sealed class NumberShowView
{
    [JsonPropertyName("found")] public bool? Found { get; init; }
    [JsonPropertyName("id")] public string? Id { get; init; }
    [JsonPropertyName("node")] public NumberNodeView? Node { get; init; }
    [JsonPropertyName("stale")] public bool? Stale { get; init; }
}

/// <summary>nf-computed-number/1 节点：只暴露页面展示/重算需要的 typed 字段。</summary>
public sealed class NumberNodeView
{
    [JsonPropertyName("id")] public string? Id { get; init; }
    [JsonPropertyName("name")] public string? Name { get; init; }
    [JsonPropertyName("slot")] public string? Slot { get; init; }
    [JsonPropertyName("dataset_id")] public string? DatasetId { get; init; }
    [JsonPropertyName("dataset_digest")] public string? DatasetDigest { get; init; }
    [JsonPropertyName("contract_digest")] public string? ContractDigest { get; init; }
    [JsonPropertyName("formula")] public NumberFormulaView? Formula { get; init; }
    [JsonPropertyName("formula_text")] public string? FormulaText { get; init; }
    [JsonPropertyName("formula_digest")] public string? FormulaDigest { get; init; }
    [JsonPropertyName("value_digest")] public string? ValueDigest { get; init; }
    [JsonPropertyName("computed_digest")] public string? ComputedDigest { get; init; }
    [JsonPropertyName("trace_digest")] public string? TraceDigest { get; init; }
    [JsonPropertyName("recomputable")] public bool? Recomputable { get; init; }
    [JsonPropertyName("unit")] public string? Unit { get; init; }
    [JsonPropertyName("result")] public NumberResultView? Result { get; init; }
    [JsonPropertyName("dependencies")] public NumberDependenciesView? Dependencies { get; init; }

    /// <summary>内部保留完整节点（仅用于重算请求；页面不可见）。</summary>
    [JsonIgnore] internal JsonObject? Document { get; set; }
}

/// <summary>formula 里页面会回填的字段（ratio/yoy 等没有 column 时为 null）。</summary>
public sealed class NumberFormulaView
{
    [JsonPropertyName("column")] public string? Column { get; init; }
}

public sealed class NumberDependenciesView
{
    [JsonPropertyName("rows_used")] public long? RowsUsed { get; init; }
    [JsonPropertyName("null_rows")] public long? NullRows { get; init; }
    [JsonPropertyName("rows_scanned")] public long? RowsScanned { get; init; }
}

/// <summary>number-validate 的响应。</summary>
public sealed class NumberValidateView
{
    [JsonPropertyName("valid")] public bool? Valid { get; init; }
    [JsonPropertyName("evaluated")] public bool? Evaluated { get; init; }
    [JsonPropertyName("issues")] public List<NumberIssueView>? Issues { get; init; }
    [JsonPropertyName("error_count")] public int? ErrorCount { get; init; }
    [JsonPropertyName("formula_digest")] public string? FormulaDigest { get; init; }
    [JsonPropertyName("formula_text")] public string? FormulaText { get; init; }
    [JsonPropertyName("result")] public NumberResultView? Result { get; init; }
    [JsonPropertyName("unit")] public string? Unit { get; init; }
}

/// <summary>number-eval 的响应：node 为成功求值出的节点；issue_list 为旧页面显示的问题列表（通常为空/缺失）。</summary>
public sealed class NumberEvalView
{
    [JsonPropertyName("ok")] public bool? Ok { get; init; }
    [JsonPropertyName("node")] public NumberNodeView? Node { get; init; }
    [JsonPropertyName("issue_list")] public List<NumberIssueView>? Issues { get; init; }
    [JsonPropertyName("trace_digest")] public string? TraceDigest { get; init; }
}

/// <summary>number-trace 的 dataset 摘要。</summary>
public sealed class NumberTraceDatasetView
{
    [JsonPropertyName("dataset_id")] public string? DatasetId { get; init; }
    [JsonPropertyName("dataset_digest")] public string? DatasetDigest { get; init; }
    [JsonPropertyName("contract_digest")] public string? ContractDigest { get; init; }
    [JsonPropertyName("rows_digest")] public string? RowsDigest { get; init; }
    [JsonPropertyName("row_count")] public long? RowCount { get; init; }
}

public sealed class NumberTraceColumnView
{
    [JsonPropertyName("name")] public string? Name { get; init; }
    [JsonPropertyName("type")] public string? Type { get; init; }
    /// <summary>roles 是 JSON 数组；旧页面用 S() 显示为 JSON 文本。</summary>
    [JsonPropertyName("roles")] public JsonElement? Roles { get; init; }
}

public sealed class NumberTraceAggregateView
{
    [JsonPropertyName("path")] public string? Path { get; init; }
    [JsonPropertyName("op")] public string? Op { get; init; }
    [JsonPropertyName("column")] public string? Column { get; init; }
    [JsonPropertyName("where")] public JsonElement? Where { get; init; }
    [JsonPropertyName("rows_matched")] public long? RowsMatched { get; init; }
    [JsonPropertyName("rows_used")] public long? RowsUsed { get; init; }
    [JsonPropertyName("null_rows")] public long? NullRows { get; init; }
    [JsonPropertyName("period")] public JsonElement? Period { get; init; }
}

/// <summary>number-trace 的响应（不可变回溯快照）。</summary>
public sealed class NumberTraceView
{
    [JsonPropertyName("node_id")] public string? NodeId { get; init; }
    [JsonPropertyName("name")] public string? Name { get; init; }
    [JsonPropertyName("slot")] public string? Slot { get; init; }
    [JsonPropertyName("formula_text")] public string? FormulaText { get; init; }
    [JsonPropertyName("formula_digest")] public string? FormulaDigest { get; init; }
    [JsonPropertyName("value_digest")] public string? ValueDigest { get; init; }
    [JsonPropertyName("computed_digest")] public string? ComputedDigest { get; init; }
    [JsonPropertyName("trace_digest")] public string? TraceDigest { get; init; }
    [JsonPropertyName("dataset")] public NumberTraceDatasetView? Dataset { get; init; }
    [JsonPropertyName("columns")] public List<NumberTraceColumnView>? Columns { get; init; }
    [JsonPropertyName("aggregates")] public List<NumberTraceAggregateView>? Aggregates { get; init; }
    [JsonPropertyName("time")] public JsonElement? Time { get; init; }
    [JsonPropertyName("rows_scanned")] public long? RowsScanned { get; init; }
    [JsonPropertyName("rows_used")] public long? RowsUsed { get; init; }
    [JsonPropertyName("null_rows")] public long? NullRows { get; init; }
    [JsonPropertyName("result")] public NumberResultView? Result { get; init; }
    [JsonPropertyName("unit")] public string? Unit { get; init; }
}

/// <summary>number-save 的响应。</summary>
public sealed class NumberSaveView
{
    [JsonPropertyName("id")] public string? Id { get; init; }
    [JsonPropertyName("already")] public bool? Already { get; init; }
    [JsonPropertyName("value_digest")] public string? ValueDigest { get; init; }
    [JsonPropertyName("formula_digest")] public string? FormulaDigest { get; init; }
    [JsonPropertyName("computed_digest")] public string? ComputedDigest { get; init; }
    [JsonPropertyName("dataset_digest")] public string? DatasetDigest { get; init; }
    [JsonPropertyName("path")] public string? Path { get; init; }
    [JsonPropertyName("result")] public NumberResultView? Result { get; init; }
}

public sealed class NumberRenderFileView
{
    [JsonPropertyName("format")] public string? Format { get; init; }
    [JsonPropertyName("name")] public string? Name { get; init; }
    [JsonPropertyName("bytes")] public long? Bytes { get; init; }
    [JsonPropertyName("sha256")] public string? Sha256 { get; init; }
}

public sealed class NumberRenderedNumberView
{
    [JsonPropertyName("id")] public string? Id { get; init; }
    [JsonPropertyName("name")] public string? Name { get; init; }
    [JsonPropertyName("display")] public string? Display { get; init; }
    [JsonPropertyName("value")] public string? Value { get; init; }
    [JsonPropertyName("value_digest")] public string? ValueDigest { get; init; }
    [JsonPropertyName("formula_digest")] public string? FormulaDigest { get; init; }
    [JsonPropertyName("computed_digest")] public string? ComputedDigest { get; init; }
    [JsonPropertyName("dataset_digest")] public string? DatasetDigest { get; init; }
}

/// <summary>number-render 的响应；formats 为 JSON 数组（旧页面按 JSON 文本显示）。</summary>
public sealed class NumberRenderView
{
    [JsonPropertyName("formats")] public JsonElement? Formats { get; init; }
    [JsonPropertyName("ast_digest")] public string? AstDigest { get; init; }
    [JsonPropertyName("files")] public List<NumberRenderFileView>? Files { get; init; }
    [JsonPropertyName("computed")] public List<NumberRenderedNumberView>? Computed { get; init; }
    [JsonPropertyName("out_dir")] public string? OutDir { get; init; }
}

/// <summary>nf-quantity/1 节点。</summary>
public sealed class NumberQuantityView
{
    [JsonPropertyName("id")] public string? Id { get; init; }
    [JsonPropertyName("value")] public string? Value { get; init; }
    [JsonPropertyName("unit")] public string? Unit { get; init; }
    [JsonPropertyName("dimension")] public string? Dimension { get; init; }
    [JsonPropertyName("locale")] public string? Locale { get; init; }
    [JsonPropertyName("display")] public string? Display { get; init; }
    [JsonPropertyName("value_digest")] public string? ValueDigest { get; init; }
    [JsonPropertyName("display_digest")] public string? DisplayDigest { get; init; }
    /// <summary>precision 是 JSON 对象；旧页面用 S() 显示为 JSON 文本。</summary>
    [JsonPropertyName("precision")] public JsonElement? Precision { get; init; }
}

/// <summary>quantity-validate 的响应。</summary>
public sealed class NumberQuantityValidateView
{
    [JsonPropertyName("valid")] public bool? Valid { get; init; }
    [JsonPropertyName("quantity")] public NumberQuantityView? Quantity { get; init; }
}

public sealed class NumberQuantityRoundtripView
{
    [JsonPropertyName("display_equal")] public bool? DisplayEqual { get; init; }
}

/// <summary>quantity-parse 的响应。</summary>
public sealed class NumberQuantityParseView
{
    [JsonPropertyName("locale")] public string? Locale { get; init; }
    [JsonPropertyName("quantity")] public NumberQuantityView? Quantity { get; init; }
    [JsonPropertyName("roundtrip")] public NumberQuantityRoundtripView? Roundtrip { get; init; }
}
