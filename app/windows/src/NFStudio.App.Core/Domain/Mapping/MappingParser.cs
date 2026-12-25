using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.Mapping;

/// <summary>A-02：核心响应 → Mapping typed view 的唯一边界；只读 JsonElement，不构造/改写业务 JSON。
/// 结果根不是 JSON object 时返回 null（页面沿用旧 Err(res)）。数组只取 object 条目（复刻旧跳过非 object 的语义）。</summary>
public static class MappingParser
{
    /// <summary>mapping-list：旧页要求结果 object 且 mappings 是数组，否则走 Err。</summary>
    public static MappingListView? List(CoreResponse response)
    {
        var root = MappingJson.Root(response);
        if (root is null) return null;
        if (!MappingJson.IsArray(root, "mappings")) return null;
        var view = new MappingListView { Count = MappingJson.ArrayCount(root, "mappings") };
        foreach (var el in MappingJson.ObjectItems(root, "mappings")) view.Rows.Add(ParseListRow(el));
        return view;
    }

    /// <summary>mapping-show：结果 object → typed 读面（不含 Ok 判定；未找到由 Found 表达）。</summary>
    public static MappingShowView? Show(CoreResponse response)
    {
        var root = MappingJson.Root(response);
        if (root is null) return null;
        var r = root.Value;
        var mapping = MappingJson.Object(r, "mapping");
        var view = new MappingShowView
        {
            Found = MappingJson.Truth(r, "found"),
            MappingId = MappingJson.Read(r, "mapping_id"),
            MappingVersion = MappingJson.Read(r, "mapping_version"),
            MappingName = MappingJson.Read(r, "mapping_name"),
            DigestOk = MappingJson.Truth(r, "digest_ok"),
            ContractId = MappingJson.Read(r, "contract_id"),
            ContractVersion = MappingJson.Read(r, "contract_version"),
            ContractDigest = MappingJson.Read(r, "contract_digest"),
            Format = MappingJson.Read(r, "format"),
            ExtraColumns = MappingJson.Read(r, "extra_columns"),
            Path = MappingJson.Read(r, "path"),
            MappingDigest = MappingJson.Read(r, "mapping_digest"),
            Issues = ParseIssues(r),
            MappingJson = mapping is null ? null : MappingJson.Serialized(mapping),
            AvailableIds = MappingJson.Compact(r, "available_ids", "[]"),
            MappingColumns = MappingJson.IsArray(r, "mapping_columns") ? new List<MappingColumnView>() : null,
            Versions = MappingJson.IsArray(r, "versions") ? new List<MappingVersionView>() : null,
        };
        if (view.MappingColumns is not null)
            foreach (var el in MappingJson.ObjectItems(r, "mapping_columns")) view.MappingColumns.Add(ParseColumn(el));
        if (view.Versions is not null)
            foreach (var el in MappingJson.ObjectItems(r, "versions")) view.Versions.Add(ParseVersion(el));
        return view;
    }

    /// <summary>mapping-validate：结果 object → typed 读面。</summary>
    public static MappingValidateView? Validate(CoreResponse response)
    {
        var root = MappingJson.Root(response);
        if (root is null) return null;
        var r = root.Value;
        return new MappingValidateView
        {
            Valid = MappingJson.Truth(r, "valid"),
            MappingDigest = MappingJson.Read(r, "mapping_digest"),
            ContractDigest = MappingJson.Read(r, "contract_digest"),
            Issues = ParseIssues(r),
        };
    }

    /// <summary>mapping-save：旧页要求 res.Ok 且结果 object，否则走拒绝分支。</summary>
    public static MappingSaveView? Save(CoreResponse response)
    {
        if (!response.Ok) return null;
        var root = MappingJson.Root(response);
        if (root is null) return null;
        var r = root.Value;
        return new MappingSaveView
        {
            MappingId = MappingJson.Read(r, "mapping_id"),
            MappingVersion = MappingJson.Read(r, "mapping_version"),
            Already = MappingJson.Truth(r, "already"),
            MappingDigest = MappingJson.Read(r, "mapping_digest"),
            Issues = ParseIssues(r),
        };
    }

    /// <summary>mapping-preview / mapping-apply 共用读面（旧 RenderPreview 只要求结果 object）。</summary>
    public static MappingPreviewView? Preview(CoreResponse response)
    {
        var root = MappingJson.Root(response);
        if (root is null) return null;
        var r = root.Value;
        var view = new MappingPreviewView
        {
            MappingDigest = MappingJson.Read(r, "mapping_digest"),
            MappingSource = MappingJson.Read(r, "mapping_source"),
            MappingOverridden = MappingJson.Truth(r, "mapping_overridden"),
            SourceHeaderDigest = MappingJson.Read(r, "source_header_digest"),
            DatasetDigest = MappingJson.Read(r, "dataset_digest"),
            RowsDigest = MappingJson.Read(r, "rows_digest"),
            Action = MappingJson.Read(r, "action"),
            Ok = MappingJson.Truth(r, "ok"),
            MappingId = MappingJson.Read(r, "mapping_id"),
            MappingVersion = MappingJson.Read(r, "mapping_version"),
            DefaultMapping = MappingJson.Compact(r, "default_mapping", "null"),
            ContractId = MappingJson.Read(r, "contract_id"),
            ContractVersion = MappingJson.Read(r, "contract_version"),
            Format = MappingJson.Read(r, "format"),
            ExtraColumns = MappingJson.Read(r, "extra_columns"),
            RowCount = MappingJson.Read(r, "row_count"),
            DatasetId = MappingJson.Read(r, "id"),
            HasExtrasIgnoredArray = MappingJson.IsArray(r, "extras_ignored"),
            ExtrasIgnored = MappingJson.IsArray(r, "extras_ignored")
                ? MappingJson.Serialized(MappingJson.Property(r, "extras_ignored"))
                : "",
            Valid = MappingJson.Truth(r, "valid"),
            Issues = ParseIssues(r),
            MappingColumns = MappingJson.IsArray(r, "mapping_columns") ? new List<MappingColumnView>() : null,
        };
        if (view.MappingColumns is not null)
            foreach (var el in MappingJson.ObjectItems(r, "mapping_columns")) view.MappingColumns.Add(ParseColumn(el));
        return view;
    }

