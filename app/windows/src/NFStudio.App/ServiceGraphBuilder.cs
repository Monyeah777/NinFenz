using NFStudio.App.Core;

namespace NFStudio.App;

/// <summary>组合根的全图构建助手：按职责分组构造服务并填入未发布的 ServiceCatalog。</summary>
/// <remarks>
/// 与 AppServices.EnsureCore/ServiceGraph.Publish 配合：只有全部构造完成才返回快照并发布；
/// 任一步抛异常时，调用方丢弃未发布的 _next 并发布 fail-closed 的错误快照。
/// </remarks>
internal sealed class ServiceGraphBuilder
{
    private readonly CoreClient.CoreClient _client;
    private readonly ServiceCatalog _next = new();

    public ServiceGraphBuilder(CoreClient.CoreClient client) => _client = client;

    public ServiceCatalog Build()
    {
        AddCoreServices();
        var home = HomePaths.DataHome();
        // SR-11：在核心第一次可能生成回执私钥之前先收紧 iade/keys 目录 ACL；新文件继承受限 ACL。
        IadeSigningService.HardenKeyDirectory(home);
        AddWorkspaceServices(home);
        AddOrderServices(home);
        AddObjectServices(home);
        AddFormServices(home);
        AddAiServices(home);
        AddEvidenceServices(home);
        AddMeasurementServices(home);
        return _next;
    }

    private void AddCoreServices()
    {
        var production = new ProductionService(_client);
        _next.Production = production;
        _next.Workbench = new ProductionWorkbench(production);
        _next.ProjectEditor = new ProjectEditor(_client);
        _next.PackInstaller = new PackInstaller(_client);
    }

    private void AddWorkspaceServices(string home)
    {
        _next.IadeWorkspace = new IadeWorkspaceService(_client, home);
        _next.Ccos = new CcosService(_client);
        _next.Agent = new AgentService(_client);
        _next.Incremental = new IncrementalService(_client);
        _next.Migration = new MigrationService(_client);
        _next.Delivery = new DeliveryService(new ProductionService(_client));
        _next.Validator = new ProjectValidator(_client);
    }

    private void AddOrderServices(string home)
    {
        _next.Orders = new ProductionOrderService(_client, home);
        _next.RecipeCards = new RecipeCardService(_client, home);
        _next.RecipeUpgrades = new RecipeUpgradeService(_client, home);
        _next.Reflows = new ReflowService(_client, home);
        _next.Inductions = new InductionService(_client, home);
        _next.Recordings = new RecordingService(_client, home);
        _next.ComboWorkbenches = new ComboWorkbenchService(home);
        _next.DomainPackWizards = new DomainPackWizardService(home);
        _next.ProductionTemplates = new ProductionTemplateService(home);
        _next.OrderBatches = new OrderBatchService(home);
        _next.ReferenceImpacts = new ReferenceImpactService(_client, home);
        _next.PackageSources = new PackageSourceService(_client, home);
    }

    private void AddObjectServices(string home)
    {
        _next.ObjectTypes = new ObjectTypeService(_client, home);
        _next.Datasets = new DatasetService(_client, home);
        _next.Numbers = new NumberService(_client, home);
        _next.Mappings = new MappingService(_client, home);
        _next.DeliveryForms = new DeliveryFormService(_client, home);
        _next.Projections = new ProjectionService(_client, home);
        _next.Cards = new CardService(_client, home);
        _next.Qa = new QaService(_client, home);
        _next.Consistency = new ConsistencyService(_client, home);
        _next.PortGraph = new PortGraphService(_client, home);
    }

    private void AddFormServices(string home)
    {
        _next.FormTemplates = new FormTemplateService(_client, home);
        _next.Starts = new StartService(_client, home);
        _next.FormPreviews = new FormPreviewService(_client, home);
        _next.InputLocks = new InputLockService(_client, home);
        _next.Rebuild = new RebuildService(_client, home);
        _next.Impact = new ImpactService(_client, home);
        _next.Environments = new EnvironmentService(_client, home);
        _next.Variables = new VariablesService(_client, home);
        _next.SlotTasks = new SlotTasksService(_client, home);
    }

    private void AddAiServices(string home)
    {
        _next.Candidates = new CandidatesService(_client, home);
        _next.AiActions = new AiActionsService(_client, home);
        _next.Contexts = new ContextService(_client, home);
        _next.Constraints = new ConstraintService(_client, home);
        _next.Providers = new ProviderService(_client, home);
        _next.LocalModels = new LocalModelService(_client, home);
        _next.AiLedger = new AiLedgerService(_client, home);
        _next.OfflineTaskPackage = new OfflineTaskPackageService(_client, home);
        _next.ReadingSet = new ReadingSetService(_client, home);
    }

    private void AddEvidenceServices(string home)
    {
        _next.EvidenceGap = new EvidenceGapService(_client, home);
        _next.TaskCenter = new TaskCenterService(_client, home);
        _next.MyActions = new MyActionsService(_client, home);
        _next.ProtectionLocks = new ProtectionLockService(_client, home);
        _next.WorkspaceBundles = new WorkspaceBundleService(_client, home);
        _next.AssemblyViews = new AssemblyViewService(_client, home);
        _next.HumanConfirm = new HumanConfirmationService(_client, home);
        _next.Regression = new RegressionService(_client, home);
        _next.Diff = new DiffService(_client, home);
        _next.ProjectionSpecs = new ProjectionSpecService(_client, home);
    }

    private void AddMeasurementServices(string home)
    {
        _next.Stale = new DataStaleService(_client, home);
        _next.Points = new PointService(_client, home);
        _next.Length = new LengthService(_client, home);
    }
}
