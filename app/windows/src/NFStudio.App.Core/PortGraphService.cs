using System.Text.Json.Nodes;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core;

/// <summary>
/// Port Graph / asset ledger queries and explicitly confirmed writes for Studio. All routing, ledger and plan
/// decisions go through the shared Rust core ops; C# only forwards typed JSON requests and
/// never reimplements contract matching or stale rules.
/// </summary>
public sealed class PortGraphService
{
    private readonly CoreNative _client;
    private readonly string _home;
    public string Root => _home;

    public PortGraphService(CoreNative client, string? home = null)
    {
        _client = client;
        _home = home ?? HomePaths.DataHome();
    }

    public CoreResponse Route(JsonObject request) => _client.CallOp(CoreOps.op_port_route, request);
    public CoreResponse Plan(JsonObject request) => _client.CallOp(CoreOps.op_port_plan, request);
    public CoreResponse GraphCheck(JsonObject request) => _client.CallOp(CoreOps.op_port_graph_check, request);
    public CoreResponse StaleDiff(JsonObject request) => _client.CallOp(CoreOps.op_port_stale_diff, request);
    public CoreResponse TemplateRequirements(JsonObject template) => _client.CallOp(CoreOps.op_template_port_requirements, new JsonObject { ["template"] = template.DeepClone() });
    public CoreResponse TemplatePlan(JsonObject request) => _client.CallOp(CoreOps.op_template_port_plan, request);
    public CoreResponse OrderPlan(JsonObject request) => _client.CallOp(CoreOps.op_order_port_plan, request);
    public CoreResponse OrderBatchPlan(JsonObject request) => _client.CallOp(CoreOps.op_order_batch_port_plan, request);
    public CoreResponse PlanStale(JsonObject request) => _client.CallOp(CoreOps.op_port_plan_stale, request);
    public CoreResponse Call(JsonObject request) => _client.CallOp(CoreOps.op_port_call, request);
    public CoreResponse PlanCall(JsonObject request) => _client.CallOp(CoreOps.op_port_plan_call, request);

    /// <summary>
    /// Execute a same-bucket write core_op through the port runtime. Requests use the wrapper's
    /// requirements+request or plan+requests shape; Studio always targets its own data root and
    /// never bypasses the explicit confirm gate.
    /// </summary>
    public CoreResponse PortInvoke(JsonObject request, bool confirm = false) => PortBucketWrite(CoreOps.op_port_invoke, request, confirm);
    public CoreResponse PortRun(JsonObject request, bool confirm = false) => PortBucketWrite(CoreOps.op_port_run, request, confirm);
    public CoreResponse PortExport(JsonObject request, bool confirm = false) => PortBucketWrite(CoreOps.op_port_export, request, confirm);
    public CoreResponse PortAudit(JsonObject request, bool confirm = false) => PortBucketWrite(CoreOps.op_port_audit, request, confirm);
    public CoreResponse PortPack(JsonObject request, bool confirm = false) => PortBucketWrite(CoreOps.op_port_pack, request, confirm);
    public CoreResponse PortImport(JsonObject request, bool confirm = false) => PortBucketWrite(CoreOps.op_port_import, request, confirm);
    public CoreResponse PortEvidence(JsonObject request, bool confirm = false) => PortBucketWrite(CoreOps.op_port_evidence, request, confirm);
    public CoreResponse PortCcos(JsonObject request, bool confirm = false) => PortBucketWrite(CoreOps.op_port_ccos, request, confirm);
    public CoreResponse PortTrust(JsonObject request, bool confirm = false) => PortBucketWrite(CoreOps.op_port_trust, request, confirm);

    private CoreResponse PortBucketWrite(string op, JsonObject request, bool confirm)
    {
        if (!confirm) return ConfirmRequired();
        var req = (JsonObject)request.DeepClone();
        req["root"] = _home;
        return _client.CallOp(op, req);
    }

