using System.Diagnostics;
using System.Text;
using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core;

public sealed record OrderBatchSummary(string Id, int Total, int Succeeded, int Failed, int Queued, string CreatedAt);

public sealed record OrderBatchPlanIssue(int Row, string Code, string Message, string Fix);

public sealed record OrderBatchPlanSummary(bool Valid, int Total, int ValidRows, int InvalidRows, IReadOnlyList<OrderBatchPlanIssue> Issues);

public sealed record OrderBatchRunSummary(string BatchId, int Total, int Succeeded, int Failed, int Queued);

public sealed record OrderBatchFailedRow(int Row, string Code, string Message);

public sealed record OrderBatchDetailSummary(string BatchId, int Total, int Succeeded, int Failed, int Queued, IReadOnlyList<OrderBatchFailedRow> FailedRows);

/// <summary>p28 read-only bridge for nf order-batch list/show. Run/retry stay on the CLI confirm path.</summary>
public sealed class OrderBatchService
{
    private readonly string _home;
    private readonly ProcessScope? _owner;
    public string Root => _home;

    public OrderBatchService(string? home = null, ProcessScope? owner = null)
    {
        _home = home ?? HomePaths.DataHome();
        _owner = owner;
    }

    private static CoreResponse Err(string code, string message, string fix, int exit = 1) =>
        new(false, exit, null, new CoreError(code, message, fix, exit));

    private static string FindRepoRoot()
    {
        var env = Environment.GetEnvironmentVariable("NF_REPO_ROOT");
        if (!string.IsNullOrWhiteSpace(env) && File.Exists(Path.Combine(env, "scripts", "nf.py"))) return env!;
        foreach (var start in new[] { AppContext.BaseDirectory, Environment.CurrentDirectory })
        {
            var d = new DirectoryInfo(start);
            while (d is not null)
            {
                if (File.Exists(Path.Combine(d.FullName, "scripts", "nf.py"))) return d.FullName;
                d = d.Parent;
            }
        }
        return "";
    }

    private static string PythonExe()
    {
        var env = Environment.GetEnvironmentVariable("NF_PYTHON");
        return string.IsNullOrWhiteSpace(env) ? "python" : env!;
    }

    private CoreResponse Run(params string[] args)
    {
        var repo = FindRepoRoot();
        var cli = repo.Length == 0 ? "" : Path.Combine(repo, "scripts", "nf.py");
        if (cli.Length == 0 || !File.Exists(cli))
            return Err("NF-E-005", "Order batch CLI not found (scripts/nf.py)", "Set NF_REPO_ROOT to the repository or use a deployment with scripts/nf.py.", 4);
        var psi = new ProcessStartInfo(PythonExe())
        {
            RedirectStandardOutput = true, RedirectStandardError = true, UseShellExecute = false, CreateNoWindow = true,
            StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8,
        };
        psi.ArgumentList.Add("-X"); psi.ArgumentList.Add("utf8");
        psi.ArgumentList.Add(cli); psi.ArgumentList.Add("order-batch");
        foreach (var a in args) psi.ArgumentList.Add(a);
        psi.ArgumentList.Add("--root"); psi.ArgumentList.Add(_home);
        psi.ArgumentList.Add("--json");
        try
        {
            var run = ProcessRunner.Run(psi, default, TimeSpan.FromSeconds(60), _owner);
            if (run.TimedOut) return Err("NF-E-005", "Order batch CLI timed out", "Retry; if it persists, check the local Python runtime.", 4);
            var stdout = run.StdOut.Trim();
            var stderr = run.StdErr.Trim();
            if (stdout.Length == 0)
                return Err("NF-E-005", "Order batch CLI returned an empty response: " + stderr, "Check the local Python runtime and NF_REPO_ROOT.", run.ExitCode == 0 ? 4 : run.ExitCode);
            return CoreResponse.Parse(stdout);
        }
        catch (Exception ex) { return Err("NF-E-005", "order-batch CLI failed: " + ex.Message, "Check the local Python runtime and NF_REPO_ROOT.", 4); }
    }

