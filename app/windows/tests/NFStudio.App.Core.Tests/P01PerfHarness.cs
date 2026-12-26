using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Text.Json;
using System.Text.Json.Serialization;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.Orders;

namespace NFStudio.App.Core.Tests;

/// <summary>P-01：无 WinUI 的 App.Core perf harness（以 --perf-harness 运行在 App.Core 测试程序内的测量模式）。测的是 App.Core 可测工作负载，不是 WinUI 帧/冷启动到可交互。</summary>
public static class P01PerfHarness
{
    public static int Run(string[] args)
    {
        try
        {
            var options = P01PerfOptions.Parse(args);
            var plan = BuildPlan(out var homeDir);
            try
            {
                var samples = Measure(plan, options);
                var failed = samples.Count(s => !s.Ok);
                Emit(plan, samples, options, failed);
                return 0;
            }
            finally
            {
                try { Directory.Delete(homeDir, true); } catch (IOException) { }
                catch (UnauthorizedAccessException) { }
            }
        }
        catch (Exception ex)
        {
            Console.Error.WriteLine("PERF HARNESS: ERROR: " + ex.GetType().Name + ": " + ex.Message);
            return 2;
        }
    }

    private static void Emit(List<P01Workload> plan, List<P01PerfSample> samples, P01PerfOptions options, int failed)
    {
        var doc = new Dictionary<string, object?>
        {
            ["schema"] = "nf-windows-perf-samples/1",
            ["harness"] = "NFStudio.App.Core.Tests.P01PerfHarness",
            ["generated_at"] = DateTimeOffset.UtcNow.ToString("O"),
            ["run"] = Guid.NewGuid().ToString("N")[..12],
            ["session"] = Guid.NewGuid().ToString("N")[..12],
            ["runs"] = options.Runs,
            ["warmups"] = options.Warmups,
            ["environment"] = new Dictionary<string, object?>
            {
                ["os"] = RuntimeInformation.OSDescription,
                ["arch"] = RuntimeInformation.ProcessArchitecture.ToString(),
                ["processors"] = Environment.ProcessorCount,
                ["framework"] = RuntimeInformation.FrameworkDescription,
                ["dotnet"] = Environment.Version.ToString()
            },
            ["workloads"] = plan.Select(w => new Dictionary<string, object?>
            {
                ["op"] = w.Op, ["name"] = w.Name, ["batch"] = w.Batch, ["description"] = w.Description
            }).ToList(),
            ["samples"] = samples
        };
        var json = JsonSerializer.Serialize(doc, new JsonSerializerOptions { WriteIndented = true });
        if (options.OutPath is null)
        {
            Console.WriteLine(json);
        }
        else
        {
            var full = Path.GetFullPath(options.OutPath);
            Directory.CreateDirectory(Path.GetDirectoryName(full) ?? ".");
            File.WriteAllText(full, json);
            Console.WriteLine("PERF HARNESS: ok samples=" + samples.Count + " failed=" + failed + " runs=" + options.Runs + " warmups=" + options.Warmups + " out=" + full);
        }
    }

    private static List<P01PerfSample> Measure(List<P01Workload> plan, P01PerfOptions options)
    {
        for (var round = 0; round < options.Warmups; round++)
            foreach (var w in plan)
                try { for (var b = 0; b < w.Batch; b++) w.Body(); } catch (Exception) { /* measured samples report the failure */ }
        var samples = new List<P01PerfSample>(options.Runs * plan.Count);
        for (var iteration = 0; iteration < options.Runs; iteration++)
            foreach (var w in plan) samples.Add(TimeOne(w, iteration));
        return samples;
    }

    private static P01PerfSample TimeOne(P01Workload w, int iteration)
    {
        var total = 0.0;
        var ok = true;
        var error = "";
        try
        {
            for (var b = 0; b < w.Batch; b++)
            {
                var sw = Stopwatch.StartNew();
                w.Body();
                sw.Stop();
                total += sw.Elapsed.TotalMilliseconds;
            }
        }
        catch (Exception ex) { ok = false; error = ex.GetType().Name; }
        return new P01PerfSample(w.Op, iteration, Math.Round(total / w.Batch, 3), ok, error);
    }

