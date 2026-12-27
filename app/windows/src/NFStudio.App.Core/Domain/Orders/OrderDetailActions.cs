using NFStudio.App.Core.Domain.Ui;

namespace NFStudio.App.Core.Domain.Orders;

/// <summary>A-03：OrderDetail 页面的最小控件端口（读输入/勾选/选中项，应用声明式 surface，焦点，导航）。
/// 页面只实现这些机制；所有面板动作的判定都在 OrderDetailActions，可用假 host 单测。</summary>
public interface IOrderDetailHost
{
    string Text(string control);
    bool Checked(string control);
    int SelectedIndex(string control);
    void Apply(UiSurface surface);
    void FocusControl(string control);
    void NavigateReflow(string orderId);
}

/// <summary>A-03：详情页面板动作编排（读 host 输入 → 调 VM → 应用 VM 产出的 surface）；不含任何控件类型。</summary>
public static class OrderDetailActions
{
    public static void DetailBound(OrderDetailPanelsViewModel panels, IOrderDetailHost host, OrderDetailViewModel vm)
    {
        panels.Repro.Clear();
        host.Apply(OrderDetailSurfaces.Detail(vm));
        host.Apply(OrderDetailSurfaces.ReproCleared());
    }

    public static void DryRun(OrderDetailPanelsViewModel panels, IOrderDetailHost host, string orderPath)
    {
        var changed = panels.RunDryRun(orderPath, host.Text("DryRunPlanPathBox"));
        host.Apply(OrderDetailSurfaces.DryRunStatus(panels.DryRun));
        if (changed) host.Apply(OrderDetailSurfaces.DryRun(panels.DryRun));
    }

    public static void DryRunSlot(OrderDetailPanelsViewModel panels, IOrderDetailHost host) =>
        host.Apply(OrderDetailSurfaces.DryRunSlotDetail(panels.DryRun, host.SelectedIndex("DryRunSlotsList")));

    public static void ToggleCanBuild(OrderDetailPanelsViewModel panels, IOrderDetailHost host)
    {
        panels.ToggleCanBuild();
        host.Apply(OrderDetailSurfaces.CanBuildToggle(panels));
    }

    public static void CanBuild(OrderDetailPanelsViewModel panels, IOrderDetailHost host, string orderPath)
    {
        var changed = panels.RunCanBuild(orderPath, host.Text("DryRunPlanPathBox"), host.Text("CanBuildInventoryPathBox"));
        host.Apply(OrderDetailSurfaces.CanBuildVerdict(panels.CanBuild));
        if (changed) host.Apply(OrderDetailSurfaces.CanBuild(panels.CanBuild));
    }

    public static void Blocker(OrderDetailPanelsViewModel panels, IOrderDetailHost host, bool jump) =>
        host.Apply(OrderDetailSurfaces.BlockerJump(panels.JumpToBlocker(host.SelectedIndex("CanBuildBlockersList"), jump), panels.DryRun));

    public static void ExplainLoad(OrderDetailPanelsViewModel panels, IOrderDetailHost host, string orderPath)
    {
        var changed = panels.LoadExplain(orderPath);
        host.Apply(OrderDetailSurfaces.ExplainStatus(panels.Explain));
        if (changed) host.Apply(OrderDetailSurfaces.Explain(panels.Explain));
    }

    public static void ExplainCard(OrderDetailPanelsViewModel panels, IOrderDetailHost host, string orderPath)
    {
        var apply = panels.ShowExplainCard(orderPath, host.SelectedIndex("ExplainFragmentsList"));
        if (apply != OrderCardApply.None) host.Apply(OrderDetailSurfaces.ExplainCard(panels.Explain, apply));
    }

    public static void ExplainLink(OrderDetailPanelsViewModel panels, IOrderDetailHost host)
    {
        var text = panels.Explain.LinkJumpTextAt(host.SelectedIndex("ExplainLinksList"));
        if (text is not null) host.Apply(OrderDetailSurfaces.ExplainJump(text));
    }

    public static void ExplainBack(OrderDetailPanelsViewModel panels, IOrderDetailHost host)
    {
        panels.Explain.ResetJump();
        host.Apply(OrderDetailSurfaces.ExplainJump(""));
        host.FocusControl("ExplainFragmentsList");
    }

    public static void ReproExport(OrderDetailPanelsViewModel panels, IOrderDetailHost host, string orderId, string? coreError)
    {
        host.Apply(OrderDetailSurfaces.ReproCleared());
        var ok = panels.Repro.Export(orderId, host.Text("ReproOutDirBox").Trim(), coreError);
        host.Apply(OrderDetailSurfaces.Repro(panels.Repro));
        if (ok) host.Apply(OrderDetailSurfaces.ReproBundleDir(panels.Repro.BundleDir));
    }

    public static void ReproVerify(OrderDetailPanelsViewModel panels, IOrderDetailHost host, string? coreError)
    {
        host.Apply(OrderDetailSurfaces.ReproCleared());
        panels.Repro.Verify(host.Text("ReproBundlePathBox").Trim(), coreError);
        host.Apply(OrderDetailSurfaces.Repro(panels.Repro));
    }

    public static void ReproRebuild(OrderDetailPanelsViewModel panels, IOrderDetailHost host, string? coreError)
    {
        host.Apply(OrderDetailSurfaces.ReproCleared());
        panels.Repro.Rebuild(host.Text("ReproBundlePathBox").Trim(), host.Text("ReproOutDirBox").Trim(), host.Checked("ReproConfirmGatesCheck"), coreError);
        host.Apply(OrderDetailSurfaces.Repro(panels.Repro));
    }

    public static void LockShow(OrderDetailPanelsViewModel panels, IOrderDetailHost host, string orderId, string? coreError)
    {
        host.Apply(OrderDetailSurfaces.LockCleared());
        panels.Lock.Show(orderId, coreError);
        host.Apply(OrderDetailSurfaces.Lock(panels.Lock));
    }

    public static void LockUpgrades(OrderDetailPanelsViewModel panels, IOrderDetailHost host, string orderId, string? coreError)
    {
        host.Apply(OrderDetailSurfaces.LockCleared());
        panels.Lock.ShowUpgrades(orderId, coreError);
        host.Apply(OrderDetailSurfaces.Lock(panels.Lock));
    }

    public static void LockVerify(OrderDetailPanelsViewModel panels, IOrderDetailHost host, string orderId, string? coreError)
    {
        host.Apply(OrderDetailSurfaces.LockCleared());
        panels.Lock.Verify(orderId, coreError);
        host.Apply(OrderDetailSurfaces.Lock(panels.Lock));
    }

    public static void LockChangeLatest(OrderDetailPanelsViewModel panels, IOrderDetailHost host, string orderId, string? coreError)
    {
        host.Apply(OrderDetailSurfaces.LockCleared());
        panels.Lock.ChangeLatest(orderId, host.Text("LockReasonBox").Trim(), host.Checked("LockConfirmCheck"), coreError);
        host.Apply(OrderDetailSurfaces.Lock(panels.Lock));
    }

    public static void Reflow(IOrderDetailHost host, string orderId)
    {
        if (string.IsNullOrWhiteSpace(orderId)) host.Apply(OrderDetailSurfaces.ReflowStatus(OrderPageText.OrderNotLoaded));
        else host.NavigateReflow(orderId);
    }
}
