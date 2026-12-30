using System.Text.Json.Nodes;
using NFStudio.CoreClient;

namespace NFStudio.App.Core;

public sealed record PortGraphUiList(string Header, IReadOnlyList<string> Ids, IReadOnlyList<string> Items);

/// <summary>File/JSON handling for the Port Graph page; keeps System.Text.Json out of the App project.</summary>
public sealed class PortGraphUiActions
{
    private readonly PortGraphService _service;
    private readonly PortGraphPageViewModel _vm;

    public PortGraphUiActions(PortGraphService service)
    {
        _service = service;
        _vm = new PortGraphPageViewModel(service);
    }

    public string Root => _service.Root;
    private static string B(bool value) => value ? "true" : "false";

    public string RefreshStatus()
    {
        var verify = _vm.LedgerVerify();
        var listed = _vm.LedgerList("accepted", routeEligible: true);
        var lines = new List<string>();
        if (verify.Value is { } v)
            lines.Add("ledger: ok=" + B(v.Ok) + " total=" + v.Total + " issues=" + v.IssueCodes.Count + " digest=" + (v.RecordsDigest ?? "-"));
        else if (!verify.Response.Ok)
            lines.Add("ledger verify failed: " + (verify.Response.Error?.Message ?? "unknown"));
        if (listed.Value is { } l)
            lines.Add("routeable accepted assets: " + l.Count);
        else if (!listed.Response.Ok)
            lines.Add("asset list failed: " + (listed.Response.Error?.Message ?? "unknown"));
        return string.Join("\n", lines);
    }

    public PortGraphUiList Candidates() => StatusList("candidate", "candidates");

    public PortGraphUiList Assets(string status) => StatusList(string.IsNullOrWhiteSpace(status) ? "accepted" : status, "assets");

    private PortGraphUiList StatusList(string status, string label)
    {
        var listed = _vm.LedgerList(status);
        if (listed.Value is not { } l)
            return new PortGraphUiList(label + " (" + status + ") failed: " + (listed.Response.Error?.Message ?? "unknown"),
                new List<string>(), new List<string>());
        var ids = new List<string>();
        var items = new List<string>();
        foreach (var record in l.Records)
        {
            ids.Add(record.Id);
            items.Add(record.Id + " · " + record.Status + " · " + record.Digest[..Math.Min(12, record.Digest.Length)]);
        }
        return new PortGraphUiList(label + " (" + status + "): " + l.Count, ids, items);
    }

    public string OrderPlan(string id)
    {
        if (string.IsNullOrWhiteSpace(id) || id.IndexOfAny(Path.GetInvalidFileNameChars()) >= 0 || id.Contains('\\') || id.Contains(".."))
            return "invalid order id";
        var path = Path.Combine(Root, "orders", id + ".json");
        if (!File.Exists(path)) return "order file missing: " + path;
        try
        {
            if (JsonNode.Parse(File.ReadAllText(path)) is not JsonObject order) return "order file is not a JSON object";
            var result = _vm.OrderPlan(new JsonObject { ["order"] = order, ["root"] = Root });
            if (result.Value is { } plan)
                return "order route: routable=" + B(plan.Routable) + " legacy=" + B(plan.Legacy) + " plans=" + plan.Plans + " digest=" + (plan.PlanDigest ?? "-");
            return "order route failed: " + (result.Response.Error?.Message ?? "unknown");
        }
        catch (Exception ex) { return "order parse failed: " + ex.Message; }
    }

    public string TemplatePlan(string path)
    {
        if (path.Length == 0) return "template path is required";
        if (!File.Exists(path)) return "template file missing";
        try
        {
            if (JsonNode.Parse(File.ReadAllText(path)) is not JsonObject template) return "template file is not a JSON object";
            var result = _vm.TemplatePlan(new JsonObject { ["template"] = template, ["root"] = Root });
            if (result.Value is { } plan)
                return "template route: routable=" + B(plan.Routable) + " legacy=" + B(plan.Legacy) + " plans=" + plan.Plans + " digest=" + (plan.PlanDigest ?? "-");
            return "template route failed: " + (result.Response.Error?.Message ?? "unknown");
        }
        catch (Exception ex) { return "template parse failed: " + ex.Message; }
    }

