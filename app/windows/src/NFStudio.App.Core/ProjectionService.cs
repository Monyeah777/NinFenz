using System.Text.Json.Nodes;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core;

/// <summary>
/// V6-30 同源多形投影（nf-projection-graph/1 · nf-projection-impact/1）Studio 控制面：全部经同一 Rust 核心 op
/// （projection-list/show/history/impact/validate/create/reproject/tweak/reset），不在 C# 另造 schema/digest/影响面规则；
/// 与 CLI/MCP 同 projection_digest / render_digest / impact_digest。读 op 免 consent；写 op 必须 confirm=true（本页勾选确认）。
/// </summary>
public sealed class ProjectionService
{
    private readonly CoreNative _client;
    private readonly string _home;
    public string Root => _home;

    public ProjectionService(CoreNative client, string? home = null)
    {
        _client = client;
        _home = home ?? HomePaths.DataHome();
    }


    /// <summary>只读：列出 root/projections/*.json 及 fresh/affected 摘要。</summary>
    public CoreResponse List() => _client.CallOp(CoreOps.op_projection_list, new JsonObject { ["root"] = _home });

    /// <summary>只读：看投影图/三形态 placements（fresh/affected/invalid/source_error/来源链/history）；digest 读旧快照。</summary>
    public CoreResponse Show(string id, string? digest = null)
    {
        var req = new JsonObject { ["root"] = _home, ["id"] = (id ?? "").Trim() };
        if (!string.IsNullOrWhiteSpace(digest)) req["digest"] = digest.Trim();
        return _client.CallOp(CoreOps.op_projection_show, req);
    }

    /// <summary>只读：旧 projection 快照列表。</summary>
    public CoreResponse History(string id) => _client.CallOp(CoreOps.op_projection_history, new JsonObject { ["root"] = _home, ["id"] = (id ?? "").Trim() });

    /// <summary>只读：改 source 后的影响面 → nf-projection-impact/1（逐 form/unit/path old→new digest）。</summary>
    public CoreResponse Impact(string id) => _client.CallOp(CoreOps.op_projection_impact, new JsonObject { ["root"] = _home, ["id"] = (id ?? "").Trim() });

    /// <summary>只读：校验 projection graph（schema/source/已注册 form-unit/唯一性/digest 复算）。</summary>
    public CoreResponse Validate(JsonObject graph) =>
        _client.CallOp(CoreOps.op_projection_validate, new JsonObject { ["root"] = _home, ["graph"] = graph.DeepClone() });

    /// <summary>写 op（confirm 必需）：由草稿建图并投影三形态；source 本体不复制。</summary>
    public CoreResponse Create(JsonObject graph, bool confirm = false, string? at = null, string? by = null)
    {
        var req = new JsonObject { ["root"] = _home, ["graph"] = graph.DeepClone(), ["confirm"] = confirm };
        if (!string.IsNullOrWhiteSpace(at)) req["at"] = at;
        if (!string.IsNullOrWhiteSpace(by)) req["by"] = by;
        return _client.CallOp(CoreOps.op_projection_create, req);
    }

    /// <summary>写 op（confirm 必需）：只重投影 affected（fresh 字节不变；旧图快照保留；坏 source 失败零写入）。</summary>
    public CoreResponse Reproject(string id, bool confirm, string? expectProjectionDigest = null, string? at = null, string? by = null, string? expectImpactDigest = null)
    {
        var req = new JsonObject { ["root"] = _home, ["id"] = (id ?? "").Trim(), ["confirm"] = confirm };
        if (!string.IsNullOrWhiteSpace(expectProjectionDigest)) req["expect_projection_digest"] = expectProjectionDigest;
        if (!string.IsNullOrWhiteSpace(at)) req["at"] = at;
        if (!string.IsNullOrWhiteSpace(by)) req["by"] = by;
        if (expectImpactDigest is not null) req["expect_impact_digest"] = expectImpactDigest;
        return _client.CallOp(CoreOps.op_projection_reproject, req);
    }

    /// <summary>写 op（confirm 必需）：per-placement 本地展示微调（prefix/suffix/label/emphasis），保留来源链。</summary>
    public CoreResponse Tweak(string id, string placementId, JsonObject tweak, bool confirm, string? expectProjectionDigest = null, string? at = null, string? by = null)
    {
        var req = new JsonObject { ["root"] = _home, ["id"] = (id ?? "").Trim(), ["placement_id"] = (placementId ?? "").Trim(), ["tweak"] = tweak.DeepClone(), ["confirm"] = confirm };
        if (!string.IsNullOrWhiteSpace(expectProjectionDigest)) req["expect_projection_digest"] = expectProjectionDigest;
        if (!string.IsNullOrWhiteSpace(at)) req["at"] = at;
        if (!string.IsNullOrWhiteSpace(by)) req["by"] = by;
        return _client.CallOp(CoreOps.op_projection_tweak, req);
    }

    /// <summary>写 op（confirm 必需）：reset 该 placement 的 tweak，按所钉 source_digest 的 canonical 文本还原，来源链不变。</summary>
    public CoreResponse Reset(string id, string placementId, bool confirm, string? expectProjectionDigest = null, string? at = null, string? by = null)
    {
        var req = new JsonObject { ["root"] = _home, ["id"] = (id ?? "").Trim(), ["placement_id"] = (placementId ?? "").Trim(), ["confirm"] = confirm };
        if (!string.IsNullOrWhiteSpace(expectProjectionDigest)) req["expect_projection_digest"] = expectProjectionDigest;
        if (!string.IsNullOrWhiteSpace(at)) req["at"] = at;
        if (!string.IsNullOrWhiteSpace(by)) req["by"] = by;
        return _client.CallOp(CoreOps.op_projection_reset, req);
    }
}
