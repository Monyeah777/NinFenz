using NFStudio.App.Core;

namespace NFStudio.App;

/// <summary>只读服务快照（Q-04 第一刀）：页面拿这一个实例，不再处处摸 AppServices 静态属性。
/// 由 AppServices 组合根统一装配；后续可替换为注入的实例/测试替身。
/// </summary>
public sealed class ServiceGraph
{
    private static ServiceCatalog _catalog = new();
    private readonly ProcessScope? _processScope;
    private ComboWorkbenchService? _scopedCombo;
    private DomainPackWizardService? _scopedDomainPack;
    private ProductionTemplateService? _scopedProductionTemplates;
    private OrderBatchService? _scopedOrderBatches;

    private ServiceGraph() { }
    private ServiceGraph(ProcessScope scope) { _processScope = scope; }

    /// <summary>原子发布：先构造完整 ServiceCatalog，再一次性换引用（Volatile.Write）。</summary>
    internal static void Publish(ServiceCatalog next) => Volatile.Write(ref _catalog, next);
    /// <summary>一次性捕获当前整张服务图（并发测试/需要跨服务一致读的调用方使用）。</summary>
    internal static ServiceCatalog Snapshot() => Volatile.Read(ref _catalog);
    /// <summary>进程唯一快照（组合根）。页面只认它，不再认 AppServices。</summary>
    public static ServiceGraph Current { get; } = new();

    /// <summary>A-06：每个窗口一张轻量图（共享同一 catalog；只把会起子进程的两个服务绑定到本窗口 ProcessScope）。</summary>
    public static ServiceGraph ForWindow(ProcessScope scope) => new(scope);
    public ProcessScope? ProcessScope => _processScope;

