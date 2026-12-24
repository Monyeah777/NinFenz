using System.Text.Json;
using System.Text.Json.Serialization;

namespace NFStudio.App.Core.Domain.Dataset;

/// <summary>A-02：DatasetPage 读/展示路径的 typed view（只承载核心返回值，不复制核心规则）。
/// JSON 属性只在边界反序列化时使用；页面不接触任何 JSON 节点类型。</summary>
public sealed class DatasetIssue
{
    [JsonPropertyName("code")] public string? Code { get; init; }
    [JsonPropertyName("severity")] public string? Severity { get; init; }
    [JsonPropertyName("path")] public string? Path { get; init; }
    [JsonPropertyName("column")] public JsonElement? Column { get; init; }
    [JsonPropertyName("row")] public JsonElement? Row { get; init; }
    [JsonPropertyName("line")] public JsonElement? Line { get; init; }
    [JsonPropertyName("message")] public string? Message { get; init; }
    [JsonPropertyName("fix")] public string? Fix { get; init; }
}

public sealed class DatasetContractListItem
{
    [JsonPropertyName("id")] public string? Id { get; init; }
    [JsonPropertyName("version")] public string? Version { get; init; }
    [JsonPropertyName("title")] public string? Title { get; init; }
    [JsonPropertyName("column_count")] public int? ColumnCount { get; init; }
    [JsonPropertyName("contract_digest")] public string? ContractDigest { get; init; }
    [JsonPropertyName("schema_digest")] public string? SchemaDigest { get; init; }
    [JsonPropertyName("path")] public string? Path { get; init; }
}

public sealed class DatasetContractListView
{
    public DatasetContractListView(IReadOnlyList<DatasetContractListItem> contracts) { Contracts = contracts; }
    public IReadOnlyList<DatasetContractListItem> Contracts { get; }
}

public sealed class DatasetContractColumnView
{
    [JsonPropertyName("name")] public string? Name { get; init; }
    [JsonPropertyName("type")] public string? Type { get; init; }
    [JsonPropertyName("required")] public bool Required { get; init; }
    [JsonPropertyName("unique")] public bool Unique { get; init; }
    [JsonPropertyName("minimum")] public JsonElement? Minimum { get; init; }
    [JsonPropertyName("maximum")] public JsonElement? Maximum { get; init; }
    [JsonPropertyName("min_length")] public JsonElement? MinLength { get; init; }
    [JsonPropertyName("max_length")] public JsonElement? MaxLength { get; init; }
    [JsonPropertyName("enum")] public JsonElement? Enum { get; init; }
    [JsonPropertyName("pattern")] public JsonElement? Pattern { get; init; }
}

public sealed class DatasetContractDetail
{
    [JsonPropertyName("id")] public string? Id { get; init; }
    [JsonPropertyName("title")] public string? Title { get; init; }
    [JsonPropertyName("version")] public string? Version { get; init; }
    [JsonPropertyName("primary_key")] public JsonElement? PrimaryKey { get; init; }
    [JsonPropertyName("columns")] public List<DatasetContractColumnView>? Columns { get; init; }
}

public sealed class DatasetContractShowView
{
    [JsonPropertyName("found")] public bool Found { get; init; }
    [JsonPropertyName("contract")] public DatasetContractDetail? Contract { get; init; }
    [JsonPropertyName("contract_digest")] public string? ContractDigest { get; init; }
    [JsonPropertyName("schema_digest")] public string? SchemaDigest { get; init; }
    [JsonPropertyName("versions")] public JsonElement? Versions { get; init; }
    [JsonPropertyName("issues")] public List<DatasetIssue>? Issues { get; init; }
}

public sealed class DatasetContractCheckView
{
    [JsonPropertyName("valid")] public bool Valid { get; init; }
    [JsonPropertyName("contract_digest")] public string? ContractDigest { get; init; }
    [JsonPropertyName("schema_digest")] public string? SchemaDigest { get; init; }
    [JsonPropertyName("issues")] public List<DatasetIssue>? Issues { get; init; }
}

