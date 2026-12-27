using NFStudio.CoreClient;

namespace NFStudio.App.Core.Domain.Orders;

/// <summary>A-03：IOrdersService 的内存测试替身（可注入返回/异常并记录调用；未确认不写可由调用计数断言）。</summary>
public sealed class FakeOrdersService : IOrdersService
{
    public string Root { get; set; } = "mem-orders";
    public OrderListSnapshot ListResult { get; set; } = new(Array.Empty<OrderRowView>(), Array.Empty<OrderIssueView>());
    public Exception? ListException { get; set; }
    public OrderDetailResult DetailResult { get; set; } = OrderDetailResult.Fail(new OrderFailure("NF-ORD-006", CoreUxText.Get("UxCode_CoreB_FakeOrdersService_001"), CoreUxText.Get("UxCode_CoreB_FakeOrdersService_002")));
    public Exception? DetailException { get; set; }
    public Func<string, OrderDetailResult>? DetailHandler { get; set; }
    public OrderCreateResult CreateResult { get; set; } = new(true, "", null);
    public Exception? CreateException { get; set; }

    public int ListCalls { get; private set; }
    public int DetailCalls { get; private set; }
    public int CreateCalls { get; private set; }
    public List<string> DetailPaths { get; } = new();
    public List<OrderDraftRequest> CreateRequests { get; } = new();

    // ---- A-03：参数写（Confirm 未确认前不得调用）。
    public OrderWriteResult SaveParamsResult { get; set; } = new(true, null);
    public Exception? SaveParamsException { get; set; }
    public int SaveParamsCalls { get; private set; }
    public List<OrderParamSaveRequest> SaveParamRequests { get; } = new();

    // ---- V6-02/03/05/09/10/16：辅助面板的读/写服务面（同样走 IOrdersService）。
    public CoreResponse DryRunResult { get; set; } = new(true, 0, null, null);
    public Exception? DryRunException { get; set; }
    public Func<string, string, CoreResponse>? DryRunHandler { get; set; }
    public int DryRunCalls { get; private set; }
    public List<string> DryRunRequests { get; } = new();

    public CoreResponse ExplainResult { get; set; } = new(true, 0, null, null);
    public Exception? ExplainException { get; set; }
    public Func<string, string?, CoreResponse>? ExplainHandler { get; set; }
    public int ExplainCalls { get; private set; }
    public List<string> ExplainRequests { get; } = new();

    public CoreResponse CanBuildResult { get; set; } = new(true, 0, null, null);
    public Exception? CanBuildException { get; set; }
    public int CanBuildCalls { get; private set; }
    public List<string> CanBuildRequests { get; } = new();

    public CoreResponse ParamsViewResult { get; set; } = new(true, 0, null, null);
    public Exception? ParamsViewException { get; set; }
    public int ParamsViewCalls { get; private set; }
    public List<string> ParamsViewPaths { get; } = new();

    public CoreResponse ReproResult { get; set; } = new(true, 0, null, null);
    public Exception? ReproException { get; set; }
    public int ReproExportCalls { get; private set; }
    public int ReproVerifyCalls { get; private set; }
    public int ReproRebuildCalls { get; private set; }
    public List<string> ReproRequests { get; } = new();
    public bool? LastRebuildConfirmGates { get; private set; }

    public CoreResponse LockResult { get; set; } = new(true, 0, null, null);
    public Exception? LockException { get; set; }
    public int LockShowCalls { get; private set; }
    public int LockUpgradesCalls { get; private set; }
    public int LockVerifyCalls { get; private set; }
    public int LockChangeLatestCalls { get; private set; }
    public string? LastLockChangeReason { get; private set; }
    public string? LastLockChangeBy { get; private set; }
    public bool? LastLockChangeConfirm { get; private set; }

    public OrderListSnapshot ListOrders()
    {
        ListCalls++;
        if (ListException is not null) throw ListException;
        return ListResult;
    }