    /// <summary>List ledger records for the Studio data root, optionally filtered by contract or routing eligibility.</summary>
    public CoreResponse LedgerList(string status = "candidate", string? contract = null, bool? routeEligible = null)
    {
        var req = new JsonObject { ["root"] = _home, ["status"] = status };
        if (!string.IsNullOrWhiteSpace(contract)) req["contract"] = contract.Trim();
        if (routeEligible.HasValue) req["route_eligible"] = routeEligible.Value;
        return _client.CallOp(CoreOps.op_asset_ledger_list, req);
    }

    public CoreResponse LedgerVerify() => _client.CallOp(CoreOps.op_asset_ledger_verify, new JsonObject { ["root"] = _home });

    private static CoreResponse ConfirmRequired() => CoreResponse.Parse("{\"ok\":false,\"exit\":3,\"error\":{\"code\":\"NF-E-003\",\"message\":\"write op requires explicit confirm\",\"fix\":\"set confirm=true only after user review\",\"exit\":3}}");

    public CoreResponse LedgerPropose(JsonObject asset, bool confirm = false)
    {
        if (!confirm) return ConfirmRequired();
        return _client.CallOp(CoreOps.op_asset_ledger_propose, new JsonObject { ["root"] = _home, ["asset"] = asset.DeepClone() });
    }

    public CoreResponse LedgerImport(string source, string sourceRoot, string at, bool confirm = false)
    {
        if (!confirm) return ConfirmRequired();
        return _client.CallOp(CoreOps.op_asset_ledger_import, new JsonObject { ["root"] = _home, ["source"] = source, ["source_root"] = sourceRoot, ["at"] = at });
    }

    public CoreResponse LedgerReenter(JsonObject provenance, long contentLen, string contract, string at, bool confirm = false)
    {
        if (!confirm) return ConfirmRequired();
        return _client.CallOp(CoreOps.op_asset_ledger_reenter, new JsonObject { ["root"] = _home, ["provenance"] = provenance.DeepClone(), ["content_len"] = contentLen, ["contract"] = contract, ["at"] = at });
    }

    public CoreResponse LedgerReview(string id, string decision, string reviewer, string at, string note = "", bool confirm = false)
    {
        if (!confirm) return ConfirmRequired();
        return _client.CallOp(CoreOps.op_asset_ledger_review, new JsonObject { ["root"] = _home, ["id"] = id, ["decision"] = decision, ["reviewer"] = reviewer, ["at"] = at, ["note"] = note });
    }

    public CoreResponse LedgerPromote(string id, string reviewer, string at, string note = "", bool confirm = false)
    {
        if (!confirm) return ConfirmRequired();
        return _client.CallOp(CoreOps.op_asset_ledger_promote, new JsonObject { ["root"] = _home, ["id"] = id, ["reviewer"] = reviewer, ["at"] = at, ["note"] = note });
    }

    public CoreResponse LedgerDeprecate(string id, string reviewer, string at, string note = "", JsonObject? replacedBy = null, bool confirm = false)
    {
        if (!confirm) return ConfirmRequired();
        var req = new JsonObject { ["root"] = _home, ["id"] = id, ["reviewer"] = reviewer, ["at"] = at, ["note"] = note };
        if (replacedBy is not null) req["replaced_by"] = replacedBy.DeepClone();
        return _client.CallOp(CoreOps.op_asset_ledger_deprecate, req);
    }

    public CoreResponse LedgerMarkStale(string id, string reviewer, string at, string reason, bool confirm = false)
    {
        if (!confirm) return ConfirmRequired();
        return _client.CallOp(CoreOps.op_asset_ledger_mark_stale, new JsonObject { ["root"] = _home, ["id"] = id, ["reviewer"] = reviewer, ["at"] = at, ["reason"] = reason });
    }

    public CoreResponse LedgerRefresh(string id, string reviewer, string at, string note = "", bool confirm = false)
    {
        if (!confirm) return ConfirmRequired();
        return _client.CallOp(CoreOps.op_asset_ledger_refresh, new JsonObject { ["root"] = _home, ["id"] = id, ["reviewer"] = reviewer, ["at"] = at, ["note"] = note });
    }
}
