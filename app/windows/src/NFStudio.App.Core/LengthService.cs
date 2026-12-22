using System.Text.Json.Nodes;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core;

/// <summary>
/// V6-25 长度预算槽位（nf-length-budget/1 + nf-length-check/1）Studio 控制面：薄桥接同一 Rust 核心 op
/// （length-budget-build / length-check / length-verify / length-budget-save / length-spec-budget-set）。
/// 不在 C# 另造计数/差值/摘要规则；CLI/MCP/Studio 调同一 core op → 同 used/remaining/over_by/under_by/status/check_digest。
/// 只读（build/check/verify）免 consent；写预算/改模板 slot.budget 必须 confirm=true（Studio 勾选；MCP 另需 capability edit + consent）。
/// </summary>
public sealed class LengthService
{
    private readonly CoreNative _client;
    private readonly string _home;
    public string Root => _home;

    public LengthService(CoreNative client, string? home = null)
    {
        _client = client;
        _home = home ?? HomePaths.DataHome();
    }


    private JsonObject SpecReq(JsonObject spec) => new() { ["spec"] = spec.DeepClone() };

    /// <summary>只读：从 nf-md-spec/1 取预算并规范化 → nf-length-budget/1（无预算=空约束，check 将给 state=na）。</summary>
    public CoreResponse BuildBudget(JsonObject spec) => _client.CallOp(CoreOps.op_length_budget_build, SpecReq(spec));

    /// <summary>只读：对真实槽位内容计数 → nf-length-check/1（used/min/max/remaining/over_by/under_by/status/path/fix）。</summary>
    public CoreResponse Check(JsonObject spec, JsonObject contents)
    {
        var req = SpecReq(spec);
        req["contents"] = contents.DeepClone();
        return _client.CallOp(CoreOps.op_length_check, req);
    }

    /// <summary>只读：旧检查报告对照当前预算+内容 → fresh / stale / invalid（不变内容）。</summary>
    public CoreResponse Verify(JsonObject report, JsonObject spec, JsonObject contents)
    {
        var req = SpecReq(spec);
        req["report"] = report.DeepClone();
        req["contents"] = contents.DeepClone();
        return _client.CallOp(CoreOps.op_length_verify, req);
    }

    /// <summary>写 op：保存规范化预算到 &lt;root&gt;/length/budgets/&lt;lb_id&gt;.json（confirm 必须 true）。</summary>
    public CoreResponse SaveBudget(JsonObject spec, bool confirm, string? at = null, string? by = null)
    {
        var req = SpecReq(spec);
        req["root"] = _home;
        req["confirm"] = confirm;
        if (!string.IsNullOrWhiteSpace(at)) req["at"] = at!.Trim();
        if (!string.IsNullOrWhiteSpace(by)) req["by"] = by!.Trim();
        return _client.CallOp(CoreOps.op_length_budget_save, req);
    }

    /// <summary>写 op：按槽位改 root 内 spec 的 slot.budget（保持正文/其他槽位字段；同步 template.json 哈希；confirm 必须 true）。</summary>
    public CoreResponse SetSpecBudget(string specPath, JsonObject patchEntry, bool confirm, string? at = null, string? by = null)
    {
        var patch = new JsonArray { patchEntry.DeepClone() };
        var req = new JsonObject
        {
            ["root"] = _home,
            ["spec_path"] = specPath,
            ["patch"] = patch,
            ["confirm"] = confirm,
        };
        if (!string.IsNullOrWhiteSpace(at)) req["at"] = at!.Trim();
        if (!string.IsNullOrWhiteSpace(by)) req["by"] = by!.Trim();
        return _client.CallOp(CoreOps.op_length_spec_budget_set, req);
    }
}
