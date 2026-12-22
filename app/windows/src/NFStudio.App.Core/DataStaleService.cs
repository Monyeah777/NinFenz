using System.Text.Json.Nodes;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core;

/// <summary>
/// V6-24 数据陈旧标记（nf-data-stale/1）Studio 控制面：薄桥接同一 Rust 核心 op
/// （stale-check / stale-preflight / stale-show / stale-recompute / stale-ignore）。
/// 不在 C# 另造 stale 判定/摘要/重算规则；CLI/MCP/Studio 调同一 core op → 同 report_digest / state / summary / items digests。
/// 只读免 consent；写（stale-recompute / stale-ignore）必须 confirm=true（Studio 勾选确认；MCP 另需 capability grant + consent）。
/// 旧稿仍可看但标旧（stale）；重算只动 stale 受影响项；失败保持 stale/blocked 且无半写。
/// </summary>
public sealed class DataStaleService
{
    private readonly CoreNative _client;
    private readonly string _home;
    public string Root => _home;

    public DataStaleService(CoreNative client, string? home = null)
    {
        _client = client;
        _home = home ?? HomePaths.DataHome();
    }


    private JsonObject BaseReq(string[]? outputs)
    {
        var req = new JsonObject { ["root"] = _home };
        if (outputs is { Length: > 0 })
        {
            var arr = new JsonArray();
            foreach (var o in outputs) if (!string.IsNullOrWhiteSpace(o)) arr.Add(o.Trim());
            if (arr.Count > 0) req["outputs"] = arr;
        }
        return req;
    }

    /// <summary>只读：数据陈旧检查 → nf-data-stale/1（state/summary/items/stale_items/unknown_items/preflight/report_digest）。</summary>
    public CoreResponse Check(string[]? outputs = null) => _client.CallOp(CoreOps.op_stale_check, BaseReq(outputs));

    /// <summary>只读：交付前预检 → nf-data-stale-preflight/1（can_deliver 仅在全 fresh 且无 unknown 时为 true）。</summary>
    public CoreResponse Preflight(string[]? outputs = null) => _client.CallOp(CoreOps.op_stale_preflight, BaseReq(outputs));

    /// <summary>只读：列已保存报告；给 id 取回并复算 report_digest（被改 → NF-STALE-005）。</summary>
    public CoreResponse Show(string? id = null)
    {
        var req = new JsonObject { ["root"] = _home };
        if (!string.IsNullOrWhiteSpace(id)) req["id"] = id!.Trim();
        return _client.CallOp(CoreOps.op_stale_show, req);
    }

    /// <summary>写 op：只重算 stale 受影响项（confirm 必须 true；fresh 节点不变；旧值/旧 trace/旧 report 保留；失败整次回滚）。</summary>
    public CoreResponse Recompute(bool confirm, string[]? outputs = null, string? at = null, string? by = null, string? expectReportDigest = null)
    {
        var req = BaseReq(outputs);
        req["confirm"] = confirm;
        if (!string.IsNullOrWhiteSpace(at)) req["at"] = at!.Trim();
        if (!string.IsNullOrWhiteSpace(by)) req["by"] = by!.Trim();
        if (!string.IsNullOrWhiteSpace(expectReportDigest)) req["expect_report_digest"] = expectReportDigest!.Trim();
        return _client.CallOp(CoreOps.op_stale_recompute, req);
    }

    /// <summary>写 op：记录显式 ignore ack（confirm 必须 true 且 by 必填；报告仍 stale、can_deliver 仍 false）。</summary>
    public CoreResponse Ignore(string by, string? note, bool confirm, string[]? outputs = null, string? at = null)
    {
        var req = BaseReq(outputs);
        req["confirm"] = confirm;
        if (!string.IsNullOrWhiteSpace(by)) req["by"] = by.Trim();
        if (note is not null) req["note"] = note;
        if (!string.IsNullOrWhiteSpace(at)) req["at"] = at!.Trim();
        return _client.CallOp(CoreOps.op_stale_ignore, req);
    }
}
