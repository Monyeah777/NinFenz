using System.Diagnostics;
using System.Text;
using System.Text.Json.Nodes;
using NFStudio.CoreClient;

namespace NFStudio.App.Core;

/// <summary>
/// V6-17 域包制作向导 Studio 控制面：薄桥接本机 nf domain-pack ... --json
/// （desktop/src/core/domain_pack_wizard.py）。与 CLI / MCP 调同一 Python 核心、同一 draft_digest；
/// 编号查重/模板生成/既有校验器实跑/原子安装/从现有包复制都只走那一个核心，不在 C# 另造规则。
/// 未找到 Python/CLI 时 fail-closed（NF-E-005 + 修复指引），不降级成第二套实现。
/// </summary>
public sealed class DomainPackWizardService
{
    private readonly string _home;
    private readonly ProcessScope? _owner;
    public string Root => _home;

    public DomainPackWizardService(string? home = null, ProcessScope? owner = null)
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

    private static string S(JsonNode? node)
    {
        if (node is null) return "";
        try { return node.GetValue<string>() ?? ""; } catch { return node.ToJsonString(); }
    }

    private CoreResponse Run(params string[] args) => Run(default, args);

    private CoreResponse Run(CancellationToken cancellationToken, params string[] args)
    {
        cancellationToken.ThrowIfCancellationRequested();
        var repo = FindRepoRoot();
        var cli = repo.Length == 0 ? "" : Path.Combine(repo, "scripts", "nf.py");
        if (cli.Length == 0 || !File.Exists(cli))
            return Err("NF-E-005", CoreUxText.Get("UxCode_CoreB_DomainPackWizard_001"),
                CoreUxText.Get("UxCode_CoreB_DomainPackWizard_002"), 4);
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
        psi.ArgumentList.Add(cli); psi.ArgumentList.Add("domain-pack");
        foreach (var a in args) psi.ArgumentList.Add(a);
        psi.ArgumentList.Add("--root"); psi.ArgumentList.Add(_home);
        psi.ArgumentList.Add("--repo"); psi.ArgumentList.Add(repo);
        psi.ArgumentList.Add("--json");
        try
        {
            var run = ProcessRunner.Run(psi, cancellationToken, TimeSpan.FromSeconds(180), _owner);
            if (run.TimedOut)
                return Err("NF-E-005", CoreUxText.Get("UxCode_CoreB_DomainPackWizard_003"), CoreUxText.Get("UxCode_CoreB_DomainPackWizard_004"), 4);
            var stdout = run.StdOut.Trim();
            var stderr = run.StdErr.Trim();
            JsonNode? node = null;
            try { node = stdout.Length > 0 ? JsonNode.Parse(stdout) : null; } catch { /* 下方统一报错 */ }
            if (node is JsonObject okObj && (okObj["schema"] is not null || okObj["kind"] is not null))
                return new CoreResponse(run.ExitCode == 0, run.ExitCode, okObj, null);
            if (node is JsonObject badObj && badObj["ok"] is { } okNode && okNode.ToJsonString() == "false")
            {
                var err = badObj["error"] as JsonObject;
                var code = S(err?["code"]);
                var exit = 1;
                try { exit = badObj["exit"]?.GetValue<int>() ?? 1; } catch { exit = 1; }
                return new CoreResponse(false, exit, null, new CoreError(
                    code.Length > 0 ? code : "NF-DPW-001", S(err?["message"]), S(err?["fix"]), exit));
            }
            var tail = (stdout + " " + stderr).Trim();
            if (tail.Length > 400) tail = tail[..400];
            return Err("NF-E-005", CoreUxText.Get("UxCode_CoreB_DomainPackWizard_005") + tail,
                CoreUxText.Get("UxCode_CoreB_DomainPackWizard_006"), 4);
        }
        catch (OperationCanceledException) when (cancellationToken.IsCancellationRequested)
        {
            throw;
        }
        catch (Exception ex)
        {
            return Err("NF-E-005", CoreUxText.Get("UxCode_CoreB_DomainPackWizard_007") + ex.Message, CoreUxText.Get("UxCode_CoreB_DomainPackWizard_008"), 4);
        }
    }

    public CoreResponse Templates() => Run("templates");
    public CoreResponse List(CancellationToken cancellationToken = default) => Run(cancellationToken, "list");
    public CoreResponse Show(string id) => Run("show", id.Trim());
    public CoreResponse Repo() => Run("repo");

    public CoreResponse Check(string domain, string category, string packId, string modulePrefix,
        string version, string license, string language, string description,
        int moduleCount, int pipelineCount, int assetCount, int sampleCount)
    {
        var a = new List<string> { "check", "--domain", domain, "--category", category, "--pack-id", packId,
            "--module-prefix", modulePrefix, "--version", version, "--license", license, "--language", language,
            "--description", description, "--module-count", moduleCount.ToString(),
            "--pipeline-count", pipelineCount.ToString(), "--asset-count", assetCount.ToString(),
            "--sample-count", sampleCount.ToString() };
        return Run(a.ToArray());
    }

    public CoreResponse New(string domain, string category, string packId, string title, string modulePrefix,
        string version, string license, string language, string description,
        int moduleCount, int pipelineCount, int assetCount, int sampleCount)
    {
        var a = new List<string> { "new", "--domain", domain, "--category", category, "--pack-id", packId,
            "--title", title, "--module-prefix", modulePrefix, "--version", version, "--license", license,
            "--language", language, "--description", description, "--module-count", moduleCount.ToString(),
            "--pipeline-count", pipelineCount.ToString(), "--asset-count", assetCount.ToString(),
            "--sample-count", sampleCount.ToString() };
        return Run(a.ToArray());
    }

    public CoreResponse Copy(string sourcePack, string packId, string category, string title,
        string version, string license, string language, string description)
    {
        var a = new List<string> { "copy", sourcePack.Trim(), "--pack-id", packId, "--category", category,
            "--title", title, "--version", version, "--license", license, "--language", language,
            "--description", description };
        return Run(a.ToArray());
    }

    public CoreResponse EditParams(string id, string title, string version, string license, string language, string description)
    {
        var a = new List<string> { "edit", id.Trim(), "--title", title, "--version", version,
            "--license", license, "--language", language, "--description", description };
        return Run(a.ToArray());
    }

    public CoreResponse EditFile(string id, string filePath, string content)
    {
        var a = new List<string> { "edit", id.Trim(), "--file", filePath.Trim(), "--content", content };
        return Run(a.ToArray());
    }

    public CoreResponse Validate(string id) => Run("validate", id.Trim());
    // SR-06：--confirm 由页面确认控件驱动，service 不再写死。
    public CoreResponse Install(string id, bool confirmed = false) => confirmed
        ? Run("install", id.Trim(), "--confirm")
        : Err("NF-E-CONSENT", CoreUxText.Get("UxCode_CoreB_DomainPackWizard_009"), CoreUxText.Get("UxCode_CoreB_DomainPackWizard_010"), 2);
}
