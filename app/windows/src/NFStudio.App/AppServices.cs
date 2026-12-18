using NFStudio.App.Core;
using NFStudio.CoreClient;
using System.Diagnostics;

namespace NFStudio.App;

public static class AppServices
{
    private static readonly object Gate = new();
    private static int _faultFailOnceUsed;

    public static ProductionWorkbench? Workbench { get; private set; }
    public static ProductionService? Production { get; private set; }
    public static ProjectEditor? ProjectEditor { get; private set; }
    public static PackInstaller? PackInstaller { get; private set; }
    public static IadeReceiptService? Iade { get; private set; }
    public static IadeWorkspaceService? IadeWorkspace { get; private set; }
    public static CcosService? Ccos { get; private set; }
    public static AgentService? Agent { get; private set; }
    public static IncrementalService? Incremental { get; private set; }
    public static MigrationService? Migration { get; private set; }
    public static DeliveryService? Delivery { get; private set; }
    public static ProjectValidator? Validator { get; private set; }
    public static ProductionOrderService? Orders { get; private set; }
    public static RecipeCardService? RecipeCards { get; private set; }
    public static RecipeUpgradeService? RecipeUpgrades { get; private set; }
    public static ReflowService? Reflows { get; private set; }
    public static InductionService? Inductions { get; private set; }
    public static RecordingService? Recordings { get; private set; }
    public static ComboWorkbenchService? ComboWorkbenches { get; private set; }
    public static DomainPackWizardService? DomainPackWizards { get; private set; }
    public static ReferenceImpactService? ReferenceImpacts { get; private set; }
    public static PackageSourceService? PackageSources { get; private set; }
    public static ObjectTypeService? ObjectTypes { get; private set; }
    public static DatasetService? Datasets { get; private set; }
    public static NumberService? Numbers { get; private set; }
    public static MappingService? Mappings { get; private set; }
    public static DeliveryFormService? DeliveryForms { get; private set; }
    public static ProjectionService? Projections { get; private set; }
    public static CardService? Cards { get; private set; }
    public static QaService? Qa { get; private set; }
    public static ConsistencyService? Consistency { get; private set; }
    public static FormTemplateService? FormTemplates { get; private set; }
    public static StartService? Starts { get; private set; }
    public static FormPreviewService? FormPreviews { get; private set; }
    public static InputLockService? InputLocks { get; private set; }
    public static RebuildService? Rebuild { get; private set; }
    public static ImpactService? Impact { get; private set; }
    public static EnvironmentService? Environment { get; private set; }
    public static VariablesService? Variables { get; private set; }
    public static SlotTasksService? SlotTasks { get; private set; }
    public static CandidatesService? Candidates { get; private set; }
    public static AiActionsService? AiActions { get; private set; }
    public static ContextService? Contexts { get; private set; }
    public static ConstraintService? Constraints { get; private set; }
    public static ProviderService? Providers { get; private set; }
    public static LocalModelService? LocalModels { get; private set; }
    public static AiLedgerService? AiLedger { get; private set; }
    public static OfflineTaskPackageService? OfflineTaskPackage { get; private set; }
    public static ReadingSetService? ReadingSet { get; private set; }
    public static EvidenceGapService? EvidenceGap { get; private set; }
    public static TaskCenterService? TaskCenter { get; private set; }
    public static MyActionsService? MyActions { get; private set; }
    public static ProtectionLockService? ProtectionLocks { get; private set; }
    public static WorkspaceBundleService? WorkspaceBundles { get; private set; }
    public static AssemblyViewService? AssemblyViews { get; private set; }
    public static HumanConfirmationService? HumanConfirm { get; private set; }
    public static RegressionService? Regression { get; private set; }
    public static DiffService? Diff { get; private set; }
    public static ProjectionSpecService? ProjectionSpecs { get; private set; }
    public static DataStaleService? Stale { get; private set; }
    public static PointService? Points { get; private set; }
    public static LengthService? Length { get; private set; }
    public static AiProviderConfig AiConfig { get; } = new();
    public static string? Error { get; private set; }
    /// <summary>哪一步失败：missing / abi_mismatch / exception / null on success。</summary>
    public static string? ErrorStage { get; private set; }

    /// <summary>线程安全 gate：首次初始化只发生一次；并发调用排队等同一初始化完成；失败释放锁可重试。</summary>
    public static bool Ensure()
    {
        if (Workbench is not null) return true;
        lock (Gate)
        {
            if (Workbench is not null) return true;
            // 故障注入（测试专用）：慢核心用来验 BeginStartupAsync 的 15s 超时。
            if (int.TryParse(Environment.GetEnvironmentVariable("NFSTUDIO_FAULT_SLOW_CORE_MS"), out var slowMs) && slowMs > 0)
                Thread.Sleep(slowMs);
            if (Environment.GetEnvironmentVariable("NFSTUDIO_FAULT_FAIL_ONCE") == "1" && Interlocked.Exchange(ref _faultFailOnceUsed, 1) == 0)
            {
                Error = "fault injected: NFSTUDIO_FAULT_FAIL_ONCE";
                ErrorStage = "fault_injected";
                return false;
            }
            return EnsureCore();
        }
    }

