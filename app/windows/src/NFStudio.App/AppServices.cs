using NFStudio.App.Core;
using NFStudio.CoreClient;
using System.Diagnostics;

namespace NFStudio.App;

public static class AppServices
{
    /// <summary>只读服务快照（Q-04）：等价于 ServiceGraph.Current；保留为兼容入口。</summary>
    public static ServiceGraph Current => ServiceGraph.Current;

    private static readonly object Gate = new();
    private static readonly object EnsureTaskGate = new();
    private static Task<bool>? _ensureTask;
    private static CancellationTokenSource? _ensureCts;
    private static int _faultFailOnceUsed;

    public static ProductionWorkbench? Workbench => ServiceGraph.Current.Workbench;
    public static ProductionService? Production => ServiceGraph.Current.Production;
    public static ProjectEditor? ProjectEditor => ServiceGraph.Current.ProjectEditor;
    public static PackInstaller? PackInstaller => ServiceGraph.Current.PackInstaller;
    public static IadeWorkspaceService? IadeWorkspace => ServiceGraph.Current.IadeWorkspace;
    public static CcosService? Ccos => ServiceGraph.Current.Ccos;
    public static AgentService? Agent => ServiceGraph.Current.Agent;
    public static IncrementalService? Incremental => ServiceGraph.Current.Incremental;
    public static MigrationService? Migration => ServiceGraph.Current.Migration;
    public static DeliveryService? Delivery => ServiceGraph.Current.Delivery;
    public static ProjectValidator? Validator => ServiceGraph.Current.Validator;
    public static ProductionOrderService? Orders => ServiceGraph.Current.Orders;
    public static RecipeCardService? RecipeCards => ServiceGraph.Current.RecipeCards;
    public static RecipeUpgradeService? RecipeUpgrades => ServiceGraph.Current.RecipeUpgrades;
    public static ReflowService? Reflows => ServiceGraph.Current.Reflows;
    public static InductionService? Inductions => ServiceGraph.Current.Inductions;
    public static RecordingService? Recordings => ServiceGraph.Current.Recordings;
    public static ComboWorkbenchService? ComboWorkbenches => ServiceGraph.Current.ComboWorkbenches;
    public static DomainPackWizardService? DomainPackWizards => ServiceGraph.Current.DomainPackWizards;
    public static ReferenceImpactService? ReferenceImpacts => ServiceGraph.Current.ReferenceImpacts;
    public static PackageSourceService? PackageSources => ServiceGraph.Current.PackageSources;
    public static ObjectTypeService? ObjectTypes => ServiceGraph.Current.ObjectTypes;
    public static DatasetService? Datasets => ServiceGraph.Current.Datasets;
    public static NumberService? Numbers => ServiceGraph.Current.Numbers;
    public static MappingService? Mappings => ServiceGraph.Current.Mappings;
    public static DeliveryFormService? DeliveryForms => ServiceGraph.Current.DeliveryForms;
    public static ProjectionService? Projections => ServiceGraph.Current.Projections;
    public static CardService? Cards => ServiceGraph.Current.Cards;
    public static QaService? Qa => ServiceGraph.Current.Qa;
    public static ConsistencyService? Consistency => ServiceGraph.Current.Consistency;
    public static FormTemplateService? FormTemplates => ServiceGraph.Current.FormTemplates;
    public static StartService? Starts => ServiceGraph.Current.Starts;
    public static FormPreviewService? FormPreviews => ServiceGraph.Current.FormPreviews;
    public static InputLockService? InputLocks => ServiceGraph.Current.InputLocks;
    public static RebuildService? Rebuild => ServiceGraph.Current.Rebuild;
    public static ImpactService? Impact => ServiceGraph.Current.Impact;
    public static EnvironmentService? Environments => ServiceGraph.Current.Environments;
    public static VariablesService? Variables => ServiceGraph.Current.Variables;
    public static SlotTasksService? SlotTasks => ServiceGraph.Current.SlotTasks;
    public static CandidatesService? Candidates => ServiceGraph.Current.Candidates;
    public static AiActionsService? AiActions => ServiceGraph.Current.AiActions;
    public static ContextService? Contexts => ServiceGraph.Current.Contexts;
    public static ConstraintService? Constraints => ServiceGraph.Current.Constraints;
    public static ProviderService? Providers => ServiceGraph.Current.Providers;
    public static LocalModelService? LocalModels => ServiceGraph.Current.LocalModels;
    public static AiLedgerService? AiLedger => ServiceGraph.Current.AiLedger;
    public static OfflineTaskPackageService? OfflineTaskPackage => ServiceGraph.Current.OfflineTaskPackage;
    public static ReadingSetService? ReadingSet => ServiceGraph.Current.ReadingSet;
    public static EvidenceGapService? EvidenceGap => ServiceGraph.Current.EvidenceGap;
    public static TaskCenterService? TaskCenter => ServiceGraph.Current.TaskCenter;
    public static MyActionsService? MyActions => ServiceGraph.Current.MyActions;
    public static ProtectionLockService? ProtectionLocks => ServiceGraph.Current.ProtectionLocks;
    public static WorkspaceBundleService? WorkspaceBundles => ServiceGraph.Current.WorkspaceBundles;
    public static AssemblyViewService? AssemblyViews => ServiceGraph.Current.AssemblyViews;
    public static HumanConfirmationService? HumanConfirm => ServiceGraph.Current.HumanConfirm;
    public static RegressionService? Regression => ServiceGraph.Current.Regression;
    public static DiffService? Diff => ServiceGraph.Current.Diff;
    public static ProjectionSpecService? ProjectionSpecs => ServiceGraph.Current.ProjectionSpecs;
    public static DataStaleService? Stale => ServiceGraph.Current.Stale;
    public static PointService? Points => ServiceGraph.Current.Points;
    public static LengthService? Length => ServiceGraph.Current.Length;
    public static AiProviderConfig AiConfig { get; } = new();
    public static string? Error => ServiceGraph.Current.Error;
    /// <summary>哪一步失败：missing / abi_mismatch / exception / null on success。</summary>
    public static string? ErrorStage => ServiceGraph.Current.ErrorStage;

