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

    /// <summary>事务式全图初始化：局部构造全部成功后才一次性发布；失败释放 client、绝不留半套服务。</summary>
    private static ServiceCatalog BuildServiceCatalog(CoreClient.CoreClient client)
    {
        var next = new ServiceCatalog();
            // 局部构造：任何一步抛异常都不会把半套服务留在静态面上。
            var production = new ProductionService(client);
            var workbench = new ProductionWorkbench(production);
            var editor = new ProjectEditor(client);
            var installer = new PackInstaller(client);
            var home = HomePaths.DataHome();
            // SR-11：在核心第一次可能生成回执私钥之前先收紧 iade/keys 目录 ACL；新文件继承受限 ACL。
            IadeSigningService.HardenKeyDirectory(home);
            var iadeWorkspace = new IadeWorkspaceService(client, home);
            var ccos = new CcosService(client);
            var agent = new AgentService(client);
            var incremental = new IncrementalService(client);
            var migration = new MigrationService(client);
            var delivery = new DeliveryService(new ProductionService(client));
            var validator = new ProjectValidator(client);
            var orders = new ProductionOrderService(client, home);
            var recipeCards = new RecipeCardService(client, home);
            var recipeUpgrades = new RecipeUpgradeService(client, home);
            var reflows = new ReflowService(client, home);
            var inductions = new InductionService(client, home);
            var recordings = new RecordingService(client, home);
            var comboWorkbenches = new ComboWorkbenchService(home);
            var domainPackWizards = new DomainPackWizardService(home);
            var referenceImpacts = new ReferenceImpactService(client, home);
            var packageSources = new PackageSourceService(client, home);
            var objectTypes = new ObjectTypeService(client, home);
            var datasets = new DatasetService(client, home);
            var numbers = new NumberService(client, home);
            var mappings = new MappingService(client, home);
            var deliveryForms = new DeliveryFormService(client, home);
        var projections = new ProjectionService(client, home);
        var cards = new CardService(client, home);
        var qa = new QaService(client, home);
        var consistency = new ConsistencyService(client, home);
        var formTemplates = new FormTemplateService(client, home);
        var starts = new StartService(client, home);
        var formPreviews = new FormPreviewService(client, home);
        var inputLocks = new InputLockService(client, home);
        var rebuild = new RebuildService(client, home);
        var impact = new ImpactService(client, home);
        var environment = new EnvironmentService(client, home);
        var variables = new VariablesService(client, home);
        var slotTasks = new SlotTasksService(client, home);
        var candidates = new CandidatesService(client, home);
        var aiActions = new AiActionsService(client, home);
        var contexts = new ContextService(client, home);
        var constraints = new ConstraintService(client, home);
        var providers = new ProviderService(client, home);
        var localModels = new LocalModelService(client, home);
        var aiLedger = new AiLedgerService(client, home);
        var offlineTaskPackage = new OfflineTaskPackageService(client, home);
        var readingSet = new ReadingSetService(client, home);
        var evidenceGap = new EvidenceGapService(client, home);
        var taskCenter = new TaskCenterService(client, home);
        var myActions = new MyActionsService(client, home);
        var protectionLocks = new ProtectionLockService(client, home);
        var workspaceBundles = new WorkspaceBundleService(client, home);
        var regression = new RegressionService(client, home);
        var diff = new DiffService(client, home);
        var projectionSpecs = new ProjectionSpecService(client, home);
            var stale = new DataStaleService(client, home);
            var points = new PointService(client, home);
            var length = new LengthService(client, home);
            // 一次性发布（读者要么看到全部为 null，要么看到完整服务图）。
            next.Production = production; next.Workbench = workbench; next.ProjectEditor = editor; next.PackInstaller = installer;
            next.IadeWorkspace = iadeWorkspace; next.Ccos = ccos; next.Agent = agent;
            next.Incremental = incremental; next.Migration = migration; next.Delivery = delivery; next.Validator = validator;
            next.Orders = orders;
            next.RecipeCards = recipeCards;
            next.RecipeUpgrades = recipeUpgrades;
            next.Reflows = reflows;
            next.Inductions = inductions;
            next.Recordings = recordings;
            next.ComboWorkbenches = comboWorkbenches;
            next.DomainPackWizards = domainPackWizards;
            next.ReferenceImpacts = referenceImpacts;
            next.PackageSources = packageSources;
            next.ObjectTypes = objectTypes;
            next.Datasets = datasets;
            next.Numbers = numbers;
            next.Mappings = mappings;
            next.DeliveryForms = deliveryForms;
        next.Projections = projections;
        next.Cards = cards;
        next.Qa = qa;
        next.Consistency = consistency;
        next.FormTemplates = formTemplates;
        next.Starts = starts;
        next.FormPreviews = formPreviews;
        next.InputLocks = inputLocks;
        next.Rebuild = rebuild;
        next.Impact = impact;
        next.Environments = environment;
        next.Variables = variables;
        next.SlotTasks = slotTasks;
        next.Candidates = candidates;
        next.AiActions = aiActions;
        next.Contexts = contexts;
        next.Constraints = constraints;
        next.Providers = providers;
        next.LocalModels = localModels;
        next.AiLedger = aiLedger;
        next.OfflineTaskPackage = offlineTaskPackage;
        next.ReadingSet = readingSet;
        next.EvidenceGap = evidenceGap;
        next.TaskCenter = taskCenter;
        next.MyActions = myActions;
        next.ProtectionLocks = protectionLocks;
        next.WorkspaceBundles = workspaceBundles;
        next.AssemblyViews = new AssemblyViewService(client, home);
        var humanConfirm = new HumanConfirmationService(client, home);
        next.HumanConfirm = humanConfirm;
        next.Regression = regression;
        next.Diff = diff;
        next.ProjectionSpecs = projectionSpecs;
            next.Stale = stale;
            next.Points = points;
            next.Length = length;

        return next;
    }

    private static bool EnsureCore(CancellationTokenSource? source)
    {
        var token = source?.Token ?? default;
        var next = new ServiceCatalog();
        var total = Stopwatch.StartNew();
        StartupDiag.Mark("core_ensure_begin");
        if (token.IsCancellationRequested) return false;
        var raw = Environment.GetEnvironmentVariable("NF_CORE_DLL");
        var path = (string.IsNullOrWhiteSpace(raw) ? Path.Combine(AppContext.BaseDirectory, "nf_app_core.dll") : raw).Trim().Trim('"');
        if (!File.Exists(path))
            return FailMissing(next, raw, path, total);

        CoreClient.CoreClient? client = null;
        try
        {
            var load = Stopwatch.StartNew();
            // 外部 OCR 适配器：发布目录带 ocr/nf-ocr.exe 时自动接线（Windows 自带 OCR）；不覆盖用户显式设置。
            if (Environment.GetEnvironmentVariable("NF_APP_OCR_CMD") is null)
            {
                var ocr = Path.Combine(AppContext.BaseDirectory, "ocr", "nf-ocr.exe");
                if (File.Exists(ocr)) Environment.SetEnvironmentVariable("NF_APP_OCR_CMD", ocr);
            }
            client = CoreClient.CoreClient.Load(path);
            StartupDiag.Mark("core_load_end", new() { ["ms"] = load.ElapsedMilliseconds });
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
        catch (Exception ex)
        {
            try { client?.Dispose(); } catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
            next.Error = "加载核心失败：" + ex.Message;
            next.ErrorStage = "exception:" + ex.GetType().Name;
            StartupDiag.Mark("core_ensure_failed", new() { ["stage"] = "exception", ["error"] = ex.GetType().Name, ["ms"] = total.ElapsedMilliseconds });
            ServiceGraph.Publish(next);
            return false;
        }
    }

    /// <summary>SR-20：超时取消后绝不发布这次迟到的加载结果。</summary>
    private static void AbandonCancelled(IDisposable client, Stopwatch total)
    {
        client.Dispose();
        StartupDiag.Mark("core_ensure_cancelled", new() { ["ms"] = total.ElapsedMilliseconds });
    }

    private static bool FailMissing(ServiceCatalog next, string? raw, string path, Stopwatch total)
    {
        next.Error = "找不到 nf_app_core.dll；请设置 NF_CORE_DLL 或放到程序目录。" + (string.IsNullOrWhiteSpace(raw) ? "" : "（尝试路径：" + path + "）");
        next.ErrorStage = "missing";
        StartupDiag.Mark("core_ensure_failed", new() { ["stage"] = "missing", ["ms"] = total.ElapsedMilliseconds });
        ServiceGraph.Publish(next);
        return false;
    }

    private static bool FailAbiMismatch(IDisposable client, ServiceCatalog next, string abi, Stopwatch total)
    {
        client.Dispose();
        next.Error = "核心 ABI 不匹配：" + abi + "（期望 nf-app-core/1）；请用与端壳同批构建的 nf_app_core.dll。";
        next.ErrorStage = "abi_mismatch";
        StartupDiag.Mark("core_ensure_failed", new() { ["stage"] = "abi_mismatch", ["abi"] = abi });
        ServiceGraph.Publish(next);
        return false;
    }
}
