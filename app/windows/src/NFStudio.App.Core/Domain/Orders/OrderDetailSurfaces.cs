using NFStudio.App.Core.Domain.Ui;

namespace NFStudio.App.Core.Domain.Orders;

/// <summary>A-03：OrderDetail 的只读展示 surface（控件名 → 文本/列表/可见性/可用/选中）。
/// 每条输出都由 Core 单测钉住；App 侧只剩按控件类型套用的通用绑定器，不再写文案映射。</summary>
public static class OrderDetailSurfaces
{
    public static UiSurface Detail(OrderDetailViewModel vm) => new UiSurface()
        .Text("TitleText", vm.TitleText).Text("StatusText", vm.StatusLineText).Text("MetaText", vm.MetaText)
        .Text("NextActionText", vm.NextActionText).Text("LastErrorText", vm.LastErrorText).Text("DigestText", vm.DigestText)
        .Text("AddressText", vm.AddressText).Text("RecipeText", vm.RecipeText)
        .List("InputsList", vm.InputItems).List("TargetsList", vm.TargetItems).List("GatesList", vm.GateItems)
        .List("RunsList", vm.RunItems).List("HistoryList", vm.HistoryItems);

    public static UiSurface DetailCleared() => new UiSurface()
        .List("InputsList", Array.Empty<string>()).List("TargetsList", Array.Empty<string>()).List("GatesList", Array.Empty<string>())
        .List("RunsList", Array.Empty<string>()).List("HistoryList", Array.Empty<string>()).Text("RecipeText", "");

    public static UiSurface DryRunStatus(OrderDryRunViewModel vm) => new UiSurface().Text("DryRunStatusText", vm.StatusText);

    public static UiSurface DryRun(OrderDryRunViewModel vm) => new UiSurface()
        .Text("DryRunDigestText", vm.DigestText).Text("DryRunSummaryText", vm.SummaryText).Text("DryRunSlotDetailText", vm.SlotDetailText)
        .List("DryRunSlotsList", vm.Slots).List("DryRunStepsList", vm.Steps).List("DryRunIssuesList", vm.Issues);

    public static UiSurface DryRunSlotDetail(OrderDryRunViewModel vm, int index) =>
        new UiSurface().Text("DryRunSlotDetailText", vm.SlotDetailAt(index));

    public static UiSurface CanBuildToggle(OrderDetailPanelsViewModel panels) => new UiSurface()
        .Show("CanBuildPanel", panels.CanBuildVisible).Text("CanBuildToggleButton", panels.CanBuildToggleText);

    public static UiSurface CanBuildVerdict(OrderCanBuildViewModel vm) => new UiSurface().Text("CanBuildVerdictText", vm.VerdictText);

    public static UiSurface CanBuild(OrderCanBuildViewModel vm) => new UiSurface()
        .Text("CanBuildDigestText", vm.DigestText).Text("CanBuildSummaryText", vm.SummaryText)
        .Text("CanBuildBlockerDetailText", vm.BlockerDetailText).Text("CanBuildJumpText", vm.JumpText)
        .List("CanBuildRequirementsList", vm.RequirementItems).List("CanBuildBlockersList", vm.BlockerItems);

    public static UiSurface BlockerJump(OrderBlockerJump jump, OrderDryRunViewModel dryRun)
    {
        var surface = new UiSurface().Text("CanBuildBlockerDetailText", jump.DetailText).Text("CanBuildJumpText", jump.JumpText);
        if (jump.SelectSlot)
            surface.Select("DryRunSlotsList", jump.SlotIndex).Text("DryRunSlotDetailText", dryRun.SlotDetailAt(jump.SlotIndex));
        return surface;
    }

    public static UiSurface ExplainStatus(OrderExplainViewModel vm) => new UiSurface().Text("ExplainStatusText", vm.StatusText);

    public static UiSurface Explain(OrderExplainViewModel vm) => new UiSurface()
        .Text("ExplainCardText", vm.CardText).Text("ExplainJumpText", vm.JumpText)
        .List("ExplainFragmentsList", vm.FragmentItems).List("ExplainLinksList", vm.LinkItems);

    public static UiSurface ExplainCard(OrderExplainViewModel vm, OrderCardApply apply)
    {
        var surface = new UiSurface().Text("ExplainCardText", vm.CardText);
        if (apply == OrderCardApply.Full) surface.Text("ExplainJumpText", vm.JumpText).List("ExplainLinksList", vm.LinkItems);
        return surface;
    }

    public static UiSurface ExplainJump(string? text) => new UiSurface().Text("ExplainJumpText", text ?? "");

    public static UiSurface ReproCleared() => new UiSurface()
        .List("ReproOutputsList", Array.Empty<string>()).List("ReproMissingList", Array.Empty<string>())
        .List("ReproDivergenceList", Array.Empty<string>()).Text("ReproDigestText", "").Text("ReproStatusText", "");

    public static UiSurface Repro(OrderReproViewModel vm) => new UiSurface()
        .Text("ReproStatusText", vm.StatusText).Text("ReproDigestText", vm.DigestText)
        .List("ReproOutputsList", vm.OutputItems).List("ReproMissingList", vm.MissingItems).List("ReproDivergenceList", vm.DivergenceItems);

    public static UiSurface ReproBundleDir(string? dir) => new UiSurface().Text("ReproBundlePathBox", dir ?? "");

    public static UiSurface LockCleared() => new UiSurface()
        .Text("LockDigestText", "").Text("LockStatusText", "")
        .List("LockPackagesList", Array.Empty<string>()).List("LockUpgradesList", Array.Empty<string>()).List("LockIssuesList", Array.Empty<string>());

    public static UiSurface Lock(OrderLockViewModel vm) => new UiSurface()
        .Text("LockDigestText", vm.DigestText).Text("LockStatusText", vm.StatusText)
        .List("LockPackagesList", vm.PackageItems).List("LockUpgradesList", vm.UpgradeItems).List("LockIssuesList", vm.IssueItems);

    public static UiSurface ReflowStatus(string text) => new UiSurface().Text("ReflowJumpStatusText", text);

    public static UiSurface ParamForm(OrderParamFormView form) => new UiSurface()
        .Text("ParamStatusText", form.StatusText).Enable("ParamSaveButton", form.HasSchema && form.CanSave);

    public static UiSurface ParamStatus(string? text) => new UiSurface().Text("ParamStatusText", text ?? "");
}
