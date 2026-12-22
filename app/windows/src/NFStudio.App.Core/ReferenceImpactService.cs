using System.Text.Json.Nodes;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core;

/// <summary>
/// V6-19 引用影响面（谁在用）Studio 控制面：薄桥接同一 Rust 核心 op reference-impact /
/// reference-impact-verify / reference-impact-locate / reference-impact-save。不在 C# 另造引用规则；
/// CLI/Studio/MCP 同 report_digest / count。查询只读；保存必须显式 confirm（写 op 走 capability/consent）。
/// </summary>
public sealed class ReferenceImpactService
{
    private readonly CoreNative _client;
    private readonly string _home;
    public string Root => _home;

    public ReferenceImpactService(CoreNative client, string? home = null)
    {
        _client = client;
        _home = home ?? HomePaths.DataHome();
    }


    private static JsonObject Target(string kind, string? id, string? version, string? digest, string? scope)
    {
        var t = new JsonObject { ["kind"] = (kind ?? "").Trim() };
        if (!string.IsNullOrWhiteSpace(id)) t["id"] = id!.Trim();
        if (!string.IsNullOrWhiteSpace(version)) t["version"] = version!.Trim();
        if (!string.IsNullOrWhiteSpace(digest)) t["digest"] = digest!.Trim();
        if (!string.IsNullOrWhiteSpace(scope)) t["scope"] = scope!.Trim();
        return t;
    }

    /// <summary>只读「谁在用」：nf-reference-impact/1（同 report_digest）。</summary>
    public CoreResponse WhoUses(string kind, string? id, string? version = null, string? digest = null, string? scope = null)
        => _client.CallOp(CoreOps.op_reference_impact, new JsonObject { ["root"] = _home, ["target"] = Target(kind, id, version, digest, scope) });

    /// <summary>显式保存 fresh 报告到 reference-reports/&lt;ref_id&gt;.json（confirm 必须 true）。</summary>
    public CoreResponse Save(string kind, string? id, string? version, string? digest, string? scope, bool confirm, string? outPath = null)
    {
        var req = new JsonObject
        {
            ["root"] = _home, ["target"] = Target(kind, id, version, digest, scope), ["confirm"] = confirm,
        };
        if (!string.IsNullOrWhiteSpace(outPath)) req["out_path"] = outPath!.Trim();
        return _client.CallOp(CoreOps.op_reference_impact_save, req);
    }

    /// <summary>复核已保存报告：digest 复算 + index_digest 比对（stale 返回 current 重算结果）。</summary>
    public CoreResponse Verify(string reportId)
        => _client.CallOp(CoreOps.op_reference_impact_verify, new JsonObject { ["root"] = _home, ["report_id"] = (reportId ?? "").Trim() });

    /// <summary>直接复核报告对象（不要求已保存）。</summary>
    public CoreResponse VerifyReport(JsonObject report)
        => _client.CallOp(CoreOps.op_reference_impact_verify, new JsonObject { ["root"] = _home, ["report"] = report.DeepClone() });

    /// <summary>只读定位 locator：V6-07 地址#JSON Pointer 或 path:&lt;相对文件&gt;#/pointer。</summary>
    public CoreResponse Locate(string locator)
        => _client.CallOp(CoreOps.op_reference_impact_locate, new JsonObject { ["root"] = _home, ["locator"] = (locator ?? "").Trim() });
}
