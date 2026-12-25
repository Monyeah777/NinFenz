using System.Collections.Concurrent;
using NFStudio.App;

namespace NFStudio.App.Core.Tests;

/// <summary>A-01：真实多线程并发读/发布回归（直接编译 App 组合根源码，跑真实 ServiceGraph/AppServices）。</summary>
internal static class ServiceGraphConcurrencyTests
{
    private const int ServiceCount = 61;

    // 每次访问一个属性就是一次独立的 Volatile.Read(ref _catalog)：并发发布期间它必须是完整的一代对象。
    private static readonly Func<ServiceGraph, object?>[] CurrentGetters =
    {
        g => g.Workbench,
        g => g.Production,
        g => g.ProjectEditor,
        g => g.PackInstaller,
        g => g.IadeWorkspace,
        g => g.Ccos,
        g => g.Agent,
        g => g.Incremental,
        g => g.Migration,
        g => g.Delivery,
        g => g.Validator,
        g => g.Orders,
        g => g.RecipeCards,
        g => g.RecipeUpgrades,
        g => g.Reflows,
        g => g.Inductions,
        g => g.Recordings,
        g => g.ComboWorkbenches,
        g => g.DomainPackWizards,
        g => g.ReferenceImpacts,
        g => g.PackageSources,
        g => g.ObjectTypes,
        g => g.Datasets,
        g => g.Numbers,
        g => g.Mappings,
        g => g.DeliveryForms,
        g => g.Projections,
        g => g.Cards,
        g => g.Qa,
        g => g.Consistency,
        g => g.FormTemplates,
        g => g.Starts,
        g => g.FormPreviews,
        g => g.InputLocks,
        g => g.Rebuild,
        g => g.Impact,
        g => g.Environments,
        g => g.Variables,
        g => g.SlotTasks,
        g => g.Candidates,
        g => g.AiActions,
        g => g.Contexts,
        g => g.Constraints,
        g => g.Providers,
        g => g.LocalModels,
        g => g.AiLedger,
        g => g.OfflineTaskPackage,
        g => g.ReadingSet,
        g => g.EvidenceGap,
        g => g.TaskCenter,
        g => g.MyActions,
        g => g.ProtectionLocks,
        g => g.WorkspaceBundles,
        g => g.AssemblyViews,
        g => g.HumanConfirm,
        g => g.Regression,
        g => g.Diff,
        g => g.ProjectionSpecs,
        g => g.Stale,
        g => g.Points,
        g => g.Length,
    };

    private static readonly string[] PropertyNames =
    {
        "Workbench",
        "Production",
        "ProjectEditor",
        "PackInstaller",
        "IadeWorkspace",
        "Ccos",
        "Agent",
        "Incremental",
        "Migration",
        "Delivery",
        "Validator",
        "Orders",
        "RecipeCards",
        "RecipeUpgrades",
        "Reflows",
        "Inductions",
        "Recordings",
        "ComboWorkbenches",
        "DomainPackWizards",
        "ReferenceImpacts",
        "PackageSources",
        "ObjectTypes",
        "Datasets",
        "Numbers",
        "Mappings",
        "DeliveryForms",
        "Projections",
        "Cards",
        "Qa",
        "Consistency",
        "FormTemplates",
        "Starts",
        "FormPreviews",
        "InputLocks",
        "Rebuild",
        "Impact",
        "Environments",
        "Variables",
        "SlotTasks",
        "Candidates",
        "AiActions",
        "Contexts",
        "Constraints",
        "Providers",
        "LocalModels",
        "AiLedger",
        "OfflineTaskPackage",
        "ReadingSet",
        "EvidenceGap",
        "TaskCenter",
        "MyActions",
        "ProtectionLocks",
        "WorkspaceBundles",
        "AssemblyViews",
        "HumanConfirm",
        "Regression",
        "Diff",
        "ProjectionSpecs",
        "Stale",
        "Points",
        "Length",
    };

