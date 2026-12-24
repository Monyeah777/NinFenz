namespace NFStudio.App.Core.Domain.Orders;

/// <summary>A-02：V6-02 干跑面板的 typed 展示结果（Draft 预演，不写盘）。</summary>
public sealed record OrderDryRunView(
    string Verdict,
    string StatusText,
    string DigestText,
    string SummaryText,
    IReadOnlyList<string> SlotItems,
    IReadOnlyList<string> SlotDetails,
    IReadOnlyList<string> StepItems,
    IReadOnlyList<string> IssueItems);

/// <summary>A-02：V6-05 可满足性预检面板的 typed 展示结果。</summary>
public sealed record OrderCanBuildView(
    string Verdict,
    string VerdictText,
    string DigestText,
    string SummaryText,
    IReadOnlyList<string> RequirementItems,
    IReadOnlyList<string> BlockerItems,
    IReadOnlyList<string> BlockerDetails,
    IReadOnlyList<string> BlockerPaths);

/// <summary>A-03：V6-05 阻断定位的可绑定结果（页面只应用 SelectedIndex 与文本）。</summary>
public sealed record OrderBlockerJump(bool SelectSlot, int SlotIndex, string DetailText, string JumpText);

/// <summary>A-02：V6-03 装配解释的片段列表。</summary>
public sealed record OrderExplainListView(
    string StatusText,
    IReadOnlyList<string> FragmentIds,
    IReadOnlyList<string> FragmentItems);

/// <summary>A-02：V6-03 来源卡（quote/provenance/links）。</summary>
public sealed record OrderExplainCardView(
    string CardText,
    IReadOnlyList<string> LinkItems,
    IReadOnlyList<string> LinkKinds,
    IReadOnlyList<string> LinkDocs,
    IReadOnlyList<string> LinkRefs,
    IReadOnlyList<string> LinkIds);

public enum OrderCardApply
{
    None,
    TextOnly,
    Full,
}

public enum OrderParamFieldKind
{
    Text,
    Boolean,
    Enum,
}

/// <summary>A-02：V6-09 参数表一行的 typed 描述（页面据此生成控件，不读 JSON）。</summary>
public sealed record OrderParamFieldView(
    string Name,
    string Label,
    OrderParamFieldKind Kind,
    IReadOnlyList<string> Options,
    string SelectedOption,
    bool Checked,
    string Text);

public sealed record OrderParamFormView(
    string OrderId,
    bool HasSchema,
    bool CanSave,
    string StatusText,
    IReadOnlyList<OrderParamFieldView> Fields);

public enum OrderParamInputKind
{
    Enum,
    Boolean,
    Json,
}

/// <summary>V6-09 保存参数时页面回传的控件值（Core 负责转成 order.parameters 的 JSON）。</summary>
public sealed record OrderParamInput(string Name, OrderParamInputKind Kind, string Text, bool Checked)
{
    public static OrderParamInput ForEnum(string name, string? value) => new(name, OrderParamInputKind.Enum, value ?? "", false);
    public static OrderParamInput ForBoolean(string name, bool value) => new(name, OrderParamInputKind.Boolean, "", value);
    public static OrderParamInput ForJson(string name, string? raw) => new(name, OrderParamInputKind.Json, raw ?? "", false);
}

public enum OrderReproMode
{
    Export,
    Verify,
    Rebuild,
}

/// <summary>A-02：V6-10 复现包导出/只读校验/重建的结果视图。</summary>
public sealed record OrderReproView(
    string StatusText,
    string DigestText,
    string BundleDir,
    IReadOnlyList<string> OutputItems,
    IReadOnlyList<string> MissingItems,
    IReadOnlyList<string> DivergenceItems);

/// <summary>A-02：V6-16 运行锁只读展示/升级提示/校验/显式换锁的结果视图。</summary>
public sealed record OrderLockView(
    string DigestText,
    string StatusText,
    IReadOnlyList<string> PackageItems,
    IReadOnlyList<string> UpgradeItems,
    IReadOnlyList<string> IssueItems);