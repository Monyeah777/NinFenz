using NFStudio.App.Core;

namespace NFStudio.App;

/// <summary>只读服务快照（Q-04 第一刀）：页面拿这一个实例，不再处处摸 AppServices 静态属性。
/// 由 AppServices 组合根统一装配；后续可替换为注入的实例/测试替身。
/// </summary>
public sealed class ServiceGraph
{
    /// <summary>进程唯一快照（组合根）。页面只认它，不再认 AppServices。</summary>
    public static ServiceGraph Current { get; } = new();

    public ProductionWorkbench? Workbench { get; internal set; }
    public ProductionService? Production { get; internal set; }
    public ProjectEditor? ProjectEditor { get; internal set; }
    public PackInstaller? PackInstaller { get; internal set; }
    public IadeWorkspaceService? IadeWorkspace { get; internal set; }
    public CcosService? Ccos { get; internal set; }
    public AgentService? Agent { get; internal set; }
    public IncrementalService? Incremental { get; internal set; }
    public MigrationService? Migration { get; internal set; }
    public DeliveryService? Delivery { get; internal set; }
    public ProjectValidator? Validator { get; internal set; }
    public ProductionOrderService? Orders { get; internal set; }
    public RecipeCardService? RecipeCards { get; internal set; }
    public RecipeUpgradeService? RecipeUpgrades { get; internal set; }
    public ReflowService? Reflows { get; internal set; }
    public InductionService? Inductions { get; internal set; }
    public RecordingService? Recordings { get; internal set; }
    public ComboWorkbenchService? ComboWorkbenches { get; internal set; }
    public DomainPackWizardService? DomainPackWizards { get; internal set; }
    public ReferenceImpactService? ReferenceImpacts { get; internal set; }
    public PackageSourceService? PackageSources { get; internal set; }
    public ObjectTypeService? ObjectTypes { get; internal set; }
    public DatasetService? Datasets { get; internal set; }
    public NumberService? Numbers { get; internal set; }
    public MappingService? Mappings { get; internal set; }
    public DeliveryFormService? DeliveryForms { get; internal set; }
    public ProjectionService? Projections { get; internal set; }
    public CardService? Cards { get; internal set; }
    public QaService? Qa { get; internal set; }
    public ConsistencyService? Consistency { get; internal set; }
    public FormTemplateService? FormTemplates { get; internal set; }
    public StartService? Starts { get; internal set; }
    public FormPreviewService? FormPreviews { get; internal set; }
    public InputLockService? InputLocks { get; internal set; }
    public RebuildService? Rebuild { get; internal set; }
    public ImpactService? Impact { get; internal set; }
    public EnvironmentService? Environments { get; internal set; }
    public VariablesService? Variables { get; internal set; }
    public SlotTasksService? SlotTasks { get; internal set; }
    public CandidatesService? Candidates { get; internal set; }
    public AiActionsService? AiActions { get; internal set; }
    public ContextService? Contexts { get; internal set; }
    public ConstraintService? Constraints { get; internal set; }
    public ProviderService? Providers { get; internal set; }
    public LocalModelService? LocalModels { get; internal set; }
    public AiLedgerService? AiLedger { get; internal set; }
    public OfflineTaskPackageService? OfflineTaskPackage { get; internal set; }
    public ReadingSetService? ReadingSet { get; internal set; }
    public EvidenceGapService? EvidenceGap { get; internal set; }
    public TaskCenterService? TaskCenter { get; internal set; }
    public MyActionsService? MyActions { get; internal set; }
    public ProtectionLockService? ProtectionLocks { get; internal set; }
    public WorkspaceBundleService? WorkspaceBundles { get; internal set; }
    public AssemblyViewService? AssemblyViews { get; internal set; }
    public HumanConfirmationService? HumanConfirm { get; internal set; }
    public RegressionService? Regression { get; internal set; }
    public DiffService? Diff { get; internal set; }
    public ProjectionSpecService? ProjectionSpecs { get; internal set; }
    public DataStaleService? Stale { get; internal set; }
    public PointService? Points { get; internal set; }
    public LengthService? Length { get; internal set; }
    public string? Error { get; internal set; }
    public string? ErrorStage { get; internal set; }
    public AiProviderConfig AiConfig => AppServices.AiConfig;
    public bool Ensure() => AppServices.Ensure();
}