    public CoreResponse ListBatches() => Run("list");

    /// <summary>Read-only bulk preflight. No orders or batch files are written; invalid rows still return a report.</summary>
    public CoreResponse PlanBatch(string templateId, string source, string mappingJson, int? version = null, string? schemaJson = null, string? keyColumn = null, string? paramsJson = null, string? format = null)
    {
        if (string.IsNullOrWhiteSpace(templateId) || string.IsNullOrWhiteSpace(source) || string.IsNullOrWhiteSpace(mappingJson))
            return Err("NF-OBD-004", "order-batch plan requires template id, source and mapping", "Fill in the template, source table and column-to-slot mapping, then retry.", 4);
        var args = new List<string> { "plan", "--template", templateId, "--source", source, "--mapping", mappingJson };
        if (version is not null) { args.Add("--version"); args.Add(version.Value.ToString()); }
        if (!string.IsNullOrWhiteSpace(schemaJson)) { args.Add("--schema"); args.Add(schemaJson!); }
        if (!string.IsNullOrWhiteSpace(keyColumn)) { args.Add("--key-column"); args.Add(keyColumn!); }
        if (!string.IsNullOrWhiteSpace(paramsJson)) { args.Add("--params"); args.Add(paramsJson!); }
        if (!string.IsNullOrWhiteSpace(format)) { args.Add("--format"); args.Add(format!); }
        return Run(args.ToArray());
    }

    /// <summary>A02: parse the plan report summary in Core for the App read-only preflight status.</summary>
    public static OrderBatchPlanSummary? ReadPlan(CoreResponse response)
    {
        if (response.Result is null) return null;
        try
        {
            using var doc = JsonDocument.Parse(response.Result.ToJsonString());
            if (doc.RootElement.TryGetProperty("schema", out var sch) && sch.GetString() != "nf-order-batch-plan/1") return null;
            if (!doc.RootElement.TryGetProperty("summary", out var sum) || sum.ValueKind != JsonValueKind.Object) return null;
            var valid = doc.RootElement.TryGetProperty("valid", out var v) && v.ValueKind == JsonValueKind.True;
            int total = 0, validRows = 0, invalidRows = 0;
            if (sum.TryGetProperty("total", out var x) && x.TryGetInt32(out var n)) total = n;
            if (sum.TryGetProperty("valid", out x) && x.TryGetInt32(out n)) validRows = n;
            if (sum.TryGetProperty("invalid", out x) && x.TryGetInt32(out n)) invalidRows = n;
            var issues = new List<OrderBatchPlanIssue>();
            if (doc.RootElement.TryGetProperty("rows", out var rowItems) && rowItems.ValueKind == JsonValueKind.Array)
                foreach (var rowItem in rowItems.EnumerateArray())
                {
                    var rn = rowItem.TryGetProperty("row", out var rr) && rr.TryGetInt32(out var ri) ? ri : 0;
                    if (!rowItem.TryGetProperty("issues", out var issueItems) || issueItems.ValueKind != JsonValueKind.Array) continue;
                    foreach (var issue in issueItems.EnumerateArray())
                    {
                        if (!issue.TryGetProperty("code", out var c) || !issue.TryGetProperty("message", out var m)) continue;
                        if (rn > 0)
                        {
                            var fix = issue.TryGetProperty("fix", out var f) ? f.GetString() ?? "" : "";
                            issues.Add(new OrderBatchPlanIssue(rn, c.GetString() ?? "", m.GetString() ?? "", fix));
                        }
                    }
                }
            return new OrderBatchPlanSummary(valid, total, validRows, invalidRows, issues);
        }
        catch { return null; }
    }