public sealed class DatasetContractRegisterView
{
    [JsonPropertyName("id")] public string? Id { get; init; }
    [JsonPropertyName("version")] public string? Version { get; init; }
    [JsonPropertyName("contract_digest")] public string? ContractDigest { get; init; }
    [JsonPropertyName("schema_digest")] public string? SchemaDigest { get; init; }
    [JsonPropertyName("already")] public bool Already { get; init; }
    [JsonPropertyName("path")] public string? Path { get; init; }
    [JsonPropertyName("issues")] public List<DatasetIssue>? Issues { get; init; }
}

public sealed class DatasetDataCheckView
{
    [JsonPropertyName("valid")] public bool Valid { get; init; }
    [JsonPropertyName("format")] public string? Format { get; init; }
    [JsonPropertyName("row_count")] public int? RowCount { get; init; }
    [JsonPropertyName("source_digest")] public string? SourceDigest { get; init; }
    [JsonPropertyName("dataset_digest")] public string? DatasetDigest { get; init; }
    [JsonPropertyName("rows_digest")] public string? RowsDigest { get; init; }
    [JsonPropertyName("issues")] public List<DatasetIssue>? Issues { get; init; }
    [JsonPropertyName("issue_count")] public int? IssueCount { get; init; }
    [JsonPropertyName("formula_risk_count")] public int? FormulaRiskCount { get; init; }
}

public sealed class DatasetImportView
{
    [JsonPropertyName("id")] public string? Id { get; init; }
    [JsonPropertyName("dataset_digest")] public string? DatasetDigest { get; init; }
    [JsonPropertyName("rows_digest")] public string? RowsDigest { get; init; }
    [JsonPropertyName("schema_digest")] public string? SchemaDigest { get; init; }
    [JsonPropertyName("source_digest")] public string? SourceDigest { get; init; }
    [JsonPropertyName("row_count")] public int? RowCount { get; init; }
    [JsonPropertyName("already")] public bool Already { get; init; }
    [JsonPropertyName("slot")] public string? Slot { get; init; }
    [JsonPropertyName("issues")] public List<DatasetIssue>? Issues { get; init; }
}

public sealed class DatasetListItem
{
    [JsonPropertyName("id")] public string? Id { get; init; }
    [JsonPropertyName("slot")] public string? Slot { get; init; }
    [JsonPropertyName("contract_id")] public string? ContractId { get; init; }
    [JsonPropertyName("contract_version")] public string? ContractVersion { get; init; }
    [JsonPropertyName("row_count")] public int? RowCount { get; init; }
    [JsonPropertyName("state")] public string? State { get; init; }
    [JsonPropertyName("dataset_digest")] public string? DatasetDigest { get; init; }
    [JsonPropertyName("rows_digest")] public string? RowsDigest { get; init; }
    [JsonPropertyName("schema_digest")] public string? SchemaDigest { get; init; }
}

public sealed class DatasetListView
{
    public DatasetListView(IReadOnlyList<DatasetListItem> datasets) { Datasets = datasets; }
    public IReadOnlyList<DatasetListItem> Datasets { get; }
}

public sealed class DatasetRecordView
{
    [JsonPropertyName("id")] public string? Id { get; init; }
    [JsonPropertyName("dataset_digest")] public string? DatasetDigest { get; init; }
    [JsonPropertyName("rows_digest")] public string? RowsDigest { get; init; }
    [JsonPropertyName("schema_digest")] public string? SchemaDigest { get; init; }
    [JsonPropertyName("source_digest")] public string? SourceDigest { get; init; }
}

public sealed class DatasetVerifySummaryView
{
    [JsonPropertyName("verdict")] public string? Verdict { get; init; }
    [JsonPropertyName("issues")] public List<DatasetIssue>? Issues { get; init; }
}