    /// <summary>线程安全 gate：首次初始化只发生一次；并发调用排队等同一初始化完成；失败释放锁可重试。</summary>
    public static bool Ensure() => Ensure(null);

    private static bool Ensure(CancellationTokenSource? source)
    {
        var token = source?.Token ?? default;
        if (Workbench is not null) return true;
        lock (Gate)
        {
            if (Workbench is not null) return true;
            if (token.IsCancellationRequested) return false;
            // 故障注入（测试专用）：慢核心用来验 BeginStartupAsync 的 15s 超时。
            if (int.TryParse(Environment.GetEnvironmentVariable("NFSTUDIO_FAULT_SLOW_CORE_MS"), out var slowMs) && slowMs > 0)
            {
                if (token.WaitHandle.WaitOne(slowMs)) return false;
                if (token.IsCancellationRequested) return false;
            }
            if (Environment.GetEnvironmentVariable("NFSTUDIO_FAULT_FAIL_ONCE") == "1" && Interlocked.Exchange(ref _faultFailOnceUsed, 1) == 0)
            {
                ServiceGraph.Publish(new ServiceCatalog { Error = "fault injected: NFSTUDIO_FAULT_FAIL_ONCE", ErrorStage = "fault_injected" });
                return false;
            }
            return EnsureCore(source);
        }
    }

    /// <summary>SR-20：启动/重试共享同一个在飞加载任务；超时可通过 CancelEnsure 协作取消（阶段边界检查 token，不发布已取消的加载）。</summary>
    public static Task<bool> EnsureAsync(CancellationToken cancellationToken = default)
    {
        if (Workbench is not null) return Task.FromResult(true);
        lock (EnsureTaskGate)
        {
            if (_ensureTask is null || _ensureTask.IsCompleted && (!_ensureTask.IsCompletedSuccessfully || !_ensureTask.Result))
            {
                _ensureCts?.Dispose();
                _ensureCts = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
                _ensureTask = BackgroundWork.Run(() => Ensure(_ensureCts));
            }
            return _ensureTask;
        }
    }

    /// <summary>SR-20：启动超时 → 取消在飞加载；之后重试会发起新的 EnsureAsync 而不是复用已取消任务。</summary>
    public static void CancelEnsure()
    {
        lock (EnsureTaskGate)
        {
            _ensureCts?.Cancel();
            _ensureTask = null;
        }
    }

    /// <summary>事务式全图初始化：交给 ServiceGraphBuilder 分组构造；任何一步失败都不发布半套服务。</summary>
    private static ServiceCatalog BuildServiceCatalog(CoreClient.CoreClient client) =>
        new ServiceGraphBuilder(client).Build();

    private static bool EnsureCore(CancellationTokenSource? source)
    {
        var token = source?.Token ?? default;
        var next = new ServiceCatalog();
        var total = Stopwatch.StartNew();
        StartupDiag.Mark("core_ensure_begin");
        if (token.IsCancellationRequested) return false;

        var raw = Environment.GetEnvironmentVariable("NF_CORE_DLL");
        var path = ResolveCorePath(raw);
        if (!File.Exists(path))
            return FailMissing(next, raw, path, total);

        return RunCoreLoad(path, source, total);
    }