    public string Route(string contract, string availableRaw, bool allowWrite)
    {
        if (contract.Length == 0) return "contract is required";
        var requirement = new JsonObject { ["contract"] = contract };
        if (availableRaw.Length > 0)
        {
            var available = new JsonArray();
            foreach (var item in availableRaw.Split(','))
            {
                var trimmed = item.Trim();
                if (trimmed.Length > 0) available.Add(trimmed);
            }
            if (available.Count > 0) requirement["available"] = available;
        }
        if (allowWrite) requirement["allow_write"] = true;
        var result = _vm.Route(new JsonObject { ["requirements"] = new JsonArray { requirement }, ["root"] = Root });
        if (result.Value is not { } route)
            return "contract route failed: " + (result.Response.Error?.Message ?? "unknown");
        var reqs = (result.Response.Result as JsonObject)?["requirements"] as JsonArray;
        var chosen = ((reqs?.FirstOrDefault() as JsonObject)?["chosen"] as JsonObject)?["provider_id"]?.ToString() ?? "-";
        return "contract route: routable=" + B(route.Routable) + " requirements=" + route.Requirements + " chosen=" + chosen + " digest=" + (route.PlanDigest ?? "-");
    }

    private static (JsonObject? Plan, JsonObject? Requests, string? Error) LoadPlanRequests(string planPath, string requestsPath)
    {
        if (planPath.Length == 0 || requestsPath.Length == 0) return (null, null, "plan and requests paths are required");
        if (!File.Exists(planPath) || !File.Exists(requestsPath)) return (null, null, "plan or requests file missing");
        try
        {
            var plan = JsonNode.Parse(File.ReadAllText(planPath)) as JsonObject;
            var requests = JsonNode.Parse(File.ReadAllText(requestsPath)) as JsonObject;
            if (plan is null || requests is null) return (null, null, "plan/requests must be JSON objects");
            return (plan, requests, null);
        }
        catch (Exception ex) { return (null, null, "plan/requests parse failed: " + ex.Message); }
    }

    private static string ExecText(CoreResponse result, string label)
    {
        if (result.Ok && result.Result is JsonObject ok)
        {
            var okBool = (ok["ok"] as JsonValue)?.GetValue<bool>() ?? false;
            var executed = (ok["executed"] as JsonValue)?.GetValue<int>() ?? 0;
            var stoppedNode = ok["stopped_at"];
            var stopped = stoppedNode is null ? "-" : stoppedNode.ToString();
            if (string.IsNullOrEmpty(stopped)) stopped = "-";
            return label + ": ok=" + B(okBool) + " executed=" + executed + " stopped_at=" + stopped;
        }
        return label + " failed: " + (result.Error?.Message ?? "unknown");
    }

    public string WritePlan(string bucket, string planPath, string requestsPath, bool confirmed)
    {
        if (!confirmed) return "write plan requires the confirm checkbox";
        var (plan, requests, error) = LoadPlanRequests(planPath, requestsPath);
        if (error is not null) return error;
        var req = new JsonObject { ["plan"] = plan!, ["requests"] = requests! };
        var result = bucket switch
        {
            "run" => _service.PortRun(req, confirm: true),
            "export" => _service.PortExport(req, confirm: true),
            "audit" => _service.PortAudit(req, confirm: true),
            "pack" => _service.PortPack(req, confirm: true),
            "import" => _service.PortImport(req, confirm: true),
            "evidence" => _service.PortEvidence(req, confirm: true),
            "ccos" => _service.PortCcos(req, confirm: true),
            "trust" => _service.PortTrust(req, confirm: true),
            "edit" => _service.PortInvoke(req, confirm: true),
            _ => null,
        };
        return result is null ? CoreUxText.Get("UxCode_PortGraph_InvalidAction") : ExecText(result, "write plan");
    }

