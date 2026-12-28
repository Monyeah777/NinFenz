using System.Diagnostics;
using System.Text;
using NFStudio.CoreClient;

namespace NFStudio.App.Core;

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

    public CoreResponse ShowTemplate(string id, int? version = null)
    {
        if (string.IsNullOrWhiteSpace(id)) return Err("NF-PTM-EXIT", "production-template show requires an id", "Choose a template id from the list.", 4);
        var args = new List<string> { "show", "--id", id };
        if (version is not null) { args.Add("--version"); args.Add(version.Value.ToString()); }
        return Run(args.ToArray());
    }
}