    public static void Run(Action<bool, string> check)
    {
        var initial = ServiceGraph.Snapshot();
        var tempHome = Path.Combine(AppContext.BaseDirectory, "nf-servicegraph-race-" + Guid.NewGuid().ToString("N"));
        var previousHome = Environment.GetEnvironmentVariable("NFSTUDIO_HOME");
        try
        {
            Environment.SetEnvironmentVariable("NFSTUDIO_HOME", tempHome);
            Directory.CreateDirectory(tempHome);
            // 用生产 ServiceGraphBuilder 组出两代完整 catalog；client 传 null 即可（构造函数只保存引用）。
            var generationA = new ServiceGraphBuilder(null!).Build();
            var generationB = new ServiceGraphBuilder(null!).Build();
            generationA.Error = "generation-A";
            generationA.ErrorStage = "stage-A";
            generationB.Error = "generation-B";
            generationB.ErrorStage = "stage-B";

            var aValues = Values(generationA);
            var bValues = Values(generationB);
            var complete = aValues.All(v => v is not null) && bValues.All(v => v is not null);
            check(complete, "ServiceGraphBuilder populates all 61 services for both generations");
            check(Enumerable.Range(0, ServiceCount).All(i => !ReferenceEquals(aValues[i], bValues[i])), "generation A/B hold distinct service instances");

            ServiceGraph.Publish(generationA);
            var published = ServiceGraph.Snapshot();
            var publishedValues = Values(published);
            check(ReferenceEquals(published, generationA) && Enumerable.Range(0, ServiceCount).All(i => ReferenceEquals(publishedValues[i], aValues[i])),
                "atomic publish exposes generation A as one whole graph");

            RunRace(check, generationA, generationB, aValues, bValues);

            // 失败快照（A-01 fail-closed）：整体替换为空服务集 + Error/ErrorStage，之后可再次发布恢复。
            var failClosed = new ServiceCatalog { Error = "fault injected", ErrorStage = "fault_injected" };
            ServiceGraph.Publish(failClosed);
            var failed = ServiceGraph.Snapshot();
            var failedValues = Values(failed);
            check(ReferenceEquals(failed, failClosed) && failedValues.All(v => v is null) && failed.Error == "fault injected" && failed.ErrorStage == "fault_injected",
                "failure publish is a whole fail-closed snapshot (no partial services)");
            ServiceGraph.Publish(generationB);
            var recovered = ServiceGraph.Snapshot();
            check(ReferenceEquals(recovered, generationB) && Values(recovered).All(v => v is not null), "publish after failure recovers the whole graph");
        }
        catch (Exception ex)
        {
            check(false, "ServiceGraph concurrency test threw: " + ex.GetType().Name + ": " + ex.Message);
        }
        finally
        {
            ServiceGraph.Publish(initial);
            Environment.SetEnvironmentVariable("NFSTUDIO_HOME", previousHome);
            try { if (Directory.Exists(tempHome)) Directory.Delete(tempHome, true); } catch { }
        }
    }