    public string ReadPlan(string planPath, string requestsPath)
    {
        var (plan, requests, error) = LoadPlanRequests(planPath, requestsPath);
        if (error is not null) return error;
        var result = _service.PlanCall(new JsonObject { ["plan"] = plan!, ["requests"] = requests! });
        return ExecText(result, "read plan");
    }

    public string StalePlan(string planPath)
    {
        if (planPath.Length == 0) return "plan path is required";
        if (!File.Exists(planPath)) return "plan file missing";
        try
        {
            if (JsonNode.Parse(File.ReadAllText(planPath)) is not JsonObject plan) return "plan file is not a JSON object";
            var result = _service.PlanStale(new JsonObject { ["previous"] = plan, ["root"] = Root });
            if (result.Result is JsonObject ok)
            {
                var stale = (ok["stale"] as JsonValue)?.GetValue<bool>() ?? false;
                var branches = (ok["stale_branches"] as JsonArray)?.Count ?? 0;
                return "plan stale check: stale=" + B(stale) + " stale_branches=" + branches + " current_digest=" + (ok["current_plan_digest"]?.ToString() ?? "-");
            }
            return "plan stale check failed: " + (result.Error?.Message ?? "unknown");
        }
        catch (Exception ex) { return "plan parse failed: " + ex.Message; }
    }

    public string Lifecycle(string action, string id, string reviewer, string note, bool confirmed)
    {
        if (!confirmed) return "lifecycle write requires the confirm checkbox";
        if (id.Length == 0) return "asset id is required";
        if (reviewer.Length == 0) return "reviewer is required";
        if (action.Length == 0) return "lifecycle action is required";
        var at = DateTime.UtcNow.ToString("yyyy-MM-ddTHH:mm:ss") + "Z";
        var result = action switch
        {
            "promote" => _service.LedgerPromote(id, reviewer, at, note, confirm: true),
            "deprecate" => _service.LedgerDeprecate(id, reviewer, at, note, null, confirm: true),
            "mark-stale" => _service.LedgerMarkStale(id, reviewer, at, note, confirm: true),
            "refresh" => _service.LedgerRefresh(id, reviewer, at, note, confirm: true),
            _ => null,
        };
        if (result is null) return CoreUxText.Get("UxCode_PortGraph_InvalidAction");
        return result.Ok ? "lifecycle done: " + action + " " + id
            : "lifecycle failed: " + (result.Error?.Message ?? "unknown");
    }

    public string ImportLegacy(string source, string rootPath, bool confirmed)
    {
        if (!confirmed) return "legacy import requires the confirm checkbox";
        if (source.Length == 0) return "legacy source is required";
        if (rootPath.Length == 0) return "legacy root directory is required";
        if (!Directory.Exists(rootPath)) return "legacy directory missing: " + rootPath;
        var at = DateTime.UtcNow.ToString("yyyy-MM-ddTHH:mm:ss") + "Z";
        var result = _service.LedgerImport(source, rootPath, at, confirm: true);
        if (result.Ok && result.Result is JsonObject obj)
        {
            var imported = (obj["imported"] as JsonArray)?.Count ?? 0;
            var skipped = (obj["skipped"] as JsonArray)?.Count ?? 0;
            var invalid = (obj["invalid"] as JsonArray)?.Count ?? 0;
            return "import done: source=" + source + " imported=" + imported + " skipped=" + skipped + " invalid=" + invalid;
        }
        return "import failed: " + (result.Error?.Message ?? "unknown");
    }

