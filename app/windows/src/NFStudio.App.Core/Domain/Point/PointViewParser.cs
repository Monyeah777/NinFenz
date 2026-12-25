using System.Text.Json;
using System.Text.Json.Serialization;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.Point;

/// <summary>A-02：核心响应 → typed view 的唯一边界；形状不符返回 null，由页面沿用旧的通用 Err 文案。</summary>
public static class PointViewParser
{
    private static readonly JsonSerializerOptions Options = new()
    {
        PropertyNameCaseInsensitive = false,
        DefaultIgnoreCondition = JsonIgnoreCondition.WhenWritingNull,
        NumberHandling = JsonNumberHandling.AllowReadingFromString,
    };

    /// <summary>point-list：旧页面只在 points 是数组时展示列表；缺失/null → null（回退 Err）。</summary>
    public static PointListView? List(CoreResponse response)
    {
        var raw = Read<PointListView>(response);
        return raw?.Points is null ? null : raw;
    }

    /// <summary>point-show：要求 point 存在（旧页 r["point"] is JsonObject）；并拍平 claim_refs/input_refs 来源清单。</summary>
    public static PointShowView? Show(CoreResponse response)
    {
        var raw = Read<PointShowView>(response);
        if (raw?.Point is null) return null;
        raw.Sources = BuildSources(raw.Point.Source);
        return raw;
    }

    private static List<PointSourceRefView> BuildSources(PointSourceView? source)
    {
        var sources = new List<PointSourceRefView>();
        if (source is null) return sources;
        if (source.ClaimRefs is not null)
            foreach (var c in source.ClaimRefs)
            {
                if (c is null) continue;
                sources.Add(Copy(c, "claim"));
            }
        if (source.InputRefs is not null)
            foreach (var c in source.InputRefs)
            {
                if (c is null) continue;
                sources.Add(Copy(c, "input"));
            }
        return sources;
    }

    private static PointSourceRefView Copy(PointSourceRefView c, string listKind) => new()
    {
        ListKind = listKind,
        LedgerId = c.LedgerId,
        ClaimId = c.ClaimId,
        EvidenceSha256 = c.EvidenceSha256,
        LedgerSha256 = c.LedgerSha256,
        LedgerPath = c.LedgerPath,
        Kind = c.Kind,
        Id = c.Id,
        Digest = c.Digest,
        Locator = c.Locator,
    };

    /// <summary>point-usage：旧页面要求 used_by 是数组；缺失/null → null（回退 Err）。</summary>
    public static PointUsageView? Usage(CoreResponse response)
    {
        var raw = Read<PointUsageView>(response);
        return raw?.UsedBy is null ? null : raw;
    }

    /// <summary>point-view-show（point_id 形式）：旧页面要求 views 是数组；缺失/null → null（回退 Err）。</summary>
    public static PointViewsView? ListViews(CoreResponse response)
    {
        var raw = Read<PointViewsView>(response);
        return raw?.Views is null ? null : raw;
    }

    /// <summary>point-view-show（id 形式）：Result 是对象即成功（旧页只判 JsonObject）。</summary>
    public static PointViewStateView? ViewShow(CoreResponse response) => Read<PointViewStateView>(response);

    public static PointOperationView? Operation(CoreResponse response) => Read<PointOperationView>(response);

    public static PointRenderView? Render(CoreResponse response) => Read<PointRenderView>(response);

    public static T? Read<T>(CoreResponse response) where T : class
    {
        if (response.Result is null) return null;
        var text = response.Result.ToJsonString();
        if (string.IsNullOrEmpty(text)) return null;
        try { return JsonSerializer.Deserialize<T>(text, Options); }
        catch (JsonException) { return null; }
        catch (NotSupportedException) { return null; }
    }
}