    /// <summary>mapping-archive：旧页要求 res.Ok 且结果 object 且 order 是 object。</summary>
    public static MappingArchiveView? Archive(CoreResponse response)
    {
        if (!response.Ok) return null;
        var root = MappingJson.Root(response);
        if (root is null) return null;
        var r = root.Value;
        var order = MappingJson.Object(r, "order");
        if (order is null) return null;
        var archive = MappingJson.Object(r, "archive");
        return new MappingArchiveView
        {
            MappingId = MappingJson.Read(r, "mapping_id"),
            MappingVersion = MappingJson.Read(r, "mapping_version"),
            Already = MappingJson.Truth(r, "already"),
            MappingDigest = MappingJson.Read(r, "mapping_digest"),
            Slot = MappingJson.Read(r, "slot"),
            DatasetId = MappingJson.Read(archive, "dataset_id"),
            SourceHeaderDigest = MappingJson.Read(archive, "source_header_digest"),
            Issues = ParseIssues(r),
            UpdatedOrderJson = MappingJson.Pretty(order),
        };
    }

    /// <summary>mapping-order-view：结果 object → typed 读面（entries/slots_without_mapping/issues）。</summary>
    public static MappingOrderView? OrderView(CoreResponse response)
    {
        var root = MappingJson.Root(response);
        if (root is null) return null;
        var r = root.Value;
        var view = new MappingOrderView
        {
            OrderId = MappingJson.Read(r, "order_id"),
            OrderRevision = MappingJson.Read(r, "order_revision"),
            OrderState = MappingJson.Read(r, "order_state"),
            Count = MappingJson.Read(r, "count"),
            LegacyWithoutMapping = MappingJson.Truth(r, "legacy_without_mapping"),
            HasSlotsWithoutMapping = MappingJson.IsArray(r, "slots_without_mapping") && MappingJson.ArrayCount(r, "slots_without_mapping") > 0,
            SlotsWithoutMapping = MappingJson.IsArray(r, "slots_without_mapping")
                ? MappingJson.Serialized(MappingJson.Property(r, "slots_without_mapping"))
                : "",
            Valid = MappingJson.Truth(r, "valid"),
            Issues = ParseIssues(r),
        };
        foreach (var el in MappingJson.ObjectItems(r, "entries"))
        {
            var entry = new MappingOrderEntryView
            {
                Slot = MappingJson.Read(el, "slot"),
                MappingId = MappingJson.Read(el, "mapping_id"),
                MappingVersion = MappingJson.Read(el, "mapping_version"),
                State = MappingJson.Read(el, "state"),
                MappingDigest = MappingJson.Read(el, "mapping_digest"),
                DigestOk = MappingJson.Truth(el, "digest_ok"),
                DatasetId = MappingJson.Read(el, "dataset_id"),
                HasColumnsArray = MappingJson.IsArray(el, "mapping_columns"),
            };
            if (entry.HasColumnsArray)
                foreach (var c in MappingJson.ObjectItems(el, "mapping_columns")) entry.Columns.Add(ParseColumn(c));
            view.Entries.Add(entry);
        }
        return view;
    }

    /// <summary>错误分支旧页取 res.Result?["issues"]：结果 object 的 issues 对象条目，其它为空。</summary>
    public static List<MappingIssueView> Issues(CoreResponse response)
    {
        var root = MappingJson.Root(response);
        return root is null ? new List<MappingIssueView>() : ParseIssues(root.Value);
    }

    private static List<MappingIssueView> ParseIssues(JsonElement r)
    {
        var list = new List<MappingIssueView>();
        foreach (var el in MappingJson.ObjectItems(r, "issues"))
        {
            list.Add(new MappingIssueView
            {
                Code = MappingJson.Read(el, "code"),
                Path = MappingJson.Read(el, "path"),
                SourceColumn = MappingJson.Read(el, "source_column"),
                TargetColumn = MappingJson.Read(el, "target_column"),
                Message = MappingJson.Read(el, "message"),
                Fix = MappingJson.Read(el, "fix"),
                Suggestion = MappingJson.Read(el, "suggestion"),
            });
        }
        return list;
    }

    private static MappingListRowView ParseListRow(JsonElement el) => new()
    {
        Id = MappingJson.Read(el, "id"),
        Version = MappingJson.Read(el, "version"),
        Name = MappingJson.Read(el, "name"),
        ContractId = MappingJson.Read(el, "contract_id"),
        Format = MappingJson.Read(el, "format"),
        ExtraColumns = MappingJson.Read(el, "extra_columns"),
        ColumnCount = MappingJson.Read(el, "column_count"),
        MappingDigest = MappingJson.Read(el, "mapping_digest"),
        VersionCount = MappingJson.ArrayCount(el, "versions"),
    };

    private static MappingColumnView ParseColumn(JsonElement el) => new()
    {
        Source = MappingJson.Read(el, "source"),
        Target = MappingJson.Read(el, "target"),
        Type = MappingJson.Read(el, "type"),
        Required = MappingJson.Truth(el, "required"),
    };

    private static MappingVersionView ParseVersion(JsonElement el) => new()
    {
        Version = MappingJson.Read(el, "version"),
        MappingDigest = MappingJson.Read(el, "mapping_digest"),
    };
}