    public string Reenter(string provenancePath, string contentLenRaw, string contract, bool confirmed)
    {
        if (!confirmed) return "reentry write requires the confirm checkbox";
        if (provenancePath.Length == 0 || contract.Length == 0) return "provenance path and contract are required";
        if (!File.Exists(provenancePath)) return "provenance file missing";
        if (!long.TryParse(contentLenRaw, out var contentLen) || contentLen < 0) return "content bytes must be a non-negative integer";
        try
        {
            if (JsonNode.Parse(File.ReadAllText(provenancePath)) is not JsonObject provenance) return "provenance file is not a JSON object";
            var at = DateTime.UtcNow.ToString("yyyy-MM-ddTHH:mm:ss") + "Z";
            var result = _service.LedgerReenter(provenance, contentLen, contract, at, confirm: true);
            if (result.Ok && result.Result is JsonObject obj)
                return "reenter done: id=" + (obj["id"]?.ToString() ?? "-") + " status=" + (obj["status"]?.ToString() ?? "-");
            return "reenter failed: " + (result.Error?.Message ?? "unknown");
        }
        catch (Exception ex) { return "provenance parse failed: " + ex.Message; }
    }

    public string BatchPlan(string batchPath, string ordersDir)
    {
        if (batchPath.Length == 0 || ordersDir.Length == 0) return "batch file and orders directory are required";
        if (!File.Exists(batchPath)) return "batch file missing";
        if (!Directory.Exists(ordersDir)) return "orders directory missing";
        try
        {
            if (JsonNode.Parse(File.ReadAllText(batchPath)) is not JsonObject batch) return "batch file is not a JSON object";
            var orders = new JsonArray();
            foreach (var file in Directory.GetFiles(ordersDir, "*.json").OrderBy(f => f, StringComparer.Ordinal))
            {
                if (JsonNode.Parse(File.ReadAllText(file)) is JsonObject order) orders.Add(order);
            }
            var result = _vm.OrderBatchPlan(new JsonObject { ["batch"] = batch, ["orders"] = orders, ["root"] = Root });
            if (result.Value is not { } plan) return "batch route failed: " + (result.Response.Error?.Message ?? "unknown");
            var raw = result.Response.Result as JsonObject;
            var summary = raw?["summary"] as JsonObject;
            var planned = (summary?["planned"] as JsonValue)?.GetValue<int>() ?? 0;
            var legacyOrders = (raw?["legacy_orders"] as JsonValue)?.GetValue<int>() ?? 0;
            return "batch route: routable=" + B(plan.Routable) + " planned=" + planned + " legacy_orders=" + legacyOrders
                + " orders=" + orders.Count + " digest=" + (plan.PlanDigest ?? "-");
        }
        catch (Exception ex) { return "batch parse failed: " + ex.Message; }
    }

    public string ClosurePlan(string goal, string seedsRaw, bool allowWrite)
    {
        if (goal.Length == 0) return "goal contract is required";
        var seeds = new JsonArray();
        foreach (var item in seedsRaw.Split(','))
        {
            var trimmed = item.Trim();
            if (trimmed.Length > 0) seeds.Add(trimmed);
        }
        var request = new JsonObject { ["goal"] = goal, ["seeds"] = seeds, ["root"] = Root };
        if (allowWrite) request["allow_write"] = true;
        var result = _vm.Plan(request);
        if (result.Value is not { } plan) return "closure plan failed: " + (result.Response.Error?.Message ?? "unknown");
        return "closure plan: reachable=" + B(plan.Reachable) + " steps=" + plan.Steps + " missing=" + plan.Missing + " digest=" + (plan.PlanDigest ?? "-");
    }

    public string GraphCheck(string graphPath)
    {
        if (graphPath.Length == 0) return "graph path is required";
        if (!File.Exists(graphPath)) return "graph file missing";
        try
        {
            if (JsonNode.Parse(File.ReadAllText(graphPath)) is not JsonObject graph) return "graph file is not a JSON object";
            var result = _vm.GraphCheck(new JsonObject { ["graph"] = graph, ["root"] = Root });
            if (result.Value is not { } check) return "graph check failed: " + (result.Response.Error?.Message ?? "unknown");
            return "graph check: typed=" + B(check.Typed) + " routable=" + B(check.Routable) + " bindings=" + check.Bindings + " edges=" + check.Edges + " issues=" + check.Issues + " digest=" + (check.PlanDigest ?? "-");
        }
        catch (Exception ex) { return "graph parse failed: " + ex.Message; }
    }