    public ProductionWorkbench? Workbench => Volatile.Read(ref _catalog).Workbench;
    public ProductionService? Production => Volatile.Read(ref _catalog).Production;
    public ProjectEditor? ProjectEditor => Volatile.Read(ref _catalog).ProjectEditor;
    public PackInstaller? PackInstaller => Volatile.Read(ref _catalog).PackInstaller;
    public IadeWorkspaceService? IadeWorkspace => Volatile.Read(ref _catalog).IadeWorkspace;
    public CcosService? Ccos => Volatile.Read(ref _catalog).Ccos;
    public AgentService? Agent => Volatile.Read(ref _catalog).Agent;
    public IncrementalService? Incremental => Volatile.Read(ref _catalog).Incremental;
    public MigrationService? Migration => Volatile.Read(ref _catalog).Migration;
    public DeliveryService? Delivery => Volatile.Read(ref _catalog).Delivery;
    public ProjectValidator? Validator => Volatile.Read(ref _catalog).Validator;
    public ProductionOrderService? Orders => Volatile.Read(ref _catalog).Orders;
    public RecipeCardService? RecipeCards => Volatile.Read(ref _catalog).RecipeCards;
    public RecipeUpgradeService? RecipeUpgrades => Volatile.Read(ref _catalog).RecipeUpgrades;
    public ReflowService? Reflows => Volatile.Read(ref _catalog).Reflows;
    public InductionService? Inductions => Volatile.Read(ref _catalog).Inductions;
    public RecordingService? Recordings => Volatile.Read(ref _catalog).Recordings;
    public ProductionTemplateService? ProductionTemplates
    {
        get
        {
            var shared = Volatile.Read(ref _catalog).ProductionTemplates;
            if (_processScope is null || shared is null) return shared;
            return _scopedProductionTemplates ??= new ProductionTemplateService(shared.Root, _processScope);
        }
    }
    public OrderBatchService? OrderBatches
    {
        get
        {
            var shared = Volatile.Read(ref _catalog).OrderBatches;
            if (_processScope is null || shared is null) return shared;
            return _scopedOrderBatches ??= new OrderBatchService(shared.Root, _processScope);
        }
    }
    public ComboWorkbenchService? ComboWorkbenches
    {
        get
        {
            var shared = Volatile.Read(ref _catalog).ComboWorkbenches;
            if (_processScope is null || shared is null) return shared;
            return _scopedCombo ??= new ComboWorkbenchService(shared.Root, _processScope);
        }
    }
    public DomainPackWizardService? DomainPackWizards
    {
        get
        {
            var shared = Volatile.Read(ref _catalog).DomainPackWizards;
            if (_processScope is null || shared is null) return shared;
            return _scopedDomainPack ??= new DomainPackWizardService(shared.Root, _processScope);
        }
    }
    public ReferenceImpactService? ReferenceImpacts => Volatile.Read(ref _catalog).ReferenceImpacts;
    public PackageSourceService? PackageSources => Volatile.Read(ref _catalog).PackageSources;
    public ObjectTypeService? ObjectTypes => Volatile.Read(ref _catalog).ObjectTypes;
    public DatasetService? Datasets => Volatile.Read(ref _catalog).Datasets;
    public NumberService? Numbers => Volatile.Read(ref _catalog).Numbers;
    public MappingService? Mappings => Volatile.Read(ref _catalog).Mappings;
    public DeliveryFormService? DeliveryForms => Volatile.Read(ref _catalog).DeliveryForms;
    public ProjectionService? Projections => Volatile.Read(ref _catalog).Projections;
    public CardService? Cards => Volatile.Read(ref _catalog).Cards;
    public QaService? Qa => Volatile.Read(ref _catalog).Qa;
    public ConsistencyService? Consistency => Volatile.Read(ref _catalog).Consistency;
    public PortGraphService? PortGraph => Volatile.Read(ref _catalog).PortGraph;
    public FormTemplateService? FormTemplates => Volatile.Read(ref _catalog).FormTemplates;
    public StartService? Starts => Volatile.Read(ref _catalog).Starts;
    public FormPreviewService? FormPreviews => Volatile.Read(ref _catalog).FormPreviews;
    public InputLockService? InputLocks => Volatile.Read(ref _catalog).InputLocks;
    public RebuildService? Rebuild => Volatile.Read(ref _catalog).Rebuild;
    public ImpactService? Impact => Volatile.Read(ref _catalog).Impact;
    public EnvironmentService? Environments => Volatile.Read(ref _catalog).Environments;
    public VariablesService? Variables => Volatile.Read(ref _catalog).Variables;
    public SlotTasksService? SlotTasks => Volatile.Read(ref _catalog).SlotTasks;
    public CandidatesService? Candidates => Volatile.Read(ref _catalog).Candidates;
    public AiActionsService? AiActions => Volatile.Read(ref _catalog).AiActions;
    public ContextService? Contexts => Volatile.Read(ref _catalog).Contexts;
    public ConstraintService? Constraints => Volatile.Read(ref _catalog).Constraints;
    public ProviderService? Providers => Volatile.Read(ref _catalog).Providers;
    public LocalModelService? LocalModels => Volatile.Read(ref _catalog).LocalModels;
    public AiLedgerService? AiLedger => Volatile.Read(ref _catalog).AiLedger;
    public OfflineTaskPackageService? OfflineTaskPackage => Volatile.Read(ref _catalog).OfflineTaskPackage;
    public ReadingSetService? ReadingSet => Volatile.Read(ref _catalog).ReadingSet;
    public EvidenceGapService? EvidenceGap => Volatile.Read(ref _catalog).EvidenceGap;
    public TaskCenterService? TaskCenter => Volatile.Read(ref _catalog).TaskCenter;
    public MyActionsService? MyActions => Volatile.Read(ref _catalog).MyActions;
    public ProtectionLockService? ProtectionLocks => Volatile.Read(ref _catalog).ProtectionLocks;
    public WorkspaceBundleService? WorkspaceBundles => Volatile.Read(ref _catalog).WorkspaceBundles;
    public AssemblyViewService? AssemblyViews => Volatile.Read(ref _catalog).AssemblyViews;
    public HumanConfirmationService? HumanConfirm => Volatile.Read(ref _catalog).HumanConfirm;
    public RegressionService? Regression => Volatile.Read(ref _catalog).Regression;
    public DiffService? Diff => Volatile.Read(ref _catalog).Diff;
    public ProjectionSpecService? ProjectionSpecs => Volatile.Read(ref _catalog).ProjectionSpecs;
    public DataStaleService? Stale => Volatile.Read(ref _catalog).Stale;
    public PointService? Points => Volatile.Read(ref _catalog).Points;
    public LengthService? Length => Volatile.Read(ref _catalog).Length;
    public string? Error => Volatile.Read(ref _catalog).Error;
    public string? ErrorStage => Volatile.Read(ref _catalog).ErrorStage;
    public AiProviderConfig AiConfig => AppServices.AiConfig;
    public bool Ensure() => AppServices.Ensure();
    public Task<bool> EnsureAsync() => AppServices.EnsureAsync();
    public void CancelEnsure() => AppServices.CancelEnsure();
}
