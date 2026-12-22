using System.Text.Json.Nodes;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core;

/// <summary>
/// V6-33 形态间一致性检查（nf-consistency-policy/1 · nf-consistency-report/1）Studio 控制面：全部经同一 Rust 核心 op
/// （consistency-policy-list/show/validate/save、consistency-check、consistency-report-list/show/verify/save），
/// 不在 C# 另造比较/摘要规则；与 CLI/MCP 同 report_digest / mismatches / repairs。
/// 只读 op 免 consent；写 op（policy-save / report-save）必须 confirm=true（本页勾选确认）。
/// 修复不在此另造写路径：页面按 report.repairs 的 action 调既有 CardService/ProjectionService/QaService（card-reset/card-reproject/projection-reset/projection-reproject/qa-edit/qa-reproject），全部需勾选确认。
/// </summary>
public sealed class ConsistencyService
{
    private readonly CoreNative _client;
    private readonly string _home;
    public string Root => _home;

    public ConsistencyService(CoreNative client, string? home = null)
    {
        _client = client;
        _home = home ?? HomePaths.DataHome();
    }


    /// <summary>只读：列出 root/consistency-policies/*.json（valid/units_count/policy_digest/source_graph）。</summary>
    public CoreResponse PolicyList() => _client.CallOp(CoreOps.op_consistency_policy_list, new JsonObject { ["root"] = _home });

    /// <summary>只读：看一条 nf-consistency-policy/1（units/forms/field/match/normalize/source_graph/policy_digest + issues）。</summary>
    public CoreResponse PolicyShow(string id) => _client.CallOp(CoreOps.op_consistency_policy_show, new JsonObject { ["root"] = _home, ["id"] = (id ?? "").Trim() });

    /// <summary>只读：校验 nf-consistency-policy/1 草稿（schema + 语义 + source 存在 + policy_digest 复算）。</summary>
    public CoreResponse PolicyValidate(JsonObject policy) =>
        _client.CallOp(CoreOps.op_consistency_policy_validate, new JsonObject { ["root"] = _home, ["policy"] = policy.DeepClone() });

    /// <summary>写 op（confirm 必需）：保存 policy 到 root/consistency-policies/&lt;id&gt;.json；同 id 异内容需显式 replace，不静默覆盖。</summary>
    public CoreResponse PolicySave(JsonObject policy, bool confirm = false, bool replace = false, string? at = null, string? by = null)
    {
        var req = new JsonObject { ["root"] = _home, ["policy"] = policy.DeepClone(), ["confirm"] = confirm };
        if (replace) req["replace"] = true;
        if (!string.IsNullOrWhiteSpace(at)) req["at"] = at;
        if (!string.IsNullOrWhiteSpace(by)) req["by"] = by;
        return _client.CallOp(CoreOps.op_consistency_policy_save, req);
    }

    /// <summary>只读：按 policy 从 V6-30 graph(longform) / V6-31 deck(cards) / V6-32 qa set(qa) 收集观察并与当前 source canonical 比较 → nf-consistency-report/1；不改任何内容。</summary>
    public CoreResponse Check(string policyId, string? deckId = null, string? qaSetId = null)
    {
        var req = new JsonObject { ["root"] = _home, ["policy_id"] = (policyId ?? "").Trim() };
        var artifacts = new JsonObject();
        if (!string.IsNullOrWhiteSpace(deckId)) artifacts["cards"] = deckId!.Trim();
        if (!string.IsNullOrWhiteSpace(qaSetId)) artifacts["qa"] = qaSetId!.Trim();
        if (artifacts.Count > 0) req["artifacts"] = artifacts;
        return _client.CallOp(CoreOps.op_consistency_check, req);
    }

    /// <summary>只读：列出 root/consistency-reports/*.json（valid/passed/mismatch/missing/unknown/policy/report_digest/created_at）。</summary>
    public CoreResponse ReportList() => _client.CallOp(CoreOps.op_consistency_report_list, new JsonObject { ["root"] = _home });

    /// <summary>只读：看一份已保存 report + valid + current/stale/stale_reasons（旧报告可读但不冒充当前）。</summary>
    public CoreResponse ReportShow(string id) => _client.CallOp(CoreOps.op_consistency_report_show, new JsonObject { ["root"] = _home, ["id"] = (id ?? "").Trim() });

    /// <summary>只读：复算 report_digest/id/summary/mismatches；对当前 policy/inputs 复核 current/stale。</summary>
    public CoreResponse ReportVerify(string id)
    {
        var req = new JsonObject { ["root"] = _home, ["id"] = (id ?? "").Trim() };
        return _client.CallOp(CoreOps.op_consistency_report_verify, req);
    }

    /// <summary>只读：校验一份未保存的 report（草稿/手工改过的 report → valid=false 与 issues path）。</summary>
    public CoreResponse ReportVerifyValue(JsonObject report) =>
        _client.CallOp(CoreOps.op_consistency_report_verify, new JsonObject { ["root"] = _home, ["report"] = report.DeepClone() });

    /// <summary>写 op（confirm 必需）：按内容寻址保存报告到 root/consistency-reports/&lt;id&gt;.json；旧报告不覆盖（同 id 异内容 NF-CONS-011）。</summary>
    public CoreResponse ReportSave(JsonObject report, bool confirm = false, string? at = null, string? by = null)
    {
        var req = new JsonObject { ["root"] = _home, ["report"] = report.DeepClone(), ["confirm"] = confirm };
        if (!string.IsNullOrWhiteSpace(at)) req["at"] = at;
        if (!string.IsNullOrWhiteSpace(by)) req["by"] = by;
        return _client.CallOp(CoreOps.op_consistency_report_save, req);
    }
}
