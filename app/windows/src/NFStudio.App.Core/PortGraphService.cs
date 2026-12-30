using System.Text.Json.Nodes;
using NFStudio.CoreClient;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core;

/// <summary>
/// Read-only Port Graph / asset ledger control plane for Studio. All routing, ledger and plan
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

    /// <summary>List ledger records for the Studio data root, optionally filtered by contract or routing eligibility.</summary>
    public CoreResponse LedgerList(string status = "candidate", string? contract = null, bool? routeEligible = null)
    {
        var req = new JsonObject { ["root"] = _home, ["status"] = status };
        if (!string.IsNullOrWhiteSpace(contract)) req["contract"] = contract.Trim();
        if (routeEligible.HasValue) req["route_eligible"] = routeEligible.Value;
        return _client.CallOp(CoreOps.op_asset_ledger_list, req);
    }

    public CoreResponse LedgerVerify() => _client.CallOp(CoreOps.op_asset_ledger_verify, new JsonObject { ["root"] = _home });
}