public sealed class DatasetShowView
{
    [JsonPropertyName("found")] public bool Found { get; init; }
    [JsonPropertyName("dataset")] public DatasetRecordView? Dataset { get; init; }
    [JsonPropertyName("verify")] public DatasetVerifySummaryView? Verify { get; init; }
    [JsonPropertyName("issues")] public List<DatasetIssue>? Issues { get; init; }
}

public sealed class DatasetVerifyView
{
    [JsonPropertyName("id")] public string? Id { get; init; }
    [JsonPropertyName("ok")] public bool Ok { get; init; }
    [JsonPropertyName("verdict")] public string? Verdict { get; init; }
    [JsonPropertyName("checks")] public JsonElement? Checks { get; init; }
    [JsonPropertyName("issues")] public List<DatasetIssue>? Issues { get; init; }
}

public sealed class DatasetSlotListItem
{
    [JsonPropertyName("id")] public string? Id { get; init; }
    [JsonPropertyName("contract_id")] public string? ContractId { get; init; }
    [JsonPropertyName("contract_version")] public string? ContractVersion { get; init; }
    [JsonPropertyName("dataset_id")] public string? DatasetId { get; init; }
    [JsonPropertyName("binding_count")] public int? BindingCount { get; init; }
    [JsonPropertyName("stale")] public bool Stale { get; init; }
    [JsonPropertyName("dataset_digest")] public string? DatasetDigest { get; init; }
}

public sealed class DatasetSlotListView
{
    public DatasetSlotListView(IReadOnlyList<DatasetSlotListItem> slots) { Slots = slots; }
    public IReadOnlyList<DatasetSlotListItem> Slots { get; }
}

public sealed class DatasetSlotBindingItem
{
    [JsonPropertyName("id")] public string? Id { get; init; }
    [JsonPropertyName("target")] public JsonElement? Target { get; init; }
    [JsonPropertyName("binding_digest")] public string? BindingDigest { get; init; }
}

public sealed class DatasetSlotDetail
{
    [JsonPropertyName("id")] public string? Id { get; init; }
    [JsonPropertyName("title")] public string? Title { get; init; }
    [JsonPropertyName("contract_id")] public string? ContractId { get; init; }
    [JsonPropertyName("contract_version")] public string? ContractVersion { get; init; }
    [JsonPropertyName("contract_digest")] public string? ContractDigest { get; init; }
    [JsonPropertyName("schema_digest")] public string? SchemaDigest { get; init; }
    [JsonPropertyName("dataset_id")] public string? DatasetId { get; init; }
    [JsonPropertyName("dataset_digest")] public string? DatasetDigest { get; init; }
    [JsonPropertyName("rows_digest")] public string? RowsDigest { get; init; }
}

public sealed class DatasetSlotShowView
{
    [JsonPropertyName("found")] public bool Found { get; init; }
    [JsonPropertyName("slot_doc")] public DatasetSlotDetail? Slot { get; init; }
    [JsonPropertyName("bindings")] public List<DatasetSlotBindingItem>? Bindings { get; init; }
    [JsonPropertyName("issues")] public List<DatasetIssue>? Issues { get; init; }
}

public sealed class DatasetSlotSaveView
{
    [JsonPropertyName("slot")] public string? Slot { get; init; }
    [JsonPropertyName("already")] public bool Already { get; init; }
    [JsonPropertyName("schema_digest")] public string? SchemaDigest { get; init; }
    [JsonPropertyName("dataset_digest")] public string? DatasetDigest { get; init; }
}

public sealed class DatasetBindingTargetView
{
    [JsonPropertyName("kind")] public string? Kind { get; init; }
    [JsonPropertyName("ref")] public string? Ref { get; init; }
}

