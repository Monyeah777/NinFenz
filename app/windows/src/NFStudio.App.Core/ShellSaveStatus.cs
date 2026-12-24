namespace NFStudio.App.Core;

/// <summary>UX P1-2：壳层保存状态（「我的动作」编辑器）。Idle 不显示；Dirty/Saving/Saved/Failed 显示在壳层工具条。</summary>
public enum ShellSavePhase { Idle, Dirty, Saving, Saved, Failed }

public sealed record ShellSaveState(ShellSavePhase Phase, string Detail = "")
{
    public static readonly ShellSaveState Idle = new(ShellSavePhase.Idle);
    public bool HasStatus => Phase != ShellSavePhase.Idle;

    public string Text => Phase switch
    {
        ShellSavePhase.Dirty => ActionUndoCopy.SaveDirty(),
        ShellSavePhase.Saving => ActionUndoCopy.SaveSaving(),
        ShellSavePhase.Saved => ActionUndoCopy.SaveSavedDetail(Detail),
        ShellSavePhase.Failed => ActionUndoCopy.SaveFailed(Detail),
        _ => "",
    };
}

/// <summary>纯状态机（可单测）：Idle → Dirty → Saving → Saved；失败落在 Failed，细节只带 code，不显示内部编号。</summary>
public sealed class ShellSaveTracker
{
    public ShellSaveState State { get; private set; } = ShellSaveState.Idle;

    private ShellSaveState Set(ShellSavePhase phase, string detail = "")
    {
        State = phase == ShellSavePhase.Idle ? ShellSaveState.Idle : new ShellSaveState(phase, detail ?? "");
        return State;
    }

    public ShellSaveState MarkDirty(string detail = "") => Set(ShellSavePhase.Dirty, detail);
    public ShellSaveState BeginSave(string detail = "") => Set(ShellSavePhase.Saving, detail);
    public ShellSaveState Succeed(string detail = "") => Set(ShellSavePhase.Saved, detail);
    public ShellSaveState Fail(string detail = "") => Set(ShellSavePhase.Failed, detail);
    public ShellSaveState Reset() => Set(ShellSavePhase.Idle);
}

/// <summary>
/// 页面 → 壳层的轻量通知总线：我的动作编辑器报告保存状态（Dirty/Saving/Saved/Failed），
/// AI 动作页在 apply/undo/redo/session-undo 成功后通知壳层重新读取可撤销栈。
/// 壳层（MainWindow）订阅并渲染，页面不直接触碰 MainWindow 控件。
/// </summary>
public static class ShellActivity
{
    public static ShellSaveTracker Save { get; } = new();
    public static event Action<ShellSaveState>? SaveStateChanged;
    public static event Action? ActionJournalChanged;

    public static void ReportDirty(string detail = "") => Publish(Save.MarkDirty(detail));
    public static void ReportSaving(string detail = "") => Publish(Save.BeginSave(detail));
    public static void ReportSaved(string detail = "") => Publish(Save.Succeed(detail));
    public static void ReportSaveFailed(string detail = "") => Publish(Save.Fail(detail));
    public static void ResetSave() => Publish(Save.Reset());
    public static void NotifyActionJournalChanged() => ActionJournalChanged?.Invoke();

    private static void Publish(ShellSaveState state) => SaveStateChanged?.Invoke(state);
}
