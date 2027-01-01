using System.Diagnostics;
using System.Text;
using System.Text.Json.Nodes;
using NFStudio.CoreClient;

namespace NFStudio.App.Core;

/// <summary>
/// V6-14 组合工作台 Studio 控制面：薄桥接本机 `nf combine workbench ... --json`（desktop/src/core/combo_workbench.py）。
/// 与 CLI/MCP 调同一 Python 核心（同一 selection_digest/combo_digest、同一 pack_combo.combine 证书）；
/// 写操作（新建/保存/物化/建单）由页面显式按钮触发并带 --confirm，与 CLI 的 --confirm / MCP 的 consent 同义。
/// 未在部署包内找到 Python/CLI 时 fail-closed（返回 NF-E-005 并给修复指引），不降级成第二套实现。
/// </summary>
public sealed class ComboWorkbenchService
{
    private readonly string _home;
    private readonly ProcessScope? _owner;
    public string Root => _home;

    public ComboWorkbenchService(string? home = null, ProcessScope? owner = null)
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

    private static bool B(JsonNode? node) => node is not null && node.GetValue<bool>();

    private static string Csv(IEnumerable<string>? values) =>
        string.Join(",", (values ?? Array.Empty<string>()).Select(x => (x ?? "").Trim()).Where(x => x.Length > 0));

    private CoreResponse Run(params string[] args) => Run(default, args);

    private static string ExitMsg(int exitCode, string stdout, string stderr)
    {
        var outTail = stdout.Length > 200 ? stdout[..200] : stdout;
        var errTail = stderr.Length > 200 ? stderr[..200] : stderr;
        var msg = CoreUxText.Get("UxCode_CoreA_Combo_005") + exitCode + CoreUxText.Get("UxCode_CoreA_Combo_006") + outTail;
        return errTail.Length > 0 ? msg + " stderr: " + errTail : msg;
    }

    private CoreResponse Run(CancellationToken cancellationToken, params string[] args)
    {
        cancellationToken.ThrowIfCancellationRequested();
        var repo = FindRepoRoot();
        var cli = repo.Length == 0 ? "" : Path.Combine(repo, "scripts", "nf.py");
        if (cli.Length == 0 || !File.Exists(cli))
            return Err("NF-E-005", CoreUxText.Get("UxCode_CoreA_Combo_001"),
                CoreUxText.Get("UxCode_CoreA_Combo_002"), 4);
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
        psi.ArgumentList.Add(cli); psi.ArgumentList.Add("combine"); psi.ArgumentList.Add("workbench");
        foreach (var a in args) psi.ArgumentList.Add(a);
        psi.ArgumentList.Add("--root"); psi.ArgumentList.Add(_home);
        psi.ArgumentList.Add("--json");
        try
        {
            var run = ProcessRunner.Run(psi, cancellationToken, TimeSpan.FromSeconds(180), _owner);
            if (run.TimedOut)
                return Err("NF-E-005", CoreUxText.Get("UxCode_CoreA_Combo_003"), CoreUxText.Get("UxCode_CoreA_Combo_004"), 4);
            var stdout = run.StdOut.Trim();
            var stderr = run.StdErr.Trim();
            JsonNode? node = null;
            try { node = stdout.Length > 0 ? JsonNode.Parse(stdout) : null; } catch { /* 下方统一报错 */ }
            if (run.ExitCode != 0) // SR-16: exit code gate，任意带 schema 的 stdout 不再直接当成功
            {
                var exitObj = node as JsonObject;
                var exitErr = exitObj?["error"] as JsonObject;
                var exitMsg = S(exitErr?["message"]);
                if (exitMsg.Length == 0)
                    exitMsg = ExitMsg(run.ExitCode, stdout, stderr);
                return Err(S(exitErr?["code"]) is { Length: > 0 } ec ? ec : "NF-CWB-EXIT", exitMsg, S(exitErr?["fix"]), run.ExitCode);
            }
            if (node is JsonObject okObj && okObj["schema"] is not null)
                return new CoreResponse(true, 0, okObj, null);
            if (node is JsonObject badObj && badObj["ok"] is { } okNode && okNode.ToJsonString() == "false")
            {
                var err = badObj["error"] as JsonObject;
                var code = S(err?["code"]);
                var exit = 1;
                try { exit = badObj["exit"]?.GetValue<int>() ?? 1; } catch { exit = 1; }
                return new CoreResponse(false, exit, null, new CoreError(
                    code.Length > 0 ? code : "NF-CWB-001", S(err?["message"]), S(err?["fix"]), exit));
            }
            var tail = (stdout + " " + stderr).Trim();
            if (tail.Length > 400) tail = tail[..400];
            return Err("NF-E-005", CoreUxText.Get("UxCode_CoreA_Combo_007") + tail,
                CoreUxText.Get("UxCode_CoreA_Combo_008"), 4);
        }
        catch (OperationCanceledException) when (cancellationToken.IsCancellationRequested) { throw; }
        catch (Exception ex) { return Err("NF-E-005", CoreUxText.Get("UxCode_CoreA_Combo_009") + ex.Message, CoreUxText.Get("UxCode_CoreA_Combo_010"), 4); }
    }