public sealed class DatasetBindingRowsView
{
    [JsonPropertyName("mode")] public string? Mode { get; init; }
    [JsonPropertyName("where")] public JsonElement? Where { get; init; }
    [JsonPropertyName("values")] public JsonElement? Values { get; init; }
    [JsonPropertyName("start")] public JsonElement? Start { get; init; }
    [JsonPropertyName("end")] public JsonElement? End { get; init; }
    [JsonPropertyName("indexes")] public JsonElement? Indexes { get; init; }
    [JsonPropertyName("digests")] public JsonElement? Digests { get; init; }
}

public sealed class DatasetBindingScopeView
{
    [JsonPropertyName("columns")] public JsonElement? Columns { get; init; }
    [JsonPropertyName("rows")] public DatasetBindingRowsView? Rows { get; init; }
}

public sealed class DatasetBindingRolesView
{
    [JsonPropertyName("x")] public JsonElement? X { get; init; }
    [JsonPropertyName("y")] public JsonElement? Y { get; init; }
    [JsonPropertyName("series")] public JsonElement? Series { get; init; }
    [JsonPropertyName("label")] public JsonElement? Label { get; init; }
}

public sealed class DatasetResolvedTableView
{
    [JsonPropertyName("columns")] public JsonElement? Columns { get; init; }
    [JsonPropertyName("display_rows")] public JsonElement? DisplayRows { get; init; }
}

public sealed class DatasetRowIdentity
{
    [JsonPropertyName("row_number")] public JsonElement? RowNumber { get; init; }
    [JsonPropertyName("row_digest")] public string? RowDigest { get; init; }
    [JsonPropertyName("pk")] public JsonElement? Pk { get; init; }
}

public sealed class DatasetResolvedView
{
    [JsonPropertyName("kind")] public JsonElement? Kind { get; init; }
    [JsonPropertyName("row_count")] public JsonElement? RowCount { get; init; }
    [JsonPropertyName("text")] public JsonElement? Text { get; init; }
    [JsonPropertyName("table")] public DatasetResolvedTableView? Table { get; init; }
    [JsonPropertyName("chart")] public JsonElement? Chart { get; init; }
    [JsonPropertyName("row_identities")] public List<DatasetRowIdentity>? RowIdentities { get; init; }
}

public sealed class DatasetBindingDetail
{
    [JsonPropertyName("id")] public string? Id { get; init; }
    [JsonPropertyName("target")] public DatasetBindingTargetView? Target { get; init; }
    [JsonPropertyName("scope")] public DatasetBindingScopeView? Scope { get; init; }
    [JsonPropertyName("template")] public string? Template { get; init; }
    [JsonPropertyName("roles")] public DatasetBindingRolesView? Roles { get; init; }
    [JsonPropertyName("binding_digest")] public string? BindingDigest { get; init; }
    [JsonPropertyName("sample_rendering")] public DatasetResolvedView? SampleRendering { get; init; }
}

public sealed class DatasetBindingShowView
{
    [JsonPropertyName("found")] public bool Found { get; init; }
    [JsonPropertyName("binding")] public DatasetBindingDetail? Binding { get; init; }
    [JsonPropertyName("issues")] public List<DatasetIssue>? Issues { get; init; }
}

public sealed class DatasetBindingCheckView
{
    [JsonPropertyName("valid")] public bool Valid { get; init; }
    [JsonPropertyName("binding_digest")] public string? BindingDigest { get; init; }
    [JsonPropertyName("row_count")] public JsonElement? RowCount { get; init; }
    [JsonPropertyName("resolved")] public DatasetResolvedView? Resolved { get; init; }
    [JsonPropertyName("issues")] public List<DatasetIssue>? Issues { get; init; }
}

public sealed class DatasetBindingSaveView
{
    [JsonPropertyName("id")] public string? Id { get; init; }
    [JsonPropertyName("binding_digest")] public string? BindingDigest { get; init; }
    [JsonPropertyName("already")] public bool Already { get; init; }
    [JsonPropertyName("path")] public string? Path { get; init; }
    [JsonPropertyName("issues")] public List<DatasetIssue>? Issues { get; init; }
}

