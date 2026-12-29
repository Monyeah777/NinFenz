using System.Diagnostics;
using System.Text;
using System.Text.Json;
using NFStudio.CoreClient;

namespace NFStudio.App.Core;

public sealed record ProductionTemplateChoice(string Id, string Name, int Version, string Status);

/// <summary>V7-01 production-template Python CLI 的只读桥（nf production-template list/show --json）。写操作不进这里，避免绕过 --confirm。</summary>
public sealed class ProductionTemplateService
{
    private readonly string _home;
    private readonly ProcessScope? _owner;
    public string Root => _home;

    public ProductionTemplateService(string? home = null, ProcessScope? owner = null)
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
            return Err("NF-E-005", "Production template CLI not found (scripts/nf.py)", "Set NF_REPO_ROOT to the repository or use a deployment with scripts/nf.py.", 4);
        var psi = new ProcessStartInfo(PythonExe())
        {
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            UseShellExecute = false,
            CreateNoWindow = true,
            StandardOutputEncoding = Encoding.UTF8,
            StandardErrorEncoding = Encoding.UTF8,
        };
        psi.ArgumentList.Add("-X"); psi.ArgumentList.Add("utf8");
        psi.ArgumentList.Add(cli); psi.ArgumentList.Add("production-template");
        foreach (var a in args) psi.ArgumentList.Add(a);
        psi.ArgumentList.Add("--root"); psi.ArgumentList.Add(_home);
        psi.ArgumentList.Add("--json");
        try
        {
            var run = ProcessRunner.Run(psi, default, TimeSpan.FromSeconds(60), _owner);
            if (run.TimedOut)
                return Err("NF-E-005", "Production template CLI timed out", "Retry; if it persists, check the local Python runtime.", 4);
            var stdout = run.StdOut.Trim();
            var stderr = run.StdErr.Trim();
            if (stdout.Length == 0)
                return Err("NF-E-005", "Production template CLI returned an empty response: " + stderr, "Check the local Python runtime and NF_REPO_ROOT.", run.ExitCode == 0 ? 4 : run.ExitCode);
            return CoreResponse.Parse(stdout);
        }
        catch (Exception ex) { return Err("NF-E-005", "production-template CLI failed: " + ex.Message, "Check the local Python runtime and NF_REPO_ROOT.", 4); }
    }

    public CoreResponse ListTemplates(string? status = null, string? name = null)
    {
        var args = new List<string> { "list" };
        if (!string.IsNullOrWhiteSpace(status)) { args.Add("--status"); args.Add(status!); }
        if (!string.IsNullOrWhiteSpace(name)) { args.Add("--name"); args.Add(name!); }
        return Run(args.ToArray());
    }

    /// <summary>显式保存：只转成 CLI --confirm 调用；成功与否由 CLI 的 nf-production-template/1 结果决定。</summary>
    public CoreResponse SaveTemplate(string fromOrderId, string name, string? templateId = null, string? by = null)
    {
        if (string.IsNullOrWhiteSpace(fromOrderId) || string.IsNullOrWhiteSpace(name))
            return Err("NF-PTM-006", "production-template save requires source order id and name", "Fill in the source order and template name, then retry.", 4);
        var args = new List<string> { "save", "--from-order", fromOrderId, "--name", name };
        if (!string.IsNullOrWhiteSpace(templateId)) { args.Add("--id"); args.Add(templateId!); }
        if (!string.IsNullOrWhiteSpace(by)) { args.Add("--by"); args.Add(by!); }
        args.Add("--confirm");
        return Run(args.ToArray());
    }

    /// <summary>显式实例化：新 inputs 以 JSON object 字符串传入，按模板 id/version 生成全新 order draft。</summary>
    public CoreResponse InstantiateTemplate(string templateId, string inputsJson, string? title = null, string? by = null)
    {
        if (string.IsNullOrWhiteSpace(templateId) || string.IsNullOrWhiteSpace(inputsJson))
            return Err("NF-PTM-010", "production-template instantiate requires template id and inputs JSON", "Choose a template and fill its required inputs, then retry.", 4);
        var args = new List<string> { "instantiate", "--id", templateId, "--inputs", inputsJson };
        if (!string.IsNullOrWhiteSpace(title)) { args.Add("--title"); args.Add(title!); }
        if (!string.IsNullOrWhiteSpace(by)) { args.Add("--by"); args.Add(by!); }
        args.Add("--confirm");
        return Run(args.ToArray());
    }

    public CoreResponse ShowTemplate(string id, int? version = null)
    {
        if (string.IsNullOrWhiteSpace(id)) return Err("NF-PTM-EXIT", "production-template show requires an id", "Choose a template id from the list.", 4);
        var args = new List<string> { "show", "--id", id };
        if (version is not null) { args.Add("--version"); args.Add(version.Value.ToString()); }
        return Run(args.ToArray());
    }
    /// <summary>A02: keep JSON DOM parsing in Core; the App receives only typed template choices.</summary>
    public static List<ProductionTemplateChoice> ReadChoices(CoreResponse response)
    {
        var choices = new List<ProductionTemplateChoice>();
        if (!response.Ok || response.Result is null) return choices;
        try
        {
            using var doc = JsonDocument.Parse(response.Result.ToJsonString());
            if (!doc.RootElement.TryGetProperty("templates", out var rows) || rows.ValueKind != JsonValueKind.Array) return choices;
            foreach (var row in rows.EnumerateArray())
            {
                var id = row.TryGetProperty("id", out var i) ? i.GetString() ?? "" : "";
                var name = row.TryGetProperty("name", out var n) ? n.GetString() ?? "" : "";
                var ver = row.TryGetProperty("version", out var v) && v.TryGetInt32(out var vv) ? vv : 0;
                var status = row.TryGetProperty("status", out var st) ? st.GetString() ?? "" : "";
                if (id.Length > 0) choices.Add(new ProductionTemplateChoice(id, name, ver, status));
            }
        }
        catch { choices.Clear(); }
        return choices;
    }

    /// <summary>A02: parse the created draft order id in Core so the App never touches JSON DOM.</summary>
    public static string InstantiatedOrderId(CoreResponse response)
    {
        if (!response.Ok || response.Result is null) return "";
        try
        {
            using var doc = JsonDocument.Parse(response.Result.ToJsonString());
            return doc.RootElement.TryGetProperty("order", out var order) && order.TryGetProperty("id", out var id) ? id.GetString() ?? "" : "";
        }
        catch { return ""; }
    }

}
