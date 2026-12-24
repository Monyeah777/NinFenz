using System.Text.Json;
using System.Text.Json.Serialization;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.Dataset;

/// <summary>A-02：核心响应 -> typed view 的唯一边界；形状不符返回 null，由页面沿用旧的通用 Err 文案。</summary>
public static class DatasetViewParser
{
    public static DatasetContractListView? ContractList(CoreResponse response)
    {
        var raw = DatasetJson.Read<ContractListEnvelope>(response);
        return raw?.Contracts is null ? null : new DatasetContractListView(raw.Contracts);
    }

    public static DatasetListView? DatasetList(CoreResponse response)
    {
        var raw = DatasetJson.Read<DatasetListEnvelope>(response);
        return raw?.Datasets is null ? null : new DatasetListView(raw.Datasets);
    }

    public static DatasetSlotListView? SlotList(CoreResponse response)
    {
        var raw = DatasetJson.Read<SlotListEnvelope>(response);
        return raw?.Slots is null ? null : new DatasetSlotListView(raw.Slots);
    }

    public static DatasetBindingListView? BindingList(CoreResponse response)
    {
        var raw = DatasetJson.Read<BindingListEnvelope>(response);
        if (raw?.Bindings is null) return null;
        var items = raw.Bindings.Select(b => new DatasetBindingListItem(
            b.Id ?? "", b.Slot ?? "", TargetDisplay(b.Target), b.BindingDigest ?? "")).ToList();
        return new DatasetBindingListView(items);
    }

    private static string TargetDisplay(JsonElement? target)
    {
        if (target is null || target.Value.ValueKind != JsonValueKind.Object) return "";
        var t = target.Value;
        return PropertyText(t, "kind") + ":" + PropertyText(t, "ref");
    }

    private static string PropertyText(JsonElement obj, string name) =>
        obj.TryGetProperty(name, out var value) ? DatasetText.NodeText(value) : "";

    private sealed class ContractListEnvelope
    {
        [JsonPropertyName("contracts")] public List<DatasetContractListItem>? Contracts { get; init; }
    }

    private sealed class DatasetListEnvelope
    {
        [JsonPropertyName("datasets")] public List<DatasetListItem>? Datasets { get; init; }
    }

    private sealed class SlotListEnvelope
    {
        [JsonPropertyName("slots")] public List<DatasetSlotListItem>? Slots { get; init; }
    }

    private sealed class BindingListEnvelope
    {
        [JsonPropertyName("bindings")] public List<BindingListRow>? Bindings { get; init; }
    }

    private sealed class BindingListRow
    {
        [JsonPropertyName("id")] public string? Id { get; init; }
        [JsonPropertyName("slot")] public string? Slot { get; init; }
        [JsonPropertyName("target")] public JsonElement? Target { get; init; }
        [JsonPropertyName("binding_digest")] public string? BindingDigest { get; init; }
    }
}
