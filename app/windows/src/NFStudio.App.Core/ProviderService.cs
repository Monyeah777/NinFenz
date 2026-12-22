using System.Text.Json.Nodes;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core;

/// <summary>
/// V6-50 供应商能力卡 / 模型无关路由 Studio 控制面：
/// 全部经同一 Rust 核心 op：provider-card-list / provider-card-show / provider-card-validate /
/// provider-card-save / route-plan / route-save / route-show / route-list / route-verify / provider-needs-attach。
/// 不在 C# 侧另算 digest/资格：provider_digest、plan_digest、catalog_digest、candidates 的 eligible/met/missing/score/why/chosen、
/// 缺项原因（缺能力/上下文不足/隐私不足/不能离线/超成本/不可用）、local+online 全列表都由 core 产出；页面只展示。
/// 读 op（list/show/validate/route-plan/show/list/verify）零写；写 op（provider-card-save / route-save / provider-needs-attach，
/// capability edit + consent；attach-needs 还要 confirm+reason 零写门）由核心校验。
/// 本机 WinUI 构建 / UI smoke / 屏幕读屏器未跑（静态面）。
/// </summary>
public sealed class ProviderService
{
    private readonly CoreNative _client;
    private readonly string _home;
    public string Root => _home;

    public ProviderService(CoreNative client, string? home = null)
    {
        _client = client;
        _home = home ?? HomePaths.DataHome();
    }


    private static JsonNode? TryParse(string? json)
    {
        if (string.IsNullOrWhiteSpace(json)) return null;
        try { return JsonNode.Parse(json!)?.DeepClone(); } catch { return null; }
    }

    /// <summary>只读：扫 &lt;root&gt;/provider-cards/*.json 列全部能力卡（local+online 全列；坏/被改进 invalid 不静默跳过）。</summary>
    public CoreResponse List() => _client.CallOp(CoreOps.op_provider_card_list, new JsonObject { ["root"] = _home });

    /// <summary>只读：取一张 provider 能力卡（复核 schema/id/文件名/provider_digest；被改/改名→NF-RTE-014）。</summary>
    public CoreResponse Show(string providerId) =>
        _client.CallOp(CoreOps.op_provider_card_show, new JsonObject { ["root"] = _home, ["provider_id"] = (providerId ?? "").Trim() });

    /// <summary>只读：校验内联能力卡 JSON 或已存 providerId → nf-provider-validate/1（ok/source/card/provider_digest/issues/validate_digest）。</summary>
    public CoreResponse Validate(string? cardJson = null, string? providerId = null)
    {
        var req = new JsonObject { ["root"] = _home };
        var parsed = TryParse(cardJson);
        if (parsed is not null) req["card"] = parsed;
        var id = (providerId ?? "").Trim();
        if (id.Length > 0) req["provider_id"] = id;
        return _client.CallOp(CoreOps.op_provider_card_validate, req);
    }

    /// <summary>写 op（fs_write + capability edit + consent）：归一化能力卡 + provider_digest 保存 &lt;root&gt;/provider-cards/&lt;id&gt;.json。</summary>
    public CoreResponse SaveCard(string cardJson)
    {
        var parsed = TryParse(cardJson);
        var req = new JsonObject { ["root"] = _home };
        if (parsed is not null) req["card"] = parsed;
        return _client.CallOp(CoreOps.op_provider_card_save, req);
    }

    /// <summary>只读：按 needs JSON 计算路由计划 → nf-route-plan/1（candidates 全列 local+online；缺项/score/why/chosen）。</summary>
    public CoreResponse Plan(string needsJson)
    {
        var parsed = TryParse(needsJson);
        var req = new JsonObject { ["root"] = _home };
        if (parsed is not null) req["needs"] = parsed;
        return _client.CallOp(CoreOps.op_route_plan, req);
    }

    /// <summary>只读：按 nf-routing-request/1 JSON 计算路由计划。</summary>
    public CoreResponse PlanFromRequest(string requestJson)
    {
        var parsed = TryParse(requestJson);
        var req = new JsonObject { ["root"] = _home };
        if (parsed is not null) req["request"] = parsed;
        return _client.CallOp(CoreOps.op_route_plan, req);
    }

    /// <summary>写 op（capability edit + consent）：保存路线计划 &lt;root&gt;/route-plans/rp_&lt;plan_digest[:16]&gt;.json（同 id 同 digest 幂等）。</summary>
    public CoreResponse SavePlan(string needsJson)
    {
        var parsed = TryParse(needsJson);
        var req = new JsonObject { ["root"] = _home };
        if (parsed is not null) req["needs"] = parsed;
        return _client.CallOp(CoreOps.op_route_save, req);
    }

    /// <summary>只读：取已存路线计划（复核 schema/id/plan_digest；缺→NF-RTE-004；被改/改名→NF-RTE-014）。</summary>
    public CoreResponse ShowPlan(string planId) =>
        _client.CallOp(CoreOps.op_route_show, new JsonObject { ["root"] = _home, ["plan_id"] = (planId ?? "").Trim() });

    /// <summary>只读：列出路线计划摘要（坏/被改进 invalid）。</summary>
    public CoreResponse ListPlans() => _client.CallOp(CoreOps.op_route_list, new JsonObject { ["root"] = _home });

    /// <summary>只读：复核内联计划 JSON 或已存 planId → nf-route-verify/1（plan_digest、catalog stale、按 needs 重算）。</summary>
    public CoreResponse Verify(string? planId = null, string? planJson = null)
    {
        var req = new JsonObject { ["root"] = _home };
        var parsed = TryParse(planJson);
        if (parsed is not null)
        {
            req["plan"] = parsed;
        }
        else
        {
            var id = (planId ?? "").Trim();
            if (id.Length > 0) req["plan_id"] = id;
        }
        return _client.CallOp(CoreOps.op_route_verify, req);
    }

    /// <summary>
    /// 写 op（fs_write + capability edit + consent；confirm+reason 必填）：把模型无关 needs 挂到 task（新 task_digest/id 版本）或 recipe.provider_needs。
    /// needs 不含 provider/model 名；换 provider 不改 provider_needs/target_digest。
    /// </summary>
    public CoreResponse AttachNeeds(string target, string? taskId, string? recipePath, string needsJson, bool confirm, string reason)
    {
        var req = new JsonObject
        {
            ["root"] = _home,
            ["target"] = (target ?? "").Trim(),
            ["confirm"] = confirm,
            ["reason"] = reason ?? "",
            ["by"] = "studio",
        };
        var parsed = TryParse(needsJson);
        if (parsed is not null) req["needs"] = parsed;
        var tid = (taskId ?? "").Trim();
        if (tid.Length > 0) req["task_id"] = tid;
        var rp = (recipePath ?? "").Trim();
        if (rp.Length > 0) req["recipe_path"] = rp;
        return _client.CallOp(CoreOps.op_provider_needs_attach, req);
    }
}