    public OrderDetailResult ReadOrderDetail(string path)
    {
        DetailCalls++;
        DetailPaths.Add(path);
        if (DetailException is not null) throw DetailException;
        return DetailHandler is not null ? DetailHandler(path) : DetailResult;
    }

    public OrderCreateResult CreateOrderDraft(string title, string? deliveryFormId)
    {
        CreateCalls++;
        CreateRequests.Add(new OrderDraftRequest(title, deliveryFormId ?? ""));
        if (CreateException is not null) throw CreateException;
        return CreateResult;
    }

    public OrderWriteResult SaveOrderParams(string orderId, IReadOnlyList<OrderParamInput> inputs,
        long? expectedRevision = null, string? expectedDigest = null)
    {
        SaveParamsCalls++;
        SaveParamRequests.Add(new OrderParamSaveRequest(orderId, inputs.ToArray(), expectedRevision, expectedDigest));
        if (SaveParamsException is not null) throw SaveParamsException;
        return SaveParamsResult;
    }

    public CoreResponse DryRun(string orderPath, string planPath)
    {
        DryRunCalls++;
        DryRunRequests.Add(orderPath + "|" + planPath);
        if (DryRunException is not null) throw DryRunException;
        return DryRunHandler is not null ? DryRunHandler(orderPath, planPath) : DryRunResult;
    }

    public CoreResponse Explain(string orderPath, string? fragmentId = null)
    {
        ExplainCalls++;
        ExplainRequests.Add(orderPath + "|" + (fragmentId ?? ""));
        if (ExplainException is not null) throw ExplainException;
        return ExplainHandler is not null ? ExplainHandler(orderPath, fragmentId) : ExplainResult;
    }

    public CoreResponse CanBuild(string orderPath, string planPath, string inventoryPath = "")
    {
        CanBuildCalls++;
        CanBuildRequests.Add(orderPath + "|" + planPath + "|" + inventoryPath);
        if (CanBuildException is not null) throw CanBuildException;
        return CanBuildResult;
    }

    public CoreResponse ParamsViewAt(string orderPath)
    {
        ParamsViewCalls++;
        ParamsViewPaths.Add(orderPath);
        if (ParamsViewException is not null) throw ParamsViewException;
        return ParamsViewResult;
    }

    public CoreResponse ExportReproBundle(string orderId, string outDir)
    {
        ReproExportCalls++;
        ReproRequests.Add("export|" + orderId + "|" + outDir);
        if (ReproException is not null) throw ReproException;
        return ReproResult;
    }

    public CoreResponse VerifyReproBundle(string bundleDir)
    {
        ReproVerifyCalls++;
        ReproRequests.Add("verify|" + bundleDir);
        if (ReproException is not null) throw ReproException;
        return ReproResult;
    }

    public CoreResponse RebuildReproBundle(string bundleDir, string outRoot, bool confirmGates)
    {
        ReproRebuildCalls++;
        LastRebuildConfirmGates = confirmGates;
        ReproRequests.Add("rebuild|" + bundleDir + "|" + outRoot + "|" + confirmGates);
        if (ReproException is not null) throw ReproException;
        return ReproResult;
    }

    public CoreResponse LockShow(string orderId)
    {
        LockShowCalls++;
        if (LockException is not null) throw LockException;
        return LockResult;
    }

    public CoreResponse LockUpgrades(string orderId)
    {
        LockUpgradesCalls++;
        if (LockException is not null) throw LockException;
        return LockResult;
    }

    public CoreResponse LockVerify(string orderId)
    {
        LockVerifyCalls++;
        if (LockException is not null) throw LockException;
        return LockResult;
    }

    public CoreResponse LockChangeLatest(string orderId, string reason, string by, bool confirm, string expectedDigest = "")
    {
        LockChangeLatestCalls++;
        LastLockChangeReason = reason;
        LastLockChangeBy = by;
        LastLockChangeConfirm = confirm;
        if (LockException is not null) throw LockException;
        return LockResult;
    }
}
