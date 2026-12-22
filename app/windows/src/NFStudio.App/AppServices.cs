using NFStudio.App.Core;
using NFStudio.CoreClient;
using System.Diagnostics;

namespace NFStudio.App;

public static class AppServices
{
    /// <summary>只读服务快照（Q-04）：等价于 ServiceGraph.Current；保留为兼容入口。</summary>
    public static ServiceGraph Current => ServiceGraph.Current;

    private static readonly object Gate = new();
    private static int _faultFailOnceUsed;

    public static ProductionWorkbench? Workbench { get => ServiceGraph.Current.Workbench; private set => ServiceGraph.Current.Workbench = value; }
    public static ProductionService? Production { get => ServiceGraph.Current.Production; private set => ServiceGraph.Current.Production = value; }
    public static ProjectEditor? ProjectEditor { get => ServiceGraph.Current.ProjectEditor; private set => ServiceGraph.Current.ProjectEditor = value; }
    public static PackInstaller? PackInstaller { get => ServiceGraph.Current.PackInstaller; private set => ServiceGraph.Current.PackInstaller = value; }
    public static IadeWorkspaceService? IadeWorkspace { get => ServiceGraph.Current.IadeWorkspace; private set => ServiceGraph.Current.IadeWorkspace = value; }
    public static CcosService? Ccos { get => ServiceGraph.Current.Ccos; private set => ServiceGraph.Current.Ccos = value; }
    public static AgentService? Agent { get => ServiceGraph.Current.Agent; private set => ServiceGraph.Current.Agent = value; }
    public static IncrementalService? Incremental { get => ServiceGraph.Current.Incremental; private set => ServiceGraph.Current.Incremental = value; }
    public static MigrationService? Migration { get => ServiceGraph.Current.Migration; private set => ServiceGraph.Current.Migration = value; }
    public static DeliveryService? Delivery { get => ServiceGraph.Current.Delivery; private set => ServiceGraph.Current.Delivery = value; }
    public static ProjectValidator? Validator { get => ServiceGraph.Current.Validator; private set => ServiceGraph.Current.Validator = value; }
    public static ProductionOrderService? Orders { get => ServiceGraph.Current.Orders; private set => ServiceGraph.Current.Orders = value; }
    public static RecipeCardService? RecipeCards { get => ServiceGraph.Current.RecipeCards; private set => ServiceGraph.Current.RecipeCards = value; }
    public static RecipeUpgradeService? RecipeUpgrades { get => ServiceGraph.Current.RecipeUpgrades; private set => ServiceGraph.Current.RecipeUpgrades = value; }
    public static ReflowService? Reflows { get => ServiceGraph.Current.Reflows; private set => ServiceGraph.Current.Reflows = value; }
    public static InductionService? Inductions { get => ServiceGraph.Current.Inductions; private set => ServiceGraph.Current.Inductions = value; }
    public static RecordingService? Recordings { get => ServiceGraph.Current.Recordings; private set => ServiceGraph.Current.Recordings = value; }
    public static ComboWorkbenchService? ComboWorkbenches { get => ServiceGraph.Current.ComboWorkbenches; private set => ServiceGraph.Current.ComboWorkbenches = value; }
    public static DomainPackWizardService? DomainPackWizards { get => ServiceGraph.Current.DomainPackWizards; private set => ServiceGraph.Current.DomainPackWizards = value; }
    public static ReferenceImpactService? ReferenceImpacts { get => ServiceGraph.Current.ReferenceImpacts; private set => ServiceGraph.Current.ReferenceImpacts = value; }
    public static PackageSourceService? PackageSources { get => ServiceGraph.Current.PackageSources; private set => ServiceGraph.Current.PackageSources = value; }
    public static ObjectTypeService? ObjectTypes { get => ServiceGraph.Current.ObjectTypes; private set => ServiceGraph.Current.ObjectTypes = value; }
    public static DatasetService? Datasets { get => ServiceGraph.Current.Datasets; private set => ServiceGraph.Current.Datasets = value; }
    public static NumberService? Numbers { get => ServiceGraph.Current.Numbers; private set => ServiceGraph.Current.Numbers = value; }
    public static MappingService? Mappings { get => ServiceGraph.Current.Mappings; private set => ServiceGraph.Current.Mappings = value; }
    public static DeliveryFormService? DeliveryForms { get => ServiceGraph.Current.DeliveryForms; private set => ServiceGraph.Current.DeliveryForms = value; }
    public static ProjectionService? Projections { get => ServiceGraph.Current.Projections; private set => ServiceGraph.Current.Projections = value; }
    public static CardService? Cards { get => ServiceGraph.Current.Cards; private set => ServiceGraph.Current.Cards = value; }
    public static QaService? Qa { get => ServiceGraph.Current.Qa; private set => ServiceGraph.Current.Qa = value; }
    public static ConsistencyService? Consistency { get => ServiceGraph.Current.Consistency; private set => ServiceGraph.Current.Consistency = value; }
    public static FormTemplateService? FormTemplates { get => ServiceGraph.Current.FormTemplates; private set => ServiceGraph.Current.FormTemplates = value; }
    public static StartService? Starts { get => ServiceGraph.Current.Starts; private set => ServiceGraph.Current.Starts = value; }
    public static FormPreviewService? FormPreviews { get => ServiceGraph.Current.FormPreviews; private set => ServiceGraph.Current.FormPreviews = value; }
    public static InputLockService? InputLocks { get => ServiceGraph.Current.InputLocks; private set => ServiceGraph.Current.InputLocks = value; }
    public static RebuildService? Rebuild { get => ServiceGraph.Current.Rebuild; private set => ServiceGraph.Current.Rebuild = value; }
    public static ImpactService? Impact { get => ServiceGraph.Current.Impact; private set => ServiceGraph.Current.Impact = value; }
    public static EnvironmentService? Environments { get => ServiceGraph.Current.Environments; private set => ServiceGraph.Current.Environments = value; }
    public static VariablesService? Variables { get => ServiceGraph.Current.Variables; private set => ServiceGraph.Current.Variables = value; }
    public static SlotTasksService? SlotTasks { get => ServiceGraph.Current.SlotTasks; private set => ServiceGraph.Current.SlotTasks = value; }
    public static CandidatesService? Candidates { get => ServiceGraph.Current.Candidates; private set => ServiceGraph.Current.Candidates = value; }
    public static AiActionsService? AiActions { get => ServiceGraph.Current.AiActions; private set => ServiceGraph.Current.AiActions = value; }
    public static ContextService? Contexts { get => ServiceGraph.Current.Contexts; private set => ServiceGraph.Current.Contexts = value; }
    public static ConstraintService? Constraints { get => ServiceGraph.Current.Constraints; private set => ServiceGraph.Current.Constraints = value; }
    public static ProviderService? Providers { get => ServiceGraph.Current.Providers; private set => ServiceGraph.Current.Providers = value; }
    public static LocalModelService? LocalModels { get => ServiceGraph.Current.LocalModels; private set => ServiceGraph.Current.LocalModels = value; }
    public static AiLedgerService? AiLedger { get => ServiceGraph.Current.AiLedger; private set => ServiceGraph.Current.AiLedger = value; }
    public static OfflineTaskPackageService? OfflineTaskPackage { get => ServiceGraph.Current.OfflineTaskPackage; private set => ServiceGraph.Current.OfflineTaskPackage = value; }
    public static ReadingSetService? ReadingSet { get => ServiceGraph.Current.ReadingSet; private set => ServiceGraph.Current.ReadingSet = value; }
    public static EvidenceGapService? EvidenceGap { get => ServiceGraph.Current.EvidenceGap; private set => ServiceGraph.Current.EvidenceGap = value; }
    public static TaskCenterService? TaskCenter { get => ServiceGraph.Current.TaskCenter; private set => ServiceGraph.Current.TaskCenter = value; }
    public static MyActionsService? MyActions { get => ServiceGraph.Current.MyActions; private set => ServiceGraph.Current.MyActions = value; }
    public static ProtectionLockService? ProtectionLocks { get => ServiceGraph.Current.ProtectionLocks; private set => ServiceGraph.Current.ProtectionLocks = value; }
    public static WorkspaceBundleService? WorkspaceBundles { get => ServiceGraph.Current.WorkspaceBundles; private set => ServiceGraph.Current.WorkspaceBundles = value; }
    public static AssemblyViewService? AssemblyViews { get => ServiceGraph.Current.AssemblyViews; private set => ServiceGraph.Current.AssemblyViews = value; }
    public static HumanConfirmationService? HumanConfirm { get => ServiceGraph.Current.HumanConfirm; private set => ServiceGraph.Current.HumanConfirm = value; }
    public static RegressionService? Regression { get => ServiceGraph.Current.Regression; private set => ServiceGraph.Current.Regression = value; }
    public static DiffService? Diff { get => ServiceGraph.Current.Diff; private set => ServiceGraph.Current.Diff = value; }
    public static ProjectionSpecService? ProjectionSpecs { get => ServiceGraph.Current.ProjectionSpecs; private set => ServiceGraph.Current.ProjectionSpecs = value; }
    public static DataStaleService? Stale { get => ServiceGraph.Current.Stale; private set => ServiceGraph.Current.Stale = value; }
    public static PointService? Points { get => ServiceGraph.Current.Points; private set => ServiceGraph.Current.Points = value; }
    public static LengthService? Length { get => ServiceGraph.Current.Length; private set => ServiceGraph.Current.Length = value; }
    public static AiProviderConfig AiConfig { get; } = new();
    public static string? Error { get => ServiceGraph.Current.Error; private set => ServiceGraph.Current.Error = value; }
    /// <summary>哪一步失败：missing / abi_mismatch / exception / null on success。</summary>
    public static string? ErrorStage { get => ServiceGraph.Current.ErrorStage; private set => ServiceGraph.Current.ErrorStage = value; }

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
            IadeWorkspace = iadeWorkspace; Ccos = ccos; Agent = agent;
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
        Environments = environment;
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
            try { client?.Dispose(); } catch (Exception swallowedEx) { StartupDiag.WriteCrash(swallowedEx, "swallowed"); }
            Error = "加载核心失败：" + ex.Message;
            ErrorStage = "exception:" + ex.GetType().Name;
            StartupDiag.Mark("core_ensure_failed", new() { ["stage"] = "exception", ["error"] = ex.GetType().Name, ["ms"] = total.ElapsedMilliseconds });
            return false;
        }
    }
}