    public CoreResponse Catalog(CancellationToken cancellationToken = default) => Run(cancellationToken, "catalog");
    public CoreResponse List(CancellationToken cancellationToken = default) => Run(cancellationToken, "list");
    public CoreResponse Show(string id, int? revision = null)
    {
        var args = new List<string> { "show", id };
        if (revision is not null && revision.Value > 0) { args.Add("--revision"); args.Add(revision.Value.ToString()); }
        return Run(args.ToArray());
    }

    public CoreResponse Solve(IEnumerable<string> packs, IEnumerable<string> modules, IEnumerable<string> assets) =>
        Run("solve", "--packs", Csv(packs), "--modules", Csv(modules), "--assets", Csv(assets));

    private static CoreResponse? Consent(bool confirmed, string action) => confirmed
        ? null
        : Err("NF-E-CONSENT", action + CoreUxText.Get("UxCode_CoreA_Combo_011"), CoreUxText.Get("UxCode_CoreA_Combo_012"), 2);

    // SR-06：--confirm 不再由 service 写死；调用方必须显式 confirmed=true（页面从确认控件取值）。
    public CoreResponse New(string name, IEnumerable<string> packs, IEnumerable<string> modules, IEnumerable<string> assets, bool confirmed = false)
    {
        if (Consent(confirmed, CoreUxText.Get("UxCode_CoreA_Combo_013")) is { } no) return no;
        return Run("new", "--name", name, "--packs", Csv(packs), "--modules", Csv(modules), "--assets", Csv(assets), "--confirm");
    }

    public CoreResponse Edit(string id, int expectedRevision, string name,
        IEnumerable<string> packs, IEnumerable<string> modules, IEnumerable<string> assets, bool confirmed = false)
    {
        if (Consent(confirmed, CoreUxText.Get("UxCode_CoreA_Combo_014")) is { } no) return no;
        return Run("edit", id, "--expected-revision", expectedRevision.ToString(), "--name", name,
            "--packs", Csv(packs), "--modules", Csv(modules), "--assets", Csv(assets), "--confirm");
    }

    public CoreResponse PreviewMaterialize(string id, string packageName)
    {
        var args = new List<string> { "materialize", id };
        if (!string.IsNullOrWhiteSpace(packageName)) { args.Add("--package-name"); args.Add(packageName.Trim()); }
        return Run(args.ToArray());
    }

    public CoreResponse Materialize(string id, int expectedRevision, string packageName, string? reportId = null, bool confirmed = false)
    {
        if (Consent(confirmed, CoreUxText.Get("UxCode_CoreA_Combo_015")) is { } no) return no;
        var args = new List<string> { "materialize", id, "--write", "--confirm",
            "--expected-revision", expectedRevision.ToString() };
        if (!string.IsNullOrWhiteSpace(packageName)) { args.Add("--package-name"); args.Add(packageName.Trim()); }
        if (!string.IsNullOrWhiteSpace(reportId)) { args.Add("--report"); args.Add(reportId.Trim()); }
        return Run(args.ToArray());
    }

    public CoreResponse CreateOrder(string id, int expectedRevision, string orderId, string title, string patchPath, string? reportId = null, bool confirmed = false)
    {
        if (Consent(confirmed, CoreUxText.Get("UxCode_CoreA_Combo_016")) is { } no) return no;
        var args = new List<string> { "create-order", id, "--confirm", "--expected-revision", expectedRevision.ToString() };
        if (!string.IsNullOrWhiteSpace(orderId)) { args.Add("--order-id"); args.Add(orderId.Trim()); }
        if (!string.IsNullOrWhiteSpace(title)) { args.Add("--title"); args.Add(title.Trim()); }
        if (!string.IsNullOrWhiteSpace(patchPath)) { args.Add("--from"); args.Add(patchPath.Trim()); }
        if (!string.IsNullOrWhiteSpace(reportId)) { args.Add("--report"); args.Add(reportId.Trim()); }
        return Run(args.ToArray());
    }

    // ---- V6-15 组合相容性报告（同一 Python 核心 nf-combo-compat/1；读只读，save/ack 带 --confirm）----
    public CoreResponse Compat(string id, int? revision = null)
    {
        var args = new List<string> { "compat", id };
        if (revision is not null && revision.Value > 0) { args.Add("--revision"); args.Add(revision.Value.ToString()); }
        return Run(args.ToArray());
    }
    public CoreResponse CompatList() => Run("compat-list");
    public CoreResponse CompatShow(string reportId) => Run("compat-show", reportId.Trim());
    public CoreResponse CompatCheck(string reportId) => Run("compat-check", reportId.Trim());
    public CoreResponse CompatSave(string id, bool confirmed = false)
    {
        if (Consent(confirmed, CoreUxText.Get("UxCode_CoreA_Combo_017")) is { } no) return no;
        return Run("compat-save", id, "--confirm");
    }
    public CoreResponse CompatAck(string reportId, string findingId, string by, bool confirmed = false)
    {
        if (Consent(confirmed, CoreUxText.Get("UxCode_CoreA_Combo_018")) is { } no) return no;
        return Run("compat-ack", reportId.Trim(), "--finding", findingId.Trim(), "--by", string.IsNullOrWhiteSpace(by) ? "local-user" : by.Trim(), "--confirm");
    }
}
