namespace NFStudio.App.Core.Domain.CommandPalette;

/// <summary>A-02：CommandPalettePage 的“我的动作”列表读面 typed view。
/// 文本字段保留旧页 (node?.ToJsonString() ?? fallback) / Trim('"') 的取值形态。</summary>
public sealed record CommandPaletteMyActionView
{
    public string Id { get; init; } = "";
    public string Name { get; init; } = "";
    public string Version { get; init; } = "";
    public string StepCount { get; init; } = "";
    public string WriteStepCount { get; init; } = "";
    public string ActionDigest { get; init; } = "";
}

public sealed record CommandPaletteMyActionsView
{
    public IReadOnlyList<CommandPaletteMyActionView> Actions { get; init; } = Array.Empty<CommandPaletteMyActionView>();
    /// <summary>旧 shown：只计对象条目。</summary>
    public int Shown { get; init; }
    public string Total { get; init; } = "0";
    public string InvalidCount { get; init; } = "0";
    public string ListDigest { get; init; } = "";
}