public sealed class DatasetSwapDatasetRefView
{
    [JsonPropertyName("dataset_id")] public string? DatasetId { get; init; }
    [JsonPropertyName("dataset_digest")] public string? DatasetDigest { get; init; }
    [JsonPropertyName("rows_digest")] public string? RowsDigest { get; init; }
    [JsonPropertyName("schema_digest")] public string? SchemaDigest { get; init; }
}

public sealed class DatasetSwapBindingView
{
    [JsonPropertyName("id")] public string? Id { get; init; }
    [JsonPropertyName("valid")] public bool Valid { get; init; }
    [JsonPropertyName("target")] public JsonElement? Target { get; init; }
}

public sealed class DatasetSwapPreviewView
{
    [JsonPropertyName("can_swap")] public bool CanSwap { get; init; }
    [JsonPropertyName("contract_same")] public bool ContractSame { get; init; }
    [JsonPropertyName("swap_digest")] public string? SwapDigest { get; init; }
    [JsonPropertyName("old")] public DatasetSwapDatasetRefView? Old { get; init; }
    [JsonPropertyName("new")] public DatasetSwapDatasetRefView? NewRef { get; init; }
    [JsonPropertyName("bindings")] public JsonElement? Bindings { get; init; }
    [JsonPropertyName("issues")] public List<DatasetIssue>? Issues { get; init; }
}

public sealed class DatasetSwapApplyView
{
    [JsonPropertyName("slot")] public string? Slot { get; init; }
    [JsonPropertyName("dataset_digest")] public string? DatasetDigest { get; init; }
    [JsonPropertyName("rows_digest")] public string? RowsDigest { get; init; }
    [JsonPropertyName("schema_digest")] public string? SchemaDigest { get; init; }
    [JsonPropertyName("id")] public string? Id { get; init; }
    [JsonPropertyName("already")] public bool Already { get; init; }
    [JsonPropertyName("path")] public string? Path { get; init; }
    [JsonPropertyName("warnings")] public List<DatasetIssue>? Warnings { get; init; }
    [JsonPropertyName("issues")] public List<DatasetIssue>? Issues { get; init; }
}

public sealed class DatasetReassembleDatasetView
{
    [JsonPropertyName("dataset_id")] public string? DatasetId { get; init; }
    [JsonPropertyName("dataset_digest")] public string? DatasetDigest { get; init; }
    [JsonPropertyName("rows_digest")] public string? RowsDigest { get; init; }
    [JsonPropertyName("schema_digest")] public string? SchemaDigest { get; init; }
}

public sealed class DatasetPreviousView
{
    [JsonPropertyName("dataset_id")] public string? DatasetId { get; init; }
    [JsonPropertyName("dataset_digest")] public string? DatasetDigest { get; init; }
    [JsonPropertyName("output_digest")] public string? OutputDigest { get; init; }
}

public sealed class DatasetReassembleView
{
    [JsonPropertyName("ok")] public bool Ok { get; init; }
    [JsonPropertyName("output_digest")] public string? OutputDigest { get; init; }
    [JsonPropertyName("dataset")] public DatasetReassembleDatasetView? Dataset { get; init; }
    [JsonPropertyName("previous")] public DatasetPreviousView? Previous { get; init; }
    [JsonPropertyName("same_as_previous")] public bool SameAsPrevious { get; init; }
    [JsonPropertyName("rendered")] public JsonElement? Rendered { get; init; }
    [JsonPropertyName("issues")] public List<DatasetIssue>? Issues { get; init; }
}

