using System.Text.Json.Nodes;
using NFStudio.CoreClient;

namespace NFStudio.App.Core;

/// <summary>Typed summary of a single port call; Value is null when the response is not a valid success object.</summary>
public sealed record PortGraphCall<T>(T? Value, CoreResponse Response) where T : class;

public sealed record PortRouteSummary(bool Routable, int Requirements, string? PlanDigest);
public sealed record PortPlanSummary(bool Routable, bool Legacy, int Plans, string? PlanDigest);
public sealed record PortLedgerRecordView(string Id, string Status, string Digest);
public sealed record PortLedgerListView(int Count, IReadOnlyList<PortLedgerRecordView> Records);
public sealed record PortLedgerVerifyView(bool Ok, int Total, IReadOnlyList<string> IssueCodes, string? RecordsDigest);
public sealed record PortClosurePlanView(bool Reachable, int Steps, int Missing, string? PlanDigest);
public sealed record PortGraphCheckView(bool Typed, bool Routable, int Bindings, int Edges, int Issues, string? PlanDigest);
public sealed record PortStaleDiffView(IReadOnlyList<string> Stale, string? CurrentPlanDigest);

/// <summary>
/// UI-facing read-only facade over PortGraphService. All decisions remain in the shared Rust
/// core; this only turns CoreResponse objects into typed summaries for future Port pages.
/// </summary>
public sealed class PortGraphPageViewModel
{
    private readonly PortGraphService _service;
    public PortGraphPageViewModel(PortGraphService service) { _service = service; }
    public string Root => _service.Root;

    public PortGraphCall<PortRouteSummary> Route(JsonObject request)
    {
        var response = _service.Route(request);
        return new PortGraphCall<PortRouteSummary>(ParseRoute(response), response);
    }

    public PortGraphCall<PortPlanSummary> TemplatePlan(JsonObject request) => Planned(_service.TemplatePlan(request));
    public PortGraphCall<PortPlanSummary> OrderPlan(JsonObject request) => Planned(_service.OrderPlan(request));
    public PortGraphCall<PortPlanSummary> OrderBatchPlan(JsonObject request) => Planned(_service.OrderBatchPlan(request));

    public PortGraphCall<PortLedgerListView> LedgerList(string status = "candidate", string? contract = null, bool? routeEligible = null)
    {
        var response = _service.LedgerList(status, contract, routeEligible);
        return new PortGraphCall<PortLedgerListView>(ParseLedgerList(response), response);
    }

    public PortGraphCall<PortLedgerVerifyView> LedgerVerify()
    {
        var response = _service.LedgerVerify();
        return new PortGraphCall<PortLedgerVerifyView>(ParseLedgerVerify(response), response);
    }

    public PortGraphCall<PortClosurePlanView> Plan(JsonObject request)
    {
        var response = _service.Plan(request);
        if (!response.Ok || response.StructuredContent is not { } o) return new PortGraphCall<PortClosurePlanView>(null, response);
        var summary = new PortClosurePlanView(
            o["reachable"]?.GetValue<bool>() == true,
            (o["steps"] as JsonArray)?.Count ?? 0,
            (o["missing"] as JsonArray)?.Count ?? 0,
            o["plan_digest"]?.GetValue<string>());
        return new PortGraphCall<PortClosurePlanView>(summary, response);
    }

    public PortGraphCall<PortGraphCheckView> GraphCheck(JsonObject request)
    {
        var response = _service.GraphCheck(request);
        if (!response.Ok || response.StructuredContent is not { } o) return new PortGraphCall<PortGraphCheckView>(null, response);
        var summary = new PortGraphCheckView(
            o["typed"]?.GetValue<bool>() == true,
            o["routable"]?.GetValue<bool>() == true,
            (o["bindings"] as JsonArray)?.Count ?? 0,
            (o["edges"] as JsonArray)?.Count ?? 0,
            (o["issues"] as JsonArray)?.Count ?? 0,
            o["plan_digest"]?.GetValue<string>());
        return new PortGraphCall<PortGraphCheckView>(summary, response);
    }

    public PortGraphCall<PortStaleDiffView> StaleDiff(JsonObject request)
    {
        var response = _service.StaleDiff(request);
        if (!response.Ok || response.StructuredContent is not { } o) return new PortGraphCall<PortStaleDiffView>(null, response);
        var stale = new List<string>();
        if (o["stale"] is JsonArray arr)
            foreach (var item in arr)
                if (item is JsonValue v && v.TryGetValue<string>(out var id)) stale.Add(id);
        var summary = new PortStaleDiffView(stale, o["current_plan_digest"]?.GetValue<string>());
        return new PortGraphCall<PortStaleDiffView>(summary, response);
    }

    private static PortGraphCall<PortPlanSummary> Planned(CoreResponse response)
    {
        if (!response.Ok || response.StructuredContent is not { } o) return new PortGraphCall<PortPlanSummary>(null, response);
        var summary = new PortPlanSummary(
            o["routable"]?.GetValue<bool>() == true,
            o["legacy"]?.GetValue<bool>() == true,
            (o["plans"] as JsonArray)?.Count ?? 0,
            o["plan_digest"]?.GetValue<string>());
        return new PortGraphCall<PortPlanSummary>(summary, response);
    }

    private static PortRouteSummary? ParseRoute(CoreResponse response)
    {
        if (!response.Ok || response.StructuredContent is not { } o) return null;
        return new PortRouteSummary(o["routable"]?.GetValue<bool>() == true,
            (o["requirements"] as JsonArray)?.Count ?? 0, o["plan_digest"]?.GetValue<string>());
    }

    private static PortLedgerListView? ParseLedgerList(CoreResponse response)
    {
        if (!response.Ok || response.StructuredContent is not { } o) return null;
        var records = new List<PortLedgerRecordView>();
        if (o["records"] is JsonArray arr)
            foreach (var item in arr)
                if (item is JsonObject r)
                    records.Add(new PortLedgerRecordView(r["id"]?.GetValue<string>() ?? "",
                        r["status"]?.GetValue<string>() ?? "", r["digest"]?.GetValue<string>() ?? ""));
        return new PortLedgerListView(o["count"]?.GetValue<int>() ?? records.Count, records);
    }

    private static PortLedgerVerifyView? ParseLedgerVerify(CoreResponse response)
    {
        if (!response.Ok || response.StructuredContent is not { } o) return null;
        var codes = new List<string>();
        if (o["issues"] is JsonArray arr)
            foreach (var item in arr)
                if (item is JsonObject i) codes.Add(i["code"]?.GetValue<string>() ?? "");
        return new PortLedgerVerifyView(o["ok"]?.GetValue<bool>() == true,
            o["counts"]?["total"]?.GetValue<int>() ?? 0, codes, o["records_digest"]?.GetValue<string>());
    }
}