    private static string ResolveCorePath(string? raw)
    {
        var configured = string.IsNullOrWhiteSpace(raw)
            ? Path.Combine(AppContext.BaseDirectory, "nf_app_core.dll")
            : raw;
        return configured.Trim().Trim((char)34);
    }

    private static bool RunCoreLoad(string path, CancellationTokenSource? source, Stopwatch total)
    {
        var token = source?.Token ?? default;
        var next = new ServiceCatalog();
        CoreClient.CoreClient? client = null;
        try
        {
            client = LoadCoreClient(path);
            return VerifyAbiAndPublish(client, ref next, source, total);
        }
        catch (Exception ex)
        {
            return FailException(client, next, ex, total);
        }
    }

    private static CoreClient.CoreClient LoadCoreClient(string path)
    {
        var load = Stopwatch.StartNew();
        // 外部 OCR 适配器：发布目录带 ocr/nf-ocr.exe 时自动接线（Windows 自带 OCR）；不覆盖用户显式设置。
        ConfigureOcrAdapter();
        var client = CoreClient.CoreClient.Load(path);
        StartupDiag.Mark("core_load_end", new() { ["ms"] = load.ElapsedMilliseconds });
        return client;
    }

    private static void ConfigureOcrAdapter()
    {
        if (Environment.GetEnvironmentVariable("NF_APP_OCR_CMD") is not null) return;
        var ocr = Path.Combine(AppContext.BaseDirectory, "ocr", "nf-ocr.exe");
        if (File.Exists(ocr)) Environment.SetEnvironmentVariable("NF_APP_OCR_CMD", ocr);
    }

    private static bool VerifyAbiAndPublish(CoreClient.CoreClient client, ref ServiceCatalog next, CancellationTokenSource? source, Stopwatch total)
    {
        var token = source?.Token ?? default;
        if (token.IsCancellationRequested)
        {
            AbandonCancelled(client, total);
            return false;
        }
        var abi = client.AbiVersion();
        StartupDiag.Mark("core_abi_checked", new() { ["abi"] = abi });
        if (!string.Equals(abi, "nf-app-core/1", StringComparison.Ordinal))
            return FailAbiMismatch(client, next, abi, total);

        next = BuildServiceCatalog(client);
        if (token.IsCancellationRequested)
        {
            AbandonCancelled(client, total);
            return false;
        }
        next.Error = null; next.ErrorStage = null;
        StartupDiag.Mark("core_services_ready", new() { ["ms"] = total.ElapsedMilliseconds });
        ServiceGraph.Publish(next);
        return true;
    }

    private static bool FailException(CoreClient.CoreClient? client, ServiceCatalog next, Exception ex, Stopwatch total)
    {
        try { client?.Dispose(); } catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
        next.Error = CoreUxText.Format("UxCode_AppServices_CoreLoadFailedFormat", ex.Message);
        next.ErrorStage = "exception:" + ex.GetType().Name;
        StartupDiag.Mark("core_ensure_failed", new() { ["stage"] = "exception", ["error"] = ex.GetType().Name, ["ms"] = total.ElapsedMilliseconds });
        ServiceGraph.Publish(next);
        return false;
    }

    /// <summary>SR-20：超时取消后绝不发布这次迟到的加载结果。</summary>
    private static void AbandonCancelled(IDisposable client, Stopwatch total)
    {
        client.Dispose();
        StartupDiag.Mark("core_ensure_cancelled", new() { ["ms"] = total.ElapsedMilliseconds });
    }

    private static bool FailMissing(ServiceCatalog next, string? raw, string path, Stopwatch total)
    {
        next.Error = CoreUxText.Format("UxCode_AppServices_CoreMissingFormat",
            string.IsNullOrWhiteSpace(raw) ? "" : CoreUxText.Format("UxCode_AppServices_AttemptedPathFormat", path));
        next.ErrorStage = "missing";
        StartupDiag.Mark("core_ensure_failed", new() { ["stage"] = "missing", ["ms"] = total.ElapsedMilliseconds });
        ServiceGraph.Publish(next);
        return false;
    }

    private static bool FailAbiMismatch(IDisposable client, ServiceCatalog next, string abi, Stopwatch total)
    {
        client.Dispose();
        next.Error = CoreUxText.Format("UxCode_AppServices_AbiMismatchFormat", abi);
        next.ErrorStage = "abi_mismatch";
        StartupDiag.Mark("core_ensure_failed", new() { ["stage"] = "abi_mismatch", ["abi"] = abi });
        ServiceGraph.Publish(next);
        return false;
    }
}