    public string StaleDiff(string previousPath, string currentPath)
    {
        if (previousPath.Length == 0 || currentPath.Length == 0) return "previous and current graph-check paths are required";
        if (!File.Exists(previousPath) || !File.Exists(currentPath)) return "graph-check file missing";
        try
        {
            if (JsonNode.Parse(File.ReadAllText(previousPath)) is not JsonObject previous) return "previous graph-check is not a JSON object";
            if (JsonNode.Parse(File.ReadAllText(currentPath)) is not JsonObject current) return "current graph-check is not a JSON object";
            var result = _vm.StaleDiff(new JsonObject { ["previous"] = previous, ["current"] = current });
            if (result.Value is not { } diff) return "stale diff failed: " + (result.Response.Error?.Message ?? "unknown");
            var nodes = diff.Stale.Count == 0 ? "-" : string.Join(",", diff.Stale);
            return "stale diff: stale=" + B(diff.Stale.Count > 0) + " count=" + diff.Stale.Count + " nodes=" + nodes + " current_digest=" + (diff.CurrentPlanDigest ?? "-");
        }
        catch (Exception ex) { return "graph-check parse failed: " + ex.Message; }
    }

    public string WatchStatus(string stateDir)
    {
        if (stateDir.Length == 0) return "watch state directory is required";
        var path = Path.Combine(stateDir, "state.json");
        if (!File.Exists(path)) return "watch state file missing";
        try
        {
            if (JsonNode.Parse(File.ReadAllText(path)) is not JsonObject state) return "watch state is not a JSON object";
            if (state["schema"]?.ToString() != "nf-port-plan-watch/1") return "watch state schema is not nf-port-plan-watch/1";
            var status = state["status"]?.ToString() ?? "-";
            var pid = state["pid"]?.ToString() ?? "-";
            var alive = false;
            if (int.TryParse(pid, out var pidNumber) && pidNumber > 0)
            {
                try
                {
                    using var proc = System.Diagnostics.Process.GetProcessById(pidNumber);
                    alive = !proc.HasExited;
                }
                catch (Exception) { alive = false; }
            }
            var effective = (status == "starting" || status == "running") && !alive ? "dead" : status;
            var cycles = (state["cycles_completed"] as JsonValue)?.GetValue<int>() ?? 0;
            var total = (state["cycles"] as JsonValue)?.GetValue<int>() ?? 0;
            var line = "watch: status=" + status + " pid=" + pid + " alive=" + B(alive) + " effective=" + effective + " cycles=" + cycles + "/" + (total > 0 ? total.ToString() : "until-stopped");
            if (state["last"] is JsonObject last)
            {
                line += " stale=" + ((last["stale"] as JsonValue)?.GetValue<int>() ?? 0) + " fresh=" + ((last["fresh"] as JsonValue)?.GetValue<int>() ?? 0);
                if (last["exec"] is JsonObject exec)
                    line += " exec_ok=" + ((exec["ok"] as JsonValue)?.GetValue<int>() ?? 0) + " exec_failed=" + ((exec["failed"] as JsonValue)?.GetValue<int>() ?? 0);
            }
            if (state["error"] is JsonValue err && err.TryGetValue<string>(out var message) && message.Length > 0) line += " error=" + message;
            return line;
        }
        catch (Exception ex) { return "watch state parse failed: " + ex.Message; }
    }

    public string Review(string? candidateId, string decision, string reviewer, bool confirmed)
    {
        if (candidateId is null || candidateId.Length == 0) return "select a candidate asset first";
        if (!confirmed) return "write requires the confirm checkbox";
        if (decision is not ("accept" or "reject")) return CoreUxText.Get("UxCode_PortGraph_InvalidAction");
        if (reviewer.Length == 0) return "reviewer is required";
        var at = DateTime.UtcNow.ToString("yyyy-MM-ddTHH:mm:ss") + "Z";
        var result = _service.LedgerReview(candidateId, decision, reviewer, at, "studio review", confirm: true);
        return result.Ok ? "review done: " + decision + " " + candidateId
            : "review failed: " + (result.Error?.Message ?? "unknown");
    }
}