    private static void RunRace(Action<bool, string> check, ServiceCatalog generationA, ServiceCatalog generationB, object?[] aValues, object?[] bValues)
    {
        const int readerCount = 4;
        const long minSnapshotReads = 20_000;
        using var start = new ManualResetEventSlim(false);
        var errors = new ConcurrentQueue<string>();
        var failed = 0;
        var stop = 0;
        var activeReaders = 0;
        long snapshotReads = 0;
        long currentReads = 0;
        long publishes = 0;

        void Fail(string message)
        {
            if (Interlocked.Exchange(ref failed, 1) == 0) errors.Enqueue(message);
        }

        var threads = new List<Thread>();
        for (var readerIndex = 0; readerIndex < readerCount; readerIndex++)
        {
            var reader = new Thread(() =>
            {
                try
                {
                    start.Wait();
                    Interlocked.Increment(ref activeReaders);
                    while (Volatile.Read(ref stop) == 0 && Volatile.Read(ref failed) == 0)
                    {
                        var graph = ServiceGraph.Current;
                        for (var i = 0; i < ServiceCount; i++)
                        {
                            var value = CurrentGetters[i](graph);
                            if (value is null || (!ReferenceEquals(value, aValues[i]) && !ReferenceEquals(value, bValues[i])))
                            {
                                Fail("ServiceGraph.Current." + PropertyNames[i] + " observed a half/torn value");
                                break;
                            }
                        }
                        if (Volatile.Read(ref failed) != 0) break;

                        // 一次原子捕获整张图：同一快照里 61 个服务 + Error/ErrorStage 必须全部来自同一代。
                        var snapshot = ServiceGraph.Snapshot();
                        var values = Values(snapshot);
                        var matchesA = true;
                        var matchesB = true;
                        for (var i = 0; i < ServiceCount; i++)
                        {
                            if (!ReferenceEquals(values[i], aValues[i])) matchesA = false;
                            if (!ReferenceEquals(values[i], bValues[i])) matchesB = false;
                            if (values[i] is null) { Fail("snapshot." + PropertyNames[i] + " was null (half set)"); break; }
                        }
                        var generationAOk = matchesA && snapshot.Error == "generation-A" && snapshot.ErrorStage == "stage-A";
                        var generationBOk = matchesB && snapshot.Error == "generation-B" && snapshot.ErrorStage == "stage-B";
                        if (!generationAOk && !generationBOk)
                        {
                            Fail("ServiceGraph.Snapshot() mixed services or error fields across generations");
                            break;
                        }
                        Interlocked.Increment(ref snapshotReads);
                        Interlocked.Add(ref currentReads, ServiceCount);
                    }
                }
                catch (Exception ex)
                {
                    Fail("reader threw " + ex.GetType().Name + ": " + ex.Message);
                }
            }) { IsBackground = true, Name = "ServiceGraphRaceReader" + readerIndex };
            threads.Add(reader);
        }

        var publisher = new Thread(() =>
        {
            try
            {
                start.Wait();
                while (Volatile.Read(ref activeReaders) < readerCount && Volatile.Read(ref failed) == 0) Thread.SpinWait(10);
                var round = 0;
                while (Volatile.Read(ref failed) == 0 && Interlocked.Read(ref snapshotReads) < minSnapshotReads)
                {
                    ServiceGraph.Publish((round++ & 1) == 0 ? generationB : generationA);
                    Interlocked.Increment(ref publishes);
                }
            }
            catch (Exception ex)
            {
                Fail("publisher threw " + ex.GetType().Name + ": " + ex.Message);
            }
            finally
            {
                Volatile.Write(ref stop, 1);
            }
        }) { IsBackground = true, Name = "ServiceGraphRacePublisher" };
        threads.Add(publisher);

        foreach (var thread in threads) thread.Start();
        start.Set();
        foreach (var thread in threads)
        {
            if (!thread.Join(TimeSpan.FromSeconds(60)))
            {
                Fail("thread did not finish within 60s: " + thread.Name);
                Volatile.Write(ref stop, 1);
            }
        }

        check(Volatile.Read(ref failed) == 0, "ServiceGraph concurrent publish/read: " + string.Join(" | ", errors.Take(4)));
        check(Interlocked.Read(ref snapshotReads) >= minSnapshotReads, "race readers completed enough snapshots: " + Interlocked.Read(ref snapshotReads));
        check(Volatile.Read(ref activeReaders) == readerCount, "all reader threads ran: " + Volatile.Read(ref activeReaders));
        check(Interlocked.Read(ref publishes) >= 100, "publisher published while readers ran: " + Interlocked.Read(ref publishes));
        check(Interlocked.Read(ref currentReads) >= minSnapshotReads * ServiceCount, "ServiceGraph.Current property reads completed: " + Interlocked.Read(ref currentReads));
        Console.WriteLine("A-01 ServiceGraph race: readers=" + readerCount + " snapshots=" + Interlocked.Read(ref snapshotReads) + " currentPropertyReads=" + Interlocked.Read(ref currentReads) + " publishes=" + Interlocked.Read(ref publishes));
    }

    private static object?[] Values(ServiceCatalog c) => new object?[]
    {
        c.Workbench,
        c.Production,
        c.ProjectEditor,
        c.PackInstaller,
        c.IadeWorkspace,
        c.Ccos,
        c.Agent,
        c.Incremental,
        c.Migration,
        c.Delivery,
        c.Validator,
        c.Orders,
        c.RecipeCards,
        c.RecipeUpgrades,
        c.Reflows,
        c.Inductions,
        c.Recordings,
        c.ComboWorkbenches,
        c.DomainPackWizards,
        c.ReferenceImpacts,
        c.PackageSources,
        c.ObjectTypes,
        c.Datasets,
        c.Numbers,
        c.Mappings,
        c.DeliveryForms,
        c.Projections,
        c.Cards,
        c.Qa,
        c.Consistency,
        c.FormTemplates,
        c.Starts,
        c.FormPreviews,
        c.InputLocks,
        c.Rebuild,
        c.Impact,
        c.Environments,
        c.Variables,
        c.SlotTasks,
        c.Candidates,
        c.AiActions,
        c.Contexts,
        c.Constraints,
        c.Providers,
        c.LocalModels,
        c.AiLedger,
        c.OfflineTaskPackage,
        c.ReadingSet,
        c.EvidenceGap,
        c.TaskCenter,
        c.MyActions,
        c.ProtectionLocks,
        c.WorkspaceBundles,
        c.AssemblyViews,
        c.HumanConfirm,
        c.Regression,
        c.Diff,
        c.ProjectionSpecs,
        c.Stale,
        c.Points,
        c.Length,
    };
}