    /// <summary>事务式全图初始化：局部构造全部成功后才一次性发布；失败释放 client、绝不留半套服务。</summary>
    private static bool EnsureCore()
    {
        var total = Stopwatch.StartNew();
        StartupDiag.Mark("core_ensure_begin");
        var raw = Environment.GetEnvironmentVariable("NF_CORE_DLL");
        var path = (string.IsNullOrWhiteSpace(raw) ? Path.Combine(AppContext.BaseDirectory, "nf_app_core.dll") : raw).Trim().Trim('"');
        if (!File.Exists(path))
        {
            Error = "找不到 nf_app_core.dll；请设置 NF_CORE_DLL 或放到程序目录。" + (string.IsNullOrWhiteSpace(raw) ? "" : "（尝试路径：" + path + "）");
            ErrorStage = "missing";
            StartupDiag.Mark("core_ensure_failed", new() { ["stage"] = "missing", ["ms"] = total.ElapsedMilliseconds });
            return false;
        }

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
            var abi = client.AbiVersion();
            StartupDiag.Mark("core_abi_checked", new() { ["abi"] = abi });
            if (!string.Equals(abi, "nf-app-core/1", StringComparison.Ordinal))
            {
                client.Dispose();
                client = null;
                Error = "核心 ABI 不匹配：" + abi + "（期望 nf-app-core/1）；请用与端壳同批构建的 nf_app_core.dll。";
                ErrorStage = "abi_mismatch";
                StartupDiag.Mark("core_ensure_failed", new() { ["stage"] = "abi_mismatch", ["abi"] = abi });
                return false;
            }
            // 局部构造：任何一步抛异常都不会把半套服务留在静态面上。
            var production = new ProductionService(client);
            var workbench = new ProductionWorkbench(production);
            var editor = new ProjectEditor(client);
            var installer = new PackInstaller(client);
            var home = HomePaths.DataHome();
            var iade = new IadeReceiptService(home);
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
            Production = production; Workbench = workbench; ProjectEditor = editor; PackInstaller = installer;
            Iade = iade; IadeWorkspace = iadeWorkspace; Ccos = ccos; Agent = agent;
            Incremental = incremental; Migration = migration; Delivery = delivery; Validator = validator;
            Orders = orders;
            RecipeCards = recipeCards;
            RecipeUpgrades = recipeUpgrades;
            Reflows = reflows;
            Inductions = inductions;
            Recordings = recordings;
            ComboWorkbenches = comboWorkbenches;
            DomainPackWizards = domainPackWizards;
            ReferenceImpacts = referenceImpacts;
            PackageSources = packageSources;
            ObjectTypes = objectTypes;
            Datasets = datasets;
            Numbers = numbers;
            Mappings = mappings;
            DeliveryForms = deliveryForms;
        Projections = projections;
        Cards = cards;
        Qa = qa;
        Consistency = consistency;
        FormTemplates = formTemplates;
        Starts = starts;
        FormPreviews = formPreviews;
        InputLocks = inputLocks;
        Rebuild = rebuild;
        Impact = impact;
        Environment = environment;
        Variables = variables;
        SlotTasks = slotTasks;
        Candidates = candidates;
        AiActions = aiActions;
        Contexts = contexts;
        Constraints = constraints;
        Providers = providers;
        LocalModels = localModels;
        AiLedger = aiLedger;
        OfflineTaskPackage = offlineTaskPackage;
        ReadingSet = readingSet;
        EvidenceGap = evidenceGap;
        TaskCenter = taskCenter;
        MyActions = myActions;
        ProtectionLocks = protectionLocks;
        WorkspaceBundles = workspaceBundles;
        AssemblyViews = new AssemblyViewService(client, home);
        var humanConfirm = new HumanConfirmationService(client, home);
        HumanConfirm = humanConfirm;
        Regression = regression;
        Diff = diff;
        ProjectionSpecs = projectionSpecs;
            Stale = stale;
            Points = points;
            Length = length;
            Error = null; ErrorStage = null;
            StartupDiag.Mark("core_services_ready", new() { ["ms"] = total.ElapsedMilliseconds });
            return true;
        }
        catch (Exception ex)
        {
            try { client?.Dispose(); } catch { }
            Error = "加载核心失败：" + ex.Message;
            ErrorStage = "exception:" + ex.GetType().Name;
            StartupDiag.Mark("core_ensure_failed", new() { ["stage"] = "exception", ["error"] = ex.GetType().Name, ["ms"] = total.ElapsedMilliseconds });
            return false;
        }
    }
}
