using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.Json.Serialization;
using NFStudio.App.Core;
using NFStudio.App.Core.Domain.Orders;
using CoreNative = NFStudio.CoreClient.CoreClient;

namespace NFStudio.App.Core.Tests;

/// <summary>P-01：无 WinUI 的 App.Core perf harness（以 --perf-harness 运行在 App.Core 测试程序内的测量模式）。测的是 App.Core 可测工作负载，不是 WinUI 帧/冷启动到可交互。</summary>
public static class P01PerfHarness
{
    public static int Run(string[] args)
    {
        try
        {
            var options = P01PerfOptions.Parse(args);
            var plan = BuildPlan(out var homeDir, options.OrdersProduction, options.OrdersFallbackEvidence);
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
            ["suite"] = options.OrdersProduction ? "orders-production" : options.OrdersFallbackEvidence ? "orders-fallback-evidence" : "core",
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
                ["op"] = w.Op, ["name"] = w.Name, ["batch"] = w.Batch, ["scope"] = w.Scope, ["description"] = w.Description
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

    private static List<P01Workload> BuildPlan(out string homeDir, bool ordersProduction = false, bool ordersFallback = false)
    {
        homeDir = Path.Combine(AppContext.BaseDirectory, "nf-perf-home-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(homeDir);
        Environment.SetEnvironmentVariable("NFSTUDIO_HOME", homeDir);
        var resolvedHome = HomePaths.DataHome();
        if (!string.Equals(Path.GetFullPath(resolvedHome), Path.GetFullPath(homeDir), StringComparison.OrdinalIgnoreCase))
            throw new InvalidOperationException("NFSTUDIO_HOME isolation failed: got " + resolvedHome);
        var plan = new List<P01Workload>();
        if (ordersProduction) { AddProductionListWorkloads(plan, homeDir, includeProduction: true, includeFallback: false); return plan; } // isolated gated production suite
        if (ordersFallback) { AddProductionListWorkloads(plan, homeDir, includeProduction: false, includeFallback: true); return plan; } // non-gated legacy fallback evidence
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
        return new P01Workload("list-orders-1000", "VM-only: Orders list ViewModel refresh over 1000 pre-built OrderRowView rows", 200,
            "VM-only（App.Core VM 计算，不是生产列表读取）：OrderListViewModel(FakeOrdersService with 1000 pre-built rows).Refresh() " +
            "= OrderListPresentation.Card 派生 + 默认排序 + DisplayRows。FakeOrdersService 只在内存返回快照，" +
            "不含 orders/*.json 文件 I/O、core order-list/order-check、WinUI XAML 绑定/虚拟化/渲染。", () =>
        {
            var service = new FakeOrdersService { ListResult = snapshot };
            var vm = new OrderListViewModel(service, () => now);
            vm.Refresh();
            if (vm.State != OrderUiState.Loaded || vm.TotalCount != 1000 || vm.DisplayRows.Count != 1000) throw new InvalidOperationException("orders list refresh unexpected state");
        }, "vm-only");
    }

    /// <summary>P-01 closure: production Orders list data path (real 1000 orders on disk + real core order-list + VM) and its legacy per-order order-check fallback, measured separately from the VM-only workload.</summary>
    private static void AddProductionListWorkloads(List<P01Workload> plan, string homeDir, bool includeProduction, bool includeFallback)
    {
        var fastHome = Path.Combine(homeDir, "p01-orders-production");
        var fallbackHome = Path.Combine(homeDir, "p01-orders-fallback");
        var now = new DateTimeOffset(2026, 12, 27, 0, 0, 0, TimeSpan.Zero);
        CoreNative? client = null;
        var setupError = "";
        try
        {
            client = CoreTestSupport.TryLoad();
            if (client is null)
                throw new InvalidOperationException("nf_app_core.dll unavailable" + (CoreTestSupport.LoadError is null ? "" : ": " + CoreTestSupport.LoadError));
            if (includeProduction)
            {
                SeedOrders(client, fastHome, 1000);
                var fastProbe = new ProductionOrderService(client, fastHome).ListOrders();
                if (fastProbe.Orders.Count != 1000 || fastProbe.Invalid.Count != 0)
                    throw new InvalidOperationException("production seed unexpected: orders=" + fastProbe.Orders.Count + " invalid=" + fastProbe.Invalid.Count);
            }
            if (includeFallback)
            {
                SeedOrders(client, fallbackHome, 1000);
                // A mixed-case .JSON extension is what triggers the compatibility fallback in ProductionOrderService.List().
                File.WriteAllText(Path.Combine(fallbackHome, "orders", "mixed.JSON"), "[]", new UTF8Encoding(false));
                var fallbackProbe = new ProductionOrderService(client, fallbackHome).ListOrders();
                if (fallbackProbe.Orders.Count != 1000 || fallbackProbe.Invalid.Count != 1)
                    throw new InvalidOperationException("fallback seed unexpected: orders=" + fallbackProbe.Orders.Count + " invalid=" + fallbackProbe.Invalid.Count);
            }
        }
        catch (Exception ex)
        {
            setupError = ex.GetType().Name + ": " + ex.Message;
        }

        if (includeProduction) plan.Add(new P01Workload("list-orders-1000-production",
            "Production Orders list: 1000 real orders/*.json + core order-list + VM LoadSnapshot", 1,
            "生产 Orders 列表数据路径（App.Core，非 UI 端到端）：ProductionOrderService.ListOrders() 读取 1,000 个真实落盘生产单 " +
            "orders/*.json，经 core order-list 一次批量 IPC 得摘要，映射为 OrderRowView，再 OrderListViewModel.LoadSnapshot() " +
            "（Card 派生 + 默认排序 + DisplayRows）。这是 OrdersPage.RefreshListAsync → BackgroundWork.Run(() => svc.ListOrders()) → " +
            "LoadSnapshot 的数据面；不含 WinUI XAML 绑定/虚拟化/渲染/合成、UI 线程调度/帧时间，也不是 UIA 窗口测量。", () =>
        {
            if (client is null) throw new InvalidOperationException(setupError);
            var service = new ProductionOrderService(client, fastHome);
            var vm = new OrderListViewModel(service, () => now);
            vm.LoadSnapshot(service.ListOrders());
            if (vm.State != OrderUiState.Loaded || vm.TotalCount != 1000 || vm.DisplayRows.Count != 1000 || vm.Invalid.Count != 0)
                throw new InvalidOperationException("production orders list unexpected state");
        }, "production-appcore"));

        if (includeFallback) plan.Add(new P01Workload("list-orders-1000-fallback-ordercheck",
            "Legacy fallback: 1000 orders via per-order core order-check + VM LoadSnapshot", 1,
            "生产路径的兼容回退（Legacy）：orders 目录含非小写 .json 扩展名时 ProductionOrderService.List() 走 ListIndividually()，" +
            "每个文件 File.ReadAllText + JsonNode.Parse + 一次 core order-check（1,000 次 IPC，非 order-list 批量），再由 " +
            "OrderListViewModel.LoadSnapshot() 派生。HEAD 的默认 OrdersPage 加载不走此路径；它只为旧核心/混合扩展名兼容保留。" +
            "不含 WinUI 渲染/合成，不是 UI 测量。异常输入文件 mixed.JSON 计入 invalid，用于确认确实进入回退。", () =>
        {
            if (client is null) throw new InvalidOperationException(setupError);
            var service = new ProductionOrderService(client, fallbackHome);
            var vm = new OrderListViewModel(service, () => now);
            vm.LoadSnapshot(service.ListOrders());
            if (vm.State != OrderUiState.Loaded || vm.TotalCount != 1000 || vm.DisplayRows.Count != 1000 || vm.Invalid.Count != 1
                || !vm.Invalid.Any(i => i.File == "mixed.JSON"))
                throw new InvalidOperationException("fallback orders list unexpected state");
        }, "fallback-ordercheck-appcore"));
    }

    private static void SeedOrders(CoreNative client, string home, int count)
    {
        var dir = Path.Combine(home, "orders");
        Directory.CreateDirectory(dir);
        for (var i = 0; i < count; i++)
        {
            var id = "po_perf-" + i.ToString("D4");
            var made = client.Call("order-new", new JsonObject
            {
                ["id"] = id,
                ["title"] = "perf order " + i.ToString("D4"),
                ["at"] = "2026-12-27T00:00:00+08:00",
                ["actor"] = "perf-harness",
                ["delivery_form"] = "longform"
            });
            if (!made.Ok || made.Result?["order"] is not JsonObject order)
                throw new InvalidOperationException("order-new seed failed for " + id + ": " + made.Error?.Code + " " + made.Error?.Message);
            var canonical = client.Call("canonical", new JsonObject { ["value"] = order.DeepClone() });
            var text = canonical.Ok ? canonical.Result?["canonical"]?.GetValue<string>() ?? "" : "";
            if (text.Length == 0)
                throw new InvalidOperationException("canonical seed failed for " + id + ": " + canonical.Error?.Code + " " + canonical.Error?.Message);
            File.WriteAllText(Path.Combine(dir, id + ".json"), text, new UTF8Encoding(false));
        }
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

internal sealed record P01PerfOptions(int Runs, int Warmups, string? OutPath, bool OrdersProduction = false, bool OrdersFallbackEvidence = false)
{
    public static P01PerfOptions Parse(string[] args)
    {
        var runs = 20;
        var warmups = 3;
        string? outPath = null;
        var ordersProduction = false;
        var ordersFallbackEvidence = false;
        for (var i = 0; i < args.Length; i++)
        {
            switch (args[i])
            {
                case "--runs": runs = int.Parse(args[++i]); break;
                case "--warmups": warmups = int.Parse(args[++i]); break;
                case "--out": outPath = args[++i]; break;
                case "--orders-production": ordersProduction = true; break;
                case "--orders-fallback-evidence": ordersFallbackEvidence = true; break;
                default: throw new ArgumentException("unknown argument: " + args[i]);
            }
        }
        if (runs < 1 || runs > 500) throw new ArgumentOutOfRangeException(nameof(runs), "runs must be 1..500");
        if (warmups < 0 || warmups > 50) throw new ArgumentOutOfRangeException(nameof(warmups), "warmups must be 0..50");
        return new P01PerfOptions(runs, warmups, outPath, ordersProduction, ordersFallbackEvidence);
    }
}

internal sealed record P01Workload(string Op, string Name, int Batch, string Description, Action Body, string Scope = "appcore");

internal sealed record P01PerfSample(
    [property: JsonPropertyName("op")] string Op,
    [property: JsonPropertyName("iteration")] int Iteration,
    [property: JsonPropertyName("duration_ms")] double DurationMs,
    [property: JsonPropertyName("ok")] bool Ok,
    [property: JsonPropertyName("error_code")] string ErrorCode);