    private static List<P01Workload> BuildPlan(out string homeDir)
    {
        homeDir = Path.Combine(AppContext.BaseDirectory, "nf-perf-home-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(homeDir);
        Environment.SetEnvironmentVariable("NFSTUDIO_HOME", homeDir);
        var resolvedHome = HomePaths.DataHome();
        if (!string.Equals(Path.GetFullPath(resolvedHome), Path.GetFullPath(homeDir), StringComparison.OrdinalIgnoreCase))
            throw new InvalidOperationException("NFSTUDIO_HOME isolation failed: got " + resolvedHome);
        var plan = new List<P01Workload>();
        plan.Add(new P01Workload("startup-appcore-home-diag", "App.Core startup: data home + diag init/mark", 100,
            "真实 App.Core 启动子集（App.PrepareStartup 前几步）：HomePaths.DataHome() 建布局 + StartupDiag.Init/Mark；"
            + "环境 NFSTUDIO_HOME 指向隔离临时目录。不含 WinUI 构造、单实例、锁与渲染。", () =>
        {
            var root = HomePaths.DataHome();
            StartupDiag.Init(root);
            StartupDiag.Mark("app_ctor_begin");
            if (StartupDiag.Events.Count == 0 || !string.Equals(StartupDiag.Root, root, StringComparison.Ordinal)) throw new InvalidOperationException("startup diag state unexpected");
        }));
        var catalog = CapabilityCatalog.LoadDefault();
        if (catalog.Entries.Count < 100 || catalog.RegistryDigest.Length != 64) throw new InvalidOperationException("capability registry fixture missing or malformed");
        plan.Add(new P01Workload("startup-capability-catalog", "App.Core capability catalog load (read + digest + parse)", 4,
            "CapabilityCatalog.LoadDefault()：真实读取 app/capability-registry.json，复算 canonical SHA-256 digest 并要求相等；"
            + "这是 App.Core 启动后命令面板读取的能力目录，不含 WinUI 渲染。", () =>
        {
            var loaded = CapabilityCatalog.LoadDefault();
            if (loaded.Entries.Count < 100 || loaded.RegistryDigest.Length != 64) throw new InvalidOperationException("capability catalog load returned unexpected result");
        }));
        plan.Add(BuildListWorkload());
        plan.Add(BuildDiffWorkload("diff-5000-lines", 5000, 25, 40, 60));
        plan.Add(BuildDiffWorkload("diff-10000-lines-1mb", 10000, 50, 89, 30));
        return plan;
    }

    private static P01Workload BuildListWorkload()
    {
        var rows = BuildOrderRows(1000);
        var snapshot = new OrderListSnapshot(rows, Array.Empty<OrderIssueView>());
        var now = new DateTimeOffset(2026, 12, 26, 0, 0, 0, TimeSpan.Zero);
        return new P01Workload("list-orders-1000", "Orders list ViewModel refresh over 1000 OrderRowView rows", 200,
            "OrderListViewModel(FakeOrdersService with 1000 rows).Refresh()：真实走 OrderListPresentation.Card 派生 + 默认排序 + DisplayRows 生成（无 XAML 绑定/虚拟化渲染）。", () =>
        {
            var service = new FakeOrdersService { ListResult = snapshot };
            var vm = new OrderListViewModel(service, () => now);
            vm.Refresh();
            if (vm.State != OrderUiState.Loaded || vm.TotalCount != 1000 || vm.DisplayRows.Count != 1000) throw new InvalidOperationException("orders list refresh unexpected state");
        });
    }

    private static List<OrderRowView> BuildOrderRows(int count)
    {
        var states = new[] { OrderState.Draft, OrderState.Draft, OrderState.Draft, OrderState.Released, OrderState.Draft, OrderState.Closed, OrderState.Released, OrderState.Archived };
        var actions = new[] { "bind_inputs", "fill_inputs", "bind_recipe", "add_target", "release", "run", "inspect_runs", "none" };
        var rows = new List<OrderRowView>(count);
        for (var i = 0; i < count; i++)
        {
            var id = OrderId.Parse("po_" + i.ToString("D5") + "-perf");
            var updated = DateTimeOffset.UnixEpoch.AddMinutes(i * 7).ToString("O");
            rows.Add(new OrderRowView(id, "生产单 " + i.ToString("D5") + " 标题", states[i % states.Length], i + 1, actions[(i * 3) % actions.Length], updated, "", "/orders/" + id.Value));
        }
        return rows;
    }

    private static P01Workload BuildDiffWorkload(string op, int lineCount, int edits, int filler, int batch)
    {
        var before = Enumerable.Range(0, lineCount)
            .Select(i => "line " + i.ToString("D5") + " " + new string((char)('a' + i % 26), filler)).ToArray();
        var after = (string[])before.Clone();
        for (var e = 0; e < edits; e++)
        {
            var index = 50 + e * 200;
            after[index] = before[index] + " EDITED";
        }
        var beforeText = string.Join("\n", before);
        var afterText = string.Join("\n", after);
        var removed = "- " + before[50] + Environment.NewLine;
        var added = "+ " + after[50] + Environment.NewLine;
        return new P01Workload(op, "WorkbenchCodeOps.DiffLines " + lineCount + " lines / " + edits + " scattered edits", batch,
            "真实 WorkbenchCodeOps.DiffLines（Myers）输入 " + lineCount + " 行、每 200 行散点改 1 行（共 " + edits + " 行），约 "
            + (beforeText.Length / 1024) + " KiB；计时包含输出断言。", () =>
        {
            var diff = WorkbenchCodeOps.DiffLines(beforeText, afterText);
            if (!diff.Contains(removed, StringComparison.Ordinal) || !diff.Contains(added, StringComparison.Ordinal)) throw new InvalidOperationException("diff output missing expected edit");
        });
    }
}

internal sealed record P01PerfOptions(int Runs, int Warmups, string? OutPath)
{
    public static P01PerfOptions Parse(string[] args)
    {
        var runs = 20;
        var warmups = 3;
        string? outPath = null;
        for (var i = 0; i < args.Length; i++)
        {
            switch (args[i])
            {
                case "--runs": runs = int.Parse(args[++i]); break;
                case "--warmups": warmups = int.Parse(args[++i]); break;
                case "--out": outPath = args[++i]; break;
                default: throw new ArgumentException("unknown argument: " + args[i]);
            }
        }
        if (runs < 1 || runs > 500) throw new ArgumentOutOfRangeException(nameof(runs), "runs must be 1..500");
        if (warmups < 0 || warmups > 50) throw new ArgumentOutOfRangeException(nameof(warmups), "warmups must be 0..50");
        return new P01PerfOptions(runs, warmups, outPath);
    }
}

internal sealed record P01Workload(string Op, string Name, int Batch, string Description, Action Body);

internal sealed record P01PerfSample(
    [property: JsonPropertyName("op")] string Op,
    [property: JsonPropertyName("iteration")] int Iteration,
    [property: JsonPropertyName("duration_ms")] double DurationMs,
    [property: JsonPropertyName("ok")] bool Ok,
    [property: JsonPropertyName("error_code")] string ErrorCode);