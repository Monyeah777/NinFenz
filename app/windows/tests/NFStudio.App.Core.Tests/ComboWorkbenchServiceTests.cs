using System.Diagnostics;
using System.Text;
using System.Text.Json.Nodes;
using NFStudio.App.Core;
using NFStudio.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>G-04：ComboWorkbenchService 真实行为测试——真实 scripts/nf.py combine workbench 子命令 + 临时 home；
/// 另用临时 scripts/nf.py 夹具覆盖真实 CLI 不会产生的越界输出（exit 0 仍是错误信封/非 JSON/数组/无 schema、非字符串 error 字段、
/// 取消与不可执行解释器），验证桥接解包与 fail-closed。</summary>
internal static class ComboWorkbenchServiceTests
{
    private const string Pack = "大语言模型域包";

    private const string FixtureScript = """
import json, os, sys, time
mode = os.environ.get("G04_FIXTURE_MODE", "")
def emit(text, code=0):
    sys.stdout.write(text)
    sys.stdout.flush()
    sys.exit(code)
if mode == "argv":
    emit(json.dumps({"schema": "g04-fixture/1", "argv": sys.argv[1:]}))
if mode == "envelope0":
    emit(json.dumps({"ok": False, "error": {"code": "NF-FIX-001", "message": "fixture denied", "fix": "fix it"}, "exit": 5}))
if mode == "envelope0-nocode":
    emit(json.dumps({"ok": False, "error": {}, "exit": "not-a-number"}))
if mode == "envelope0-noexit":
    emit(json.dumps({"ok": False, "error": {"code": "NF-FIX-002", "message": "m"}}))
if mode == "envelope0-missing-message":
    emit(json.dumps({"ok": False, "error": {"code": "NF-FIX-003"}, "exit": 3}))
if mode == "nonjson1-short":
    emit("oops", 1)
if mode == "nonjson1-long":
    emit("x" * 500, 1)
if mode == "nonjson0-short":
    emit("not-json")
if mode == "nonjson0-long":
    emit("y" * 500)
if mode == "empty0":
    emit("")
if mode == "empty1":
    emit("", 1)
if mode == "array0":
    emit("[1,2,3]")
if mode == "object-ok-true":
    emit(json.dumps({"ok": True}))
if mode == "nonstring-error":
    emit(json.dumps({"ok": False, "error": {"code": "NF-FIX-NONSTR", "message": {"detail": "x"}, "fix": ["a", "b"]}, "exit": 2}), 2)
if mode == "nonstring-exit":
    emit(json.dumps({"ok": False, "error": {"code": "NF-FIX-EXIT"}, "exit": "5"}))
if mode == "sleep":
    time.sleep(30)
emit(json.dumps({"schema": "g04-fixture/1", "mode": mode}))
""";