    /// <summary>Explicit write: creates one independent order draft per valid row. Always passes the CLI --confirm flag.</summary>
    public CoreResponse RunBatch(string templateId, string source, string mappingJson, int? version = null, string? schemaJson = null, string? keyColumn = null, string? paramsJson = null, string? format = null, string? batchId = null, string? by = null, string? at = null)
    {
        if (string.IsNullOrWhiteSpace(templateId) || string.IsNullOrWhiteSpace(source) || string.IsNullOrWhiteSpace(mappingJson))
            return Err("NF-OBD-004", "order-batch run requires template id, source and mapping", "Fill in the template, source table and column-to-slot mapping, then confirm.", 4);
        var args = new List<string> { "run", "--template", templateId, "--source", source, "--mapping", mappingJson };
        if (version is not null) { args.Add("--version"); args.Add(version.Value.ToString()); }
        if (!string.IsNullOrWhiteSpace(schemaJson)) { args.Add("--schema"); args.Add(schemaJson!); }
        if (!string.IsNullOrWhiteSpace(keyColumn)) { args.Add("--key-column"); args.Add(keyColumn!); }
        if (!string.IsNullOrWhiteSpace(paramsJson)) { args.Add("--params"); args.Add(paramsJson!); }
        if (!string.IsNullOrWhiteSpace(format)) { args.Add("--format"); args.Add(format!); }
        if (!string.IsNullOrWhiteSpace(batchId)) { args.Add("--id"); args.Add(batchId!); }
        if (!string.IsNullOrWhiteSpace(by)) { args.Add("--by"); args.Add(by!); }
        if (!string.IsNullOrWhiteSpace(at)) { args.Add("--at"); args.Add(at!); }
        args.Add("--confirm");
        return Run(args.ToArray());
    }

    /// <summary>Explicit retry of one failed row (1-based). Always passes the CLI --confirm flag.</summary>
    public CoreResponse RetryBatch(string batchId, int row, string? source = null, string? by = null, string? at = null)
    {
        if (string.IsNullOrWhiteSpace(batchId) || row < 1) return Err("NF-OBD-009", "order-batch retry requires a batch id and a 1-based failed row", "Choose a failed row from the batch detail, then retry.", 4);
        var args = new List<string> { "retry", "--id", batchId, "--row", row.ToString() };
        if (!string.IsNullOrWhiteSpace(source)) { args.Add("--source"); args.Add(source!); }
        if (!string.IsNullOrWhiteSpace(by)) { args.Add("--by"); args.Add(by!); }
        if (!string.IsNullOrWhiteSpace(at)) { args.Add("--at"); args.Add(at!); }
        args.Add("--confirm");
        return Run(args.ToArray());
    }

    /// <summary>A02: parse batch detail summary/failed rows in Core for the read-only show dialog.</summary>
    public static OrderBatchDetailSummary? ReadDetail(CoreResponse response)
    {
        if (response.Result is null) return null;
        try
        {
            using var doc = JsonDocument.Parse(response.Result.ToJsonString());
            var root = doc.RootElement;
            if (!root.TryGetProperty("batch_id", out var idNode) || !root.TryGetProperty("summary", out var sum) || sum.ValueKind != JsonValueKind.Object) return null;
            var id = idNode.GetString() ?? ""; if (id.Length == 0) return null;
            int total = 0, succeeded = 0, failed = 0, queued = 0;
            if (sum.TryGetProperty("total", out var x) && x.TryGetInt32(out var n)) total = n;
            if (sum.TryGetProperty("succeeded", out x) && x.TryGetInt32(out n)) succeeded = n;
            if (sum.TryGetProperty("failed", out x) && x.TryGetInt32(out n)) failed = n;
            if (sum.TryGetProperty("queued", out x) && x.TryGetInt32(out n)) queued = n;
            var failedRows = new List<OrderBatchFailedRow>();
            if (root.TryGetProperty("batch", out var batch) && batch.TryGetProperty("rows", out var rows) && rows.ValueKind == JsonValueKind.Array)
                foreach (var row in rows.EnumerateArray())
                {
                    if (!row.TryGetProperty("status", out var st) || st.GetString() != "failed") continue;
                    var rn = row.TryGetProperty("row", out var re) && re.TryGetInt32(out var ri) ? ri : 0;
                    var code = ""; var message = "";
                    if (row.TryGetProperty("error", out var err) && err.ValueKind == JsonValueKind.Object)
                    {
                        if (err.TryGetProperty("code", out var ec)) code = ec.GetString() ?? "";
                        if (err.TryGetProperty("message", out var em)) message = em.GetString() ?? "";
                    }
                    if (rn > 0) failedRows.Add(new OrderBatchFailedRow(rn, code, message));
                }
            return new OrderBatchDetailSummary(id, total, succeeded, failed, queued, failedRows);
        }
        catch { return null; }
    }

