using NFStudio.App.Core;

namespace NFStudio.App;

/// <summary>不可变发布单元：一次构造全部服务后由 ServiceGraph.Publish 原子替换。</summary>
internal sealed class ServiceCatalog
{
    public ProductionWorkbench? Workbench { get; set; }
    public ProductionService? Production { get; set; }
    public ProjectEditor? ProjectEditor { get; set; }
    public PackInstaller? PackInstaller { get; set; }
    public IadeWorkspaceService? IadeWorkspace { get; set; }
    public CcosService? Ccos { get; set; }
    public AgentService? Agent { get; set; }
    public IncrementalService? Incremental { get; set; }
    public MigrationService? Migration { get; set; }
    public DeliveryService? Delivery { get; set; }
    public ProjectValidator? Validator { get; set; }
    public ProductionOrderService? Orders { get; set; }
    public RecipeCardService? RecipeCards { get; set; }
    public RecipeUpgradeService? RecipeUpgrades { get; set; }
    public ReflowService? Reflows { get; set; }
    public InductionService? Inductions { get; set; }
    public RecordingService? Recordings { get; set; }
    public ComboWorkbenchService? ComboWorkbenches { get; set; }
    public ProductionTemplateService? ProductionTemplates { get; set; }
    public OrderBatchService? OrderBatches { get; set; }
    public DomainPackWizardService? DomainPackWizards { get; set; }
    public ReferenceImpactService? ReferenceImpacts { get; set; }
    public PackageSourceService? PackageSources { get; set; }
    public ObjectTypeService? ObjectTypes { get; set; }
    public DatasetService? Datasets { get; set; }
    public NumberService? Numbers { get; set; }
    public MappingService? Mappings { get; set; }
    public DeliveryFormService? DeliveryForms { get; set; }
    public ProjectionService? Projections { get; set; }
    public CardService? Cards { get; set; }
    public QaService? Qa { get; set; }
    public ConsistencyService? Consistency { get; set; }
    public PortGraphService? PortGraph { get; set; }
    public FormTemplateService? FormTemplates { get; set; }
    public StartService? Starts { get; set; }
    public FormPreviewService? FormPreviews { get; set; }
    public InputLockService? InputLocks { get; set; }
    public RebuildService? Rebuild { get; set; }
    public ImpactService? Impact { get; set; }
    public EnvironmentService? Environments { get; set; }
    public VariablesService? Variables { get; set; }
    public SlotTasksService? SlotTasks { get; set; }
    public CandidatesService? Candidates { get; set; }
    public AiActionsService? AiActions { get; set; }
    public ContextService? Contexts { get; set; }
    public ConstraintService? Constraints { get; set; }
    public ProviderService? Providers { get; set; }
    public LocalModelService? LocalModels { get; set; }
    public AiLedgerService? AiLedger { get; set; }
    public OfflineTaskPackageService? OfflineTaskPackage { get; set; }
    public ReadingSetService? ReadingSet { get; set; }
    public EvidenceGapService? EvidenceGap { get; set; }
    public TaskCenterService? TaskCenter { get; set; }
    public MyActionsService? MyActions { get; set; }
    public ProtectionLockService? ProtectionLocks { get; set; }
    public WorkspaceBundleService? WorkspaceBundles { get; set; }
    public AssemblyViewService? AssemblyViews { get; set; }
    public HumanConfirmationService? HumanConfirm { get; set; }
    public RegressionService? Regression { get; set; }
    public DiffService? Diff { get; set; }
    public ProjectionSpecService? ProjectionSpecs { get; set; }
    public DataStaleService? Stale { get; set; }
    public PointService? Points { get; set; }
    public LengthService? Length { get; set; }
    public string? Error { get; set; }
    public string? ErrorStage { get; set; }
}