public sealed class DatasetOutputSaveView
{
    [JsonPropertyName("output_digest")] public string? OutputDigest { get; init; }
    [JsonPropertyName("dataset_digest")] public string? DatasetDigest { get; init; }
    [JsonPropertyName("rows_digest")] public string? RowsDigest { get; init; }
    [JsonPropertyName("schema_digest")] public string? SchemaDigest { get; init; }
    [JsonPropertyName("path")] public string? Path { get; init; }
    [JsonPropertyName("already")] public bool Already { get; init; }
    [JsonPropertyName("out")] public JsonElement? Out { get; init; }
}

public sealed class DatasetManifestDatasetView
{
    [JsonPropertyName("id")] public string? Id { get; init; }
    [JsonPropertyName("slot")] public string? Slot { get; init; }
    [JsonPropertyName("state")] public string? State { get; init; }
    [JsonPropertyName("dataset_digest")] public string? DatasetDigest { get; init; }
    [JsonPropertyName("schema_digest")] public string? SchemaDigest { get; init; }
    [JsonPropertyName("rows_digest")] public string? RowsDigest { get; init; }
    [JsonPropertyName("source_digest")] public string? SourceDigest { get; init; }
}

public sealed class DatasetManifestSlotView
{
    [JsonPropertyName("id")] public string? Id { get; init; }
    [JsonPropertyName("dataset_state")] public string? DatasetState { get; init; }
    [JsonPropertyName("bindings")] public int? Bindings { get; init; }
    [JsonPropertyName("binding_state")] public string? BindingState { get; init; }
    [JsonPropertyName("stale")] public bool Stale { get; init; }
    [JsonPropertyName("dataset_digest")] public string? DatasetDigest { get; init; }
}

public sealed class DatasetManifestOutputView
{
    [JsonPropertyName("output_digest")] public string? OutputDigest { get; init; }
    [JsonPropertyName("slot")] public string? Slot { get; init; }
    [JsonPropertyName("dataset_digest")] public string? DatasetDigest { get; init; }
    [JsonPropertyName("rows_digest")] public string? RowsDigest { get; init; }
}

public sealed class DatasetManifestInvalidView
{
    [JsonPropertyName("kind")] public string? Kind { get; init; }
    [JsonPropertyName("code")] public string? Code { get; init; }
    [JsonPropertyName("path")] public string? Path { get; init; }
    [JsonPropertyName("message")] public string? Message { get; init; }
}

public sealed class DatasetManifestView
{
    [JsonPropertyName("manifest_digest")] public string? ManifestDigest { get; init; }
    [JsonPropertyName("count")] public int? Count { get; init; }
    [JsonPropertyName("contracts")] public JsonElement? Contracts { get; init; }
    [JsonPropertyName("datasets")] public List<DatasetManifestDatasetView>? Datasets { get; init; }
    [JsonPropertyName("slots")] public List<DatasetManifestSlotView>? Slots { get; init; }
    [JsonPropertyName("bindings")] public JsonElement? Bindings { get; init; }
    [JsonPropertyName("outputs")] public List<DatasetManifestOutputView>? Outputs { get; init; }
    [JsonPropertyName("invalid")] public List<DatasetManifestInvalidView>? Invalid { get; init; }
}

public enum DatasetRenderedKind { Text, Table, Raw }

public sealed record DatasetRenderedEntry(string Key, DatasetRenderedKind Kind, string Text, IReadOnlyList<string> Columns, IReadOnlyList<IReadOnlyList<string>> DisplayRows, string RawJson);

public sealed class DatasetBindingListView
{
    public DatasetBindingListView(IReadOnlyList<DatasetBindingListItem> bindings) { Bindings = bindings; }
    public IReadOnlyList<DatasetBindingListItem> Bindings { get; }
}

public sealed class DatasetBindingListItem
{
    public DatasetBindingListItem(string id, string slot, string targetDisplay, string bindingDigest)
    { Id = id; Slot = slot; TargetDisplay = targetDisplay; BindingDigest = bindingDigest; }
    public string Id { get; }
    public string Slot { get; }
    public string TargetDisplay { get; }
    public string BindingDigest { get; }
}