    /// <summary>A02: parse run/retry batch summary in Core; failed rows may still have a persisted summary.</summary>
    public static OrderBatchRunSummary? ReadRunSummary(CoreResponse response)
    {
        if (response.Result is null) return null;
        try
        {
            using var doc = JsonDocument.Parse(response.Result.ToJsonString());
            if (!doc.RootElement.TryGetProperty("batch_id", out var idNode) || !doc.RootElement.TryGetProperty("summary", out var sum) || sum.ValueKind != JsonValueKind.Object) return null;
            var id = idNode.GetString() ?? ""; if (id.Length == 0) return null;
            int total = 0, succeeded = 0, failed = 0, queued = 0;
            if (sum.TryGetProperty("total", out var x) && x.TryGetInt32(out var n)) total = n;
            if (sum.TryGetProperty("succeeded", out x) && x.TryGetInt32(out n)) succeeded = n;
            if (sum.TryGetProperty("failed", out x) && x.TryGetInt32(out n)) failed = n;
            if (sum.TryGetProperty("queued", out x) && x.TryGetInt32(out n)) queued = n;
            return new OrderBatchRunSummary(id, total, succeeded, failed, queued);
        }
        catch { return null; }
    }

    /// <summary>Read-only order-batch show; no run/retry without CLI --confirm.</summary>
    public CoreResponse ShowBatch(string id)
    {
        if (string.IsNullOrWhiteSpace(id)) return Err("NF-OBD-009", "order-batch show requires an id", "Choose a batch id from the list.", 4);
        return Run("show", "--id", id);
    }

    /// <summary>A02: parse batch summary rows in Core so the App never handles JSON DOM.</summary>
    public static List<OrderBatchSummary> ReadSummaries(CoreResponse response)
    {
        var rows = new List<OrderBatchSummary>();
        if (!response.Ok || response.Result is null) return rows;
        try
        {
            using var doc = JsonDocument.Parse(response.Result.ToJsonString());
            if (!doc.RootElement.TryGetProperty("batches", out var items) || items.ValueKind != JsonValueKind.Array) return rows;
            foreach (var item in items.EnumerateArray())
            {
                var id = item.TryGetProperty("id", out var i) ? i.GetString() ?? "" : "";
                var created = item.TryGetProperty("created_at", out var c) ? c.GetString() ?? "" : "";
                var total = 0; var succeeded = 0; var failed = 0; var queued = 0;
                if (item.TryGetProperty("summary", out var s) && s.ValueKind == JsonValueKind.Object)
                {
                    if (s.TryGetProperty("total", out var x) && x.TryGetInt32(out var n)) total = n;
                    if (s.TryGetProperty("succeeded", out x) && x.TryGetInt32(out n)) succeeded = n;
                    if (s.TryGetProperty("failed", out x) && x.TryGetInt32(out n)) failed = n;
                    if (s.TryGetProperty("queued", out x) && x.TryGetInt32(out n)) queued = n;
                }
                if (id.Length > 0) rows.Add(new OrderBatchSummary(id, total, succeeded, failed, queued, created));
            }
        }
        catch { rows.Clear(); }
        return rows;
    }
}