    private static string Str(JsonNode? n) => n is null ? "" : n.GetValue<string>();
    private static JsonArray Arr(JsonNode? n) => n!.AsArray();
    private static string FindRepoRoot()
    {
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

    private static string FindPython()
    {
        var configured = Environment.GetEnvironmentVariable("NF_PYTHON");
        var candidate = string.IsNullOrWhiteSpace(configured) ? "python" : configured!;
        try
        {
            var psi = new ProcessStartInfo(candidate)
            {
                RedirectStandardOutput = true, RedirectStandardError = true, UseShellExecute = false, CreateNoWindow = true,
            };
            psi.ArgumentList.Add("-c"); psi.ArgumentList.Add("print('ok')");
            var r = ProcessRunner.Run(psi, default, TimeSpan.FromSeconds(30));
            return r.ExitCode == 0 && r.StdOut.Trim() == "ok" ? candidate : "";
        }
        catch { return ""; }
    }

    private sealed class EnvScope : IDisposable
    {
        private readonly List<(string Name, string? Old)> _saved = new();
        public static EnvScope Set(params (string Name, string? Value)[] vars)
        {
            var s = new EnvScope();
            foreach (var (name, value) in vars)
            {
                s._saved.Add((name, Environment.GetEnvironmentVariable(name)));
                Environment.SetEnvironmentVariable(name, value);
            }
            return s;
        }
        public void Dispose()
        {
            for (var i = _saved.Count - 1; i >= 0; i--) Environment.SetEnvironmentVariable(_saved[i].Name, _saved[i].Old);
            _saved.Clear();
        }
    }

    private static string[] ArgvOf(CoreResponse r)
    {
        var arr = r.Result?["argv"] as JsonArray;
        return arr is null ? Array.Empty<string>() : arr.Select(x => x!.GetValue<string>()).ToArray();
    }

    private static void ExpectArgv(Action<bool, string> check, string label, CoreResponse r, params string[] expected)
    {
        var actual = ArgvOf(r);
        var ok = string.Join("|", actual) == string.Join("|", expected);
        check(ok, "g04.combo argv " + label + " expected=" + string.Join(" ", expected) + " actual=" + string.Join(" ", actual) + (r.Ok ? "" : " err=" + r.Error?.Code + " " + r.Error?.Message));
    }

    public static void Run(Action<bool, string> check)
    {
        RunBare(check);
        var repo = FindRepoRoot();
        if (repo.Length == 0) { check(false, "g04.combo repo root not found"); return; }
        var python = FindPython();
        if (python.Length == 0)
        {
            check(false, "g04.combo python executable unavailable (set NF_PYTHON or PATH); real CLI cases skipped");
            return;
        }
        try
        {
            RunFixture(check, python);
            RunRealCli(check, repo, python);
        }
        catch (Exception ex) { check(false, "g04.combo tests crashed: " + ex.GetType().Name + ": " + ex.Message); }
    }

    // ------------------------------------------------------------------ 不需要进程：构造/默认根/同意闸门
    private static void RunBare(Action<bool, string> check)
    {
        var home = CoreTestSupport.NewHome("combo-bare");
        try
        {
            var svc = new ComboWorkbenchService(home);
            check(svc.Root == home, "g04.combo explicit Root");
            var dflt = new ComboWorkbenchService();
            check(dflt.Root == HomePaths.DataHome() && dflt.Root.Length > 0, "g04.combo default Root is DataHome");

            var n = svc.New("n", Array.Empty<string>(), Array.Empty<string>(), Array.Empty<string>());
            check(!n.Ok && n.Error?.Code == "NF-E-CONSENT" && n.Exit == 2 && n.Error.Message.Contains("新建工作台") && n.Error.Fix.Length > 0, "g04.combo New without confirm refused");
            var e = svc.Edit("cwb_0000000000000000", 1, "n", Array.Empty<string>(), Array.Empty<string>(), Array.Empty<string>());
            check(!e.Ok && e.Error?.Code == "NF-E-CONSENT" && e.Error.Message.Contains("保存工作台"), "g04.combo Edit without confirm refused");
            var m = svc.Materialize("cwb_0000000000000000", 1, "pkg");
            check(!m.Ok && m.Error?.Code == "NF-E-CONSENT" && m.Error.Message.Contains("物化写盘"), "g04.combo Materialize without confirm refused");
            var co = svc.CreateOrder("cwb_0000000000000000", 1, "po_x", "t", "");
            check(!co.Ok && co.Error?.Code == "NF-E-CONSENT" && co.Error.Message.Contains("创建生产单 draft"), "g04.combo CreateOrder without confirm refused");
            var cs = svc.CompatSave("cwb_0000000000000000");
            check(!cs.Ok && cs.Error?.Code == "NF-E-CONSENT" && cs.Error.Message.Contains("保存相容性报告"), "g04.combo CompatSave without confirm refused");
            var ca = svc.CompatAck("ccp_x", "F-001", "u");
            check(!ca.Ok && ca.Error?.Code == "NF-E-CONSENT" && ca.Error.Message.Contains("显式 ack"), "g04.combo CompatAck without confirm refused");
            check(Directory.GetFileSystemEntries(home).Length == 0, "g04.combo consent refusals write nothing");
        }
        finally { CoreTestSupport.TryDelete(home); }
    }

    // ------------------------------------------------------------------ 夹具：参数桥接 + 越界 CLI 输出解码
    private static void RunFixture(Action<bool, string> check, string python)
    {
        var repoRoot = CoreTestSupport.NewHome("combo-fixture-repo");
        var home = CoreTestSupport.NewHome("combo-fixture-home");
        try
        {
            CoreTestSupport.WriteText(Path.Combine(repoRoot, "scripts", "nf.py"), FixtureScript);
            var svc = new ComboWorkbenchService(home);
            using (EnvScope.Set(("NF_REPO_ROOT", repoRoot), ("NF_PYTHON", python), ("G04_FIXTURE_MODE", "argv")))
            {
                ExpectArgv(check, "catalog", svc.Catalog(), "combine", "workbench", "catalog", "--root", home, "--json");
                ExpectArgv(check, "list", svc.List(), "combine", "workbench", "list", "--root", home, "--json");
                ExpectArgv(check, "show rev", svc.Show("cwb_abc", 3), "combine", "workbench", "show", "cwb_abc", "--revision", "3", "--root", home, "--json");
                ExpectArgv(check, "show rev0", svc.Show("cwb_abc", 0), "combine", "workbench", "show", "cwb_abc", "--root", home, "--json");
                ExpectArgv(check, "show revnull", svc.Show("cwb_abc"), "combine", "workbench", "show", "cwb_abc", "--root", home, "--json");
                ExpectArgv(check, "solve csv", svc.Solve(new string?[] { " a ", "", null, "b" }.Select(x => x!)!, new[] { "m1", " m2 " }, new string?[] { null, "x", "  " }.Select(x => x!)!),
                    "combine", "workbench", "solve", "--packs", "a,b", "--modules", "m1,m2", "--assets", "x", "--root", home, "--json");
                ExpectArgv(check, "solve null lists", svc.Solve(null!, null!, null!),
                    "combine", "workbench", "solve", "--packs", "", "--modules", "", "--assets", "", "--root", home, "--json");
                ExpectArgv(check, "new", svc.New("nm", new string?[] { " p1 ", null, "", "p2" }.Select(x => x!)!, Array.Empty<string>(), Array.Empty<string>(), true),
                    "combine", "workbench", "new", "--name", "nm", "--packs", "p1,p2", "--modules", "", "--assets", "", "--confirm", "--root", home, "--json");
                ExpectArgv(check, "edit", svc.Edit("cwb_abc", 7, "nm", new[] { "p" }, new[] { "m" }, new[] { "a" }, true),
                    "combine", "workbench", "edit", "cwb_abc", "--expected-revision", "7", "--name", "nm", "--packs", "p", "--modules", "m", "--assets", "a", "--confirm", "--root", home, "--json");
                ExpectArgv(check, "preview", svc.PreviewMaterialize("cwb_abc", ""),
                    "combine", "workbench", "materialize", "cwb_abc", "--root", home, "--json");
                ExpectArgv(check, "preview named", svc.PreviewMaterialize("cwb_abc", " pkg "),
                    "combine", "workbench", "materialize", "cwb_abc", "--package-name", "pkg", "--root", home, "--json");
                ExpectArgv(check, "materialize full", svc.Materialize("cwb_abc", 5, " pkg ", " rep ", true),
                    "combine", "workbench", "materialize", "cwb_abc", "--write", "--confirm", "--expected-revision", "5", "--package-name", "pkg", "--report", "rep", "--root", home, "--json");
                ExpectArgv(check, "materialize bare", svc.Materialize("cwb_abc", 5, "", null, true),
                    "combine", "workbench", "materialize", "cwb_abc", "--write", "--confirm", "--expected-revision", "5", "--root", home, "--json");
                ExpectArgv(check, "create-order full", svc.CreateOrder("cwb_abc", 5, " po_x ", " ttl ", " patch.json ", " rep ", true),
                    "combine", "workbench", "create-order", "cwb_abc", "--confirm", "--expected-revision", "5", "--order-id", "po_x", "--title", "ttl", "--from", "patch.json", "--report", "rep", "--root", home, "--json");
                ExpectArgv(check, "create-order bare", svc.CreateOrder("cwb_abc", 5, "", "", "", null, true),
                    "combine", "workbench", "create-order", "cwb_abc", "--confirm", "--expected-revision", "5", "--root", home, "--json");
                ExpectArgv(check, "compat rev", svc.Compat("cwb_abc", 2),
                    "combine", "workbench", "compat", "cwb_abc", "--revision", "2", "--root", home, "--json");
                ExpectArgv(check, "compat bare", svc.Compat("cwb_abc"),
                    "combine", "workbench", "compat", "cwb_abc", "--root", home, "--json");
                ExpectArgv(check, "compat-list", svc.CompatList(),
                    "combine", "workbench", "compat-list", "--root", home, "--json");
                ExpectArgv(check, "compat-show", svc.CompatShow(" ccp_x "),
                    "combine", "workbench", "compat-show", "ccp_x", "--root", home, "--json");
                ExpectArgv(check, "compat-check", svc.CompatCheck(" ccp_x "),
                    "combine", "workbench", "compat-check", "ccp_x", "--root", home, "--json");
                ExpectArgv(check, "compat-save", svc.CompatSave("cwb_abc", true),
                    "combine", "workbench", "compat-save", "cwb_abc", "--confirm", "--root", home, "--json");
                ExpectArgv(check, "compat-ack", svc.CompatAck(" ccp_x ", " F-001 ", " alice ", true),
                    "combine", "workbench", "compat-ack", "ccp_x", "--finding", "F-001", "--by", "alice", "--confirm", "--root", home, "--json");
                ExpectArgv(check, "compat-ack default by", svc.CompatAck("ccp_x", "F-001", "   ", true),
                    "combine", "workbench", "compat-ack", "ccp_x", "--finding", "F-001", "--by", "local-user", "--confirm", "--root", home, "--json");
            }

            CoreResponse Decode(string mode)
            {
                using (EnvScope.Set(("NF_REPO_ROOT", repoRoot), ("NF_PYTHON", python), ("G04_FIXTURE_MODE", mode)))
                    return svc.Catalog();
            }

            var e0 = Decode("envelope0");
            check(!e0.Ok && e0.Exit == 5 && e0.Error?.Code == "NF-FIX-001" && e0.Error.Message == "fixture denied" && e0.Error.Fix == "fix it" && e0.Result is null, "g04.combo exit0 ok:false envelope -> typed error");
            var e0n = Decode("envelope0-nocode");
            check(!e0n.Ok && e0n.Exit == 1 && e0n.Error?.Code == "NF-CWB-001" && e0n.Error.Message == "" && e0n.Error.Fix == "", "g04.combo exit0 envelope missing code/exit/non-int exit -> defaults");
            var e0x = Decode("envelope0-noexit");
            check(!e0x.Ok && e0x.Exit == 1 && e0x.Error?.Code == "NF-FIX-002" && e0x.Error.Message == "m" && e0x.Error.Fix == "", "g04.combo exit0 envelope missing exit -> 1");
            var e0m = Decode("envelope0-missing-message");
            check(!e0m.Ok && e0m.Exit == 3 && e0m.Error?.Code == "NF-FIX-003" && e0m.Error.Message == "" && e0m.Error.Fix == "", "g04.combo exit0 envelope missing message/fix -> empty");
            var ns = Decode("nonjson1-short");
            check(!ns.Ok && ns.Exit == 1 && ns.Error?.Code == "NF-CWB-EXIT" && ns.Error.Message == "组合工作台 CLI 退出码 1：oops" && ns.Error.Fix == "", "g04.combo exit1 non-JSON short -> NF-CWB-EXIT fallback");
            var nl = Decode("nonjson1-long");
            check(!nl.Ok && nl.Error?.Code == "NF-CWB-EXIT" && nl.Error.Message.Contains(new string('x', 200)) && !nl.Error.Message.Contains(new string('x', 201)), "g04.combo exit1 long stdout truncated to 200 in message");
            var n0 = Decode("nonjson0-short");
            check(!n0.Ok && n0.Exit == 4 && n0.Error?.Code == "NF-E-005" && n0.Error.Message.Contains("输出不是预期 JSON：not-json") && n0.Error.Fix.Contains("scripts/nf.py"), "g04.combo exit0 non-JSON -> NF-E-005");
            var n0l = Decode("nonjson0-long");
            check(!n0l.Ok && n0l.Error?.Code == "NF-E-005" && n0l.Error.Message.Contains(new string('y', 400)) && !n0l.Error.Message.Contains(new string('y', 401)), "g04.combo exit0 long stdout tail truncated to 400");
            var emp0 = Decode("empty0");
            check(!emp0.Ok && emp0.Exit == 4 && emp0.Error?.Code == "NF-E-005" && emp0.Error.Message.EndsWith("输出不是预期 JSON："), "g04.combo exit0 empty stdout -> NF-E-005");
            var emp1 = Decode("empty1");
            check(!emp1.Ok && emp1.Exit == 1 && emp1.Error?.Code == "NF-CWB-EXIT" && emp1.Error.Message == "组合工作台 CLI 退出码 1：", "g04.combo exit1 empty stdout -> NF-CWB-EXIT");
            var arr0 = Decode("array0");
            check(!arr0.Ok && arr0.Exit == 4 && arr0.Error?.Code == "NF-E-005" && arr0.Error.Message.Contains("[1,2,3]"), "g04.combo exit0 JSON array -> NF-E-005");
            var okTrue = Decode("object-ok-true");
            check(!okTrue.Ok && okTrue.Exit == 4 && okTrue.Error?.Code == "NF-E-005" && okTrue.Error.Message.Contains("\"ok\": true"), "g04.combo exit0 object without schema and ok!=false -> NF-E-005: " + okTrue.Error?.Message);
            var nstr = Decode("nonstring-error");
            check(!nstr.Ok && nstr.Exit == 2 && nstr.Error?.Code == "NF-FIX-NONSTR" && nstr.Error.Message.Contains("detail") && nstr.Error.Fix.Contains("\"a\"") && nstr.Error.Message != "" && nstr.Error.Fix != "", "g04.combo non-string error message/fix escaped to JSON text");
            var nex = Decode("nonstring-exit");
            check(!nex.Ok && nex.Exit == 1 && nex.Error?.Code == "NF-FIX-EXIT", "g04.combo non-int exit in envelope -> default 1");

            // 解释器不可执行：Process.Start 抛异常被捕获成 NF-E-005/exit4（真实 CLI 路径）
            using (EnvScope.Set(("NF_REPO_ROOT", repoRoot), ("NF_PYTHON", Path.Combine(home, "no-such-python-g04.exe")), ("G04_FIXTURE_MODE", "argv")))
            {
                var noPy = svc.Catalog();
                check(!noPy.Ok && noPy.Exit == 4 && noPy.Error?.Code == "NF-E-005" && noPy.Error.Message.Contains("无法执行组合工作台 CLI") && noPy.Error.Fix.Contains("NF_PYTHON"), "g04.combo missing interpreter -> NF-E-005 exit4");
            }

            // 预取消：ThrowIfCancellationRequested 直接抛
            using (var pre = new CancellationTokenSource())
            {
                pre.Cancel();
                var threw = false;
                try { svc.Catalog(pre.Token); } catch (OperationCanceledException) { threw = true; }
                check(threw, "g04.combo pre-cancelled token throws before spawn");
            }

            // 进程中取消：ProcessRunner 抛 OperationCanceledException，Run 原样重抛并清理进程
            using (EnvScope.Set(("NF_REPO_ROOT", repoRoot), ("NF_PYTHON", python), ("G04_FIXTURE_MODE", "sleep")))
            {
                using var cts = new CancellationTokenSource(TimeSpan.FromMilliseconds(600));
                var sw = Stopwatch.StartNew();
                var cancelled = false;
                try { svc.Catalog(cts.Token); } catch (OperationCanceledException) { cancelled = true; }
                sw.Stop();
                check(cancelled, "g04.combo in-flight cancel rethrows OperationCanceledException");
                check(sw.ElapsedMilliseconds < 15000, "g04.combo cancel kills child promptly (" + sw.ElapsedMilliseconds + "ms)");
                for (var i = 0; i < 60 && ProcessRegistry.Count > 0; i++) Thread.Sleep(50);
                check(ProcessRegistry.Count == 0, "g04.combo cancelled child unregistered");
            }
        }
        finally
        {
            CoreTestSupport.TryDelete(repoRoot);
            CoreTestSupport.TryDelete(home);
        }
    }

    // ------------------------------------------------------------------ 真实 CLI：catalog/list/show/new/edit/solve/preview/compat/create-order
    private static void RunRealCli(Action<bool, string> check, string repo, string python)
    {
        var home = CoreTestSupport.NewHome("combo-real");
        var fakeRoot = CoreTestSupport.NewHome("combo-fakeroot");
        try
        {
            var svc = new ComboWorkbenchService(home);
            var cacheDir = Path.Combine(home, "nfcache");
            Directory.CreateDirectory(cacheDir);

            // 1) NF_REPO_ROOT / NF_PYTHON 均未设置：逐级向上找仓库根，默认 python
            // NF_CACHE_DIR 指到临时 home：真 CLI 的 disk_cache 探针只在临时目录内写（避免用户缓存/profile 目录）。
            using (EnvScope.Set(("NF_REPO_ROOT", null), ("NF_PYTHON", null), ("G04_FIXTURE_MODE", null), ("NF_CACHE_DIR", cacheDir)))
            {
                var cat = svc.Catalog();
                check(cat.Ok && Str(cat.Result?["schema"]) == "nf-combo-workbench-catalog/1" && cat.Result?["counts"]?["packs"] is not null, "g04.combo real catalog via fallback repo discovery/default python: " + (cat.Error?.Code ?? "") + " " + (cat.Error?.Message ?? ""));
            }
            // 2) NF_REPO_ROOT 指向无 scripts/nf.py 的目录：环境变量有效但文件不在 -> 回退逐级向上
            using (EnvScope.Set(("NF_REPO_ROOT", fakeRoot), ("NF_PYTHON", python), ("G04_FIXTURE_MODE", null), ("NF_CACHE_DIR", cacheDir)))
            {
                // 注意：NF_REPO_ROOT 也传给 CLI 子进程并被 core 读取（其 library 路径会因假根失败）；
                // 这里要证明的是 C# FindRepoRoot 的 env 分支判定文件不存在后回退逐级向上找到了真实 CLI（因此 CLI 被执行，而非 NF-E-005 找不到 CLI）。
                var lst = svc.List();
                check(!lst.Ok && lst.Error?.Code == "NF-CWB-EXIT" && lst.Error.Exit == 1 && lst.Error.Message.Contains("退出码 1"), "g04.combo real invalid NF_REPO_ROOT -> C# falls back to discovered CLI (CLI itself fails on fake root): " + (lst.Error?.Code ?? "") + " " + (lst.Error?.Message ?? ""));
            }

            using (EnvScope.Set(("NF_REPO_ROOT", repo), ("NF_PYTHON", python), ("G04_FIXTURE_MODE", null), ("NF_CACHE_DIR", cacheDir)))
            {
                var catalog = svc.Catalog();
                check(catalog.Ok && Str(catalog.Result?["schema"]) == "nf-combo-workbench-catalog/1" && catalog.Result?["root"] is not null, "g04.combo real catalog");
                var list0 = svc.List();
                check(list0.Ok && Str(list0.Result?["schema"]) == "nf-combo-workbench-list/1" && list0.Result?["count"]!.GetValue<int>() == 0 && Arr(list0.Result?["invalid"]).Count == 0, "g04.combo real list empty temp home");

                // new：真实 pack_combo.combine -> nf-combo-workbench/1
                var created = svc.New("g04 probe", new[] { Pack }, Array.Empty<string>(), Array.Empty<string>(), true);
                check(created.Ok && Str(created.Result?["schema"]) == "nf-combo-workbench/1" && Str(created.Result?["state"]) == "solved" && created.Result?["revision"]!.GetValue<int>() == 1 && Str(created.Result?["name"]) == "g04 probe", "g04.combo real new: " + (created.Error?.Code ?? "") + " " + (created.Error?.Message ?? ""));
                if (!created.Ok) return;
                var wid = Str(created.Result?["id"]);
                check(wid.StartsWith("cwb_", StringComparison.Ordinal) && wid.Length == 20, "g04.combo real new id shape: " + wid);
                check(created.Result?["result"]?["legal"]!.GetValue<bool>() == true && Arr(created.Result?["result"]?["gaps"]).Count == 0, "g04.combo real new legal with no gaps");

                // solve：Csv 的 Trim/null/空元素分支（真实 CLI 结果一致）
                var solved = svc.Solve(new string?[] { " " + Pack + " ", "", null }.Select(x => x!)!, new string?[] { null, "  " }.Select(x => x!)!, new string?[] { "", null }.Select(x => x!)!);
                check(solved.Ok && Str(solved.Result?["schema"]) == "nf-combo-workbench-solve/1" && solved.Result?["legal"]!.GetValue<bool>() == true && Str(solved.Result?["selection_digest"]) == Str(created.Result?["selection_digest"]), "g04.combo real solve trims/collapses CSV to same selection");
                var solvedEmpty = svc.Solve(null!, null!, null!);
                check(solvedEmpty.Ok && Str(solvedEmpty.Result?["schema"]) == "nf-combo-workbench-solve/1", "g04.combo real solve null lists -> empty selection solve response");

                var list1 = svc.List();
                check(list1.Ok && list1.Result?["count"]!.GetValue<int>() >= 1 && Arr(list1.Result?["workbenches"]).Any(w => Str(w!["id"]) == wid), "g04.combo real list sees created workbench");
                var show = svc.Show(wid);
                check(show.Ok && Str(show.Result?["schema"]) == "nf-combo-workbench/1" && show.Result?["revision"]!.GetValue<int>() == 1 && Str(show.Result?["id"]) == wid && show.Result?["freshness"]?["fresh"]!.GetValue<bool>() == true, "g04.combo real show current fresh");
                var showZero = svc.Show(wid, 0);
                check(showZero.Ok && showZero.Result?["revision"]!.GetValue<int>() == 1, "g04.combo real show revision=0 behaves as latest (no --revision)");
                var showNeg = svc.Show(wid, -1);
                check(showNeg.Ok && showNeg.Result?["revision"]!.GetValue<int>() == 1, "g04.combo real show revision<0 behaves as latest");
                var showMissing = svc.Show("cwb_0000000000000000");
                check(!showMissing.Ok && showMissing.Error?.Code == "NF-CWB-003" && showMissing.Error.Fix.Length > 0 && showMissing.Error.Exit == 1, "g04.combo real show missing id -> NF-CWB-003");
                var showBogus = svc.Show("bogus");
                check(!showBogus.Ok && showBogus.Error?.Code == "NF-CWB-011", "g04.combo real show malformed id -> NF-CWB-011");

                // edit：expectedRevision 并发保护 + 旧 revision 快照
                var edited = svc.Edit(wid, 1, "g04 renamed", new[] { Pack }, Array.Empty<string>(), Array.Empty<string>(), true);
                check(edited.Ok && Str(edited.Result?["schema"]) == "nf-combo-workbench/1" && edited.Result?["revision"]!.GetValue<int>() == 2 && Str(edited.Result?["name"]) == "g04 renamed" && Str(edited.Result?["selection_digest"]) == Str(created.Result?["selection_digest"]), "g04.combo real edit -> revision 2 same selection digest");
                var editStale = svc.Edit(wid, 1, "again", new[] { Pack }, Array.Empty<string>(), Array.Empty<string>(), true);
                check(!editStale.Ok && editStale.Error?.Code == "NF-CWB-002", "g04.combo real edit stale expectedRevision -> NF-CWB-002");
                var showOld = svc.Show(wid, 1);
                check(showOld.Ok && showOld.Result?["revision"]!.GetValue<int>() == 1 && Str(showOld.Result?["name"]) == "g04 probe", "g04.combo real show old revision snapshot");

                // compat：生成(preview) 退出码 1(warn) 经 exit-code gate -> NF-CWB-EXIT
                var compat = svc.Compat(wid);
                check(!compat.Ok && compat.Error?.Code == "NF-CWB-EXIT" && compat.Error.Message.Contains("退出码 1") && compat.Error.Exit == 1, "g04.combo real compat warn report exit1 -> NF-CWB-EXIT (exit gate)");
                var compatRev = svc.Compat(wid, 1);
                check(!compatRev.Ok && compatRev.Error?.Code == "NF-CWB-EXIT", "g04.combo real compat --revision 1 (stale snapshot) exit1 -> NF-CWB-EXIT");
                var cl0 = svc.CompatList();
                check(cl0.Ok && Str(cl0.Result?["schema"]) == "nf-combo-compat-list/1" && cl0.Result?["count"]!.GetValue<int>() == 0, "g04.combo real compat-list empty");
                var csBad = svc.CompatShow("ccp_0000000000000000");
                check(!csBad.Ok && csBad.Error?.Code == "NF-CC-002", "g04.combo real compat-show missing -> NF-CC-002");
                var csSave = svc.CompatSave(wid, true);
                check(csSave.Ok && Str(csSave.Result?["schema"]) == "nf-combo-compat/1" && Str(csSave.Result?["state"]) == "warn" && csSave.Result?["fresh"]!.GetValue<bool>() == true, "g04.combo real compat-save -> warn report: " + (csSave.Error?.Code ?? "") + " " + (csSave.Error?.Message ?? ""));
                if (!csSave.Ok) return;
                var cpid = Str(csSave.Result?["id"]);
                check(cpid.StartsWith("ccp_", StringComparison.Ordinal), "g04.combo real compat-save id shape: " + cpid);
                var softIds = Arr(csSave.Result?["findings"]).Select(f => f!.AsObject()).Where(f => Str(f["severity"]) == "soft").Select(f => Str(f["id"])).ToArray();
                check(softIds.Length > 0 && Arr(csSave.Result?["acks"]).Count == 0, "g04.combo real compat-save has unacked soft finding");
                var cl1 = svc.CompatList();
                check(cl1.Ok && cl1.Result?["count"]!.GetValue<int>() == 1 && Arr(cl1.Result?["reports"]).Any(r => Str(r!["id"]) == cpid), "g04.combo real compat-list sees saved report");
                var csShow = svc.CompatShow(cpid);
                check(csShow.Ok && Str(csShow.Result?["id"]) == cpid && Str(csShow.Result?["state"]) == "warn" && csShow.Result?["fresh"]!.GetValue<bool>() == true, "g04.combo real compat-show recomputes report");
                var ccWarn = svc.CompatCheck(cpid);
                check(!ccWarn.Ok && ccWarn.Error?.Code == "NF-CWB-EXIT" && ccWarn.Error.Exit == 1, "g04.combo real compat-check warn -> CLI exit1 -> NF-CWB-EXIT");
                var ackBad = svc.CompatAck(cpid, "F-999", "g04", true);
                check(!ackBad.Ok && ackBad.Error?.Code == "NF-CC-008", "g04.combo real compat-ack unknown finding -> NF-CC-008");
                var ack = svc.CompatAck(cpid, " " + softIds[0] + " ", "   ", true);
                check(ack.Ok && Str(ack.Result?["state"]) == "ok" && Arr(ack.Result?["acks"]).Count == 1 && Str(ack.Result?["acks"]?[0]?["by"]) == "local-user", "g04.combo real compat-ack blank by -> local-user, state ok: " + (ack.Error?.Code ?? "") + " " + (ack.Error?.Message ?? ""));
                var csShow2 = svc.CompatShow(cpid);
                check(csShow2.Ok && Str(csShow2.Result?["state"]) == "ok" && Arr(csShow2.Result?["acks"]).Count == 1, "g04.combo real compat-show after ack state ok");
                var ccOk = svc.CompatCheck(cpid);
                check(ccOk.Ok && Str(ccOk.Result?["schema"]) == "nf-combo-compat/1" && Str(ccOk.Result?["state"]) == "ok" && ccOk.Result?["fresh"]!.GetValue<bool>() == true, "g04.combo real compat-check ok -> exit0 schema result");

                // 物化预览（只读）：packageName 非空/空白两分支
                var prev = svc.PreviewMaterialize(wid, "");
                check(prev.Ok && Str(prev.Result?["schema"]) == "nf-combo-workbench-materialize/1" && prev.Result?["dry_run"]!.GetValue<bool>() == true && prev.Result?["will_write"]!.GetValue<int>() > 0, "g04.combo real materialize preview dry_run");
                var prevNamed = svc.PreviewMaterialize(wid, " g04预览 ");
                check(prevNamed.Ok && Str(prevNamed.Result?["package"]) == "g04预览" && prevNamed.Result?["dry_run"]!.GetValue<bool>() == true, "g04.combo real materialize preview named package (trimmed)");
                var prevBlank = svc.PreviewMaterialize(wid, "   ");
                check(prevBlank.Ok && Str(prevBlank.Result?["package"]).Length > 0 && Str(prevBlank.Result?["package"]) != "g04预览", "g04.combo real materialize preview blank packageName -> derived package");

                // 写物化只走到 expectedRevision 不符（在任何仓库写盘之前就被 CLI 拒绝，临时 home 不污染 repo）
                var matBadRevFull = svc.Materialize(wid, 999, "g04预览", cpid, true);
                check(!matBadRevFull.Ok && matBadRevFull.Error?.Code == "NF-CWB-002", "g04.combo real materialize wrong revision (named+report) -> NF-CWB-002 before writes");
                var matBadRevBare = svc.Materialize(wid, 999, "", null, true);
                check(!matBadRevBare.Ok && matBadRevBare.Error?.Code == "NF-CWB-002", "g04.combo real materialize wrong revision (bare) -> NF-CWB-002 before writes");

                // create-order：先覆盖 orderId/title/patchPath/reportId 参数分支（错误 revision 被拒），再真实成功建 draft
                var patchPath = Path.Combine(home, "g04-order-patch.json");
                CoreTestSupport.WriteText(patchPath, "{\"inputs\":[],\"gates\":[]}");
                var coBadRevFull = svc.CreateOrder(wid, 999, "po_g04x", "title x", patchPath, cpid, true);
                check(!coBadRevFull.Ok && coBadRevFull.Error?.Code == "NF-CWB-002", "g04.combo real create-order wrong revision (all args) -> NF-CWB-002");
                var coBadRevBare = svc.CreateOrder(wid, 999, "", "", "", null, true);
                check(!coBadRevBare.Ok && coBadRevBare.Error?.Code == "NF-CWB-002", "g04.combo real create-order wrong revision (bare) -> NF-CWB-002");
                var ordersDir = Path.Combine(home, "orders");
                check(!Directory.Exists(ordersDir) || Directory.GetFiles(ordersDir, "*.json").Length == 0, "g04.combo rejected create-order writes no order files");
                var co = svc.CreateOrder(wid, 2, "po_g04combo", "g04 combo order", patchPath, cpid, true);
                check(co.Ok && Str(co.Result?["schema"]) == "nf-combo-workbench-order/1" && Str(co.Result?["order"]?["id"]) == "po_g04combo" && Str(co.Result?["order"]?["state"]) == "draft", "g04.combo real create-order draft: " + (co.Error?.Code ?? "") + " " + (co.Error?.Message ?? ""));
                if (co.Ok)
                {
                    check(co.Result?["released"]!.GetValue<bool>() == false && co.Result?["ran"]!.GetValue<bool>() == false, "g04.combo real create-order does not release/run");
                    check(co.Result?["workbench"]?["revision"]!.GetValue<int>() == 3 && Str(co.Result?["workbench"]?["state"]) == "ordered", "g04.combo real create-order bumps workbench revision to ordered");
                    var orderFile = Path.Combine(home, "orders", "po_g04combo.json");
                    check(File.Exists(orderFile), "g04.combo real create-order writes order under temp home/orders");
                    if (File.Exists(orderFile))
                    {
                        var od = CoreTestSupport.ReadObject(orderFile);
                        check(Str(od["id"]) == "po_g04combo" && Str(od["state"]) == "draft", "g04.combo order file id/state");
                    }
                    var showOrdered = svc.Show(wid);
                    check(showOrdered.Ok && showOrdered.Result?["revision"]!.GetValue<int>() == 3 && Str(showOrdered.Result?["state"]) == "ordered", "g04.combo real show after create-order ordered rev3");
                    var showRev2 = svc.Show(wid, 2);
                    check(showRev2.Ok && showRev2.Result?["revision"]!.GetValue<int>() == 2 && Str(showRev2.Result?["name"]) == "g04 renamed", "g04.combo real show old revision 2 snapshot after rev3");
                    var compatRev2 = svc.Compat(wid, 2);
                    check(!compatRev2.Ok, "g04.combo real compat old revision 2 -> CLI non-zero exit");
                }

                // 所有真实 CLI 操作只写临时 home；仓库根不出现本测试命名的文件
                check(!File.Exists(Path.Combine(repo, "orders", "po_g04combo.json")), "g04.combo real create-order never writes repo orders");
                check(!Directory.Exists(Path.Combine(repo, "community", "g04预览")), "g04.combo materialize rejection never writes repo community");
            }
        }
        finally
        {
            CoreTestSupport.TryDelete(home);
            CoreTestSupport.TryDelete(fakeRoot);
        }
    }
}
