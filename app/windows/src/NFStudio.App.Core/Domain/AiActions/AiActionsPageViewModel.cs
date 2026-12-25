namespace NFStudio.App.Core.Domain.AiActions;

/// <summary>A-02：AiActionsPage 的 typed 状态。CurrentAction 是最近一次动作投影（preview/show/apply/undo/redo/reject 共用）；
/// preview 的 session_id/action_id 自动回填判定在这里（旧代码读 r[key] is not null + S(...)）。</summary>
public sealed class AiActionsPageViewModel
{
    public AiActionView? CurrentAction { get; private set; }

    public void ApplyAction(AiActionView action)
    {
        ArgumentNullException.ThrowIfNull(action);
        CurrentAction = action;
    }

    public void Reset() => CurrentAction = null;

    /// <summary>旧 Preview 条件：session_id 非 null 且 S(session_id) 非空且 SessionBox 输入 trim 后为空。</summary>
    public bool ShouldFillSession(string? sessionBoxText) =>
        CurrentAction is { HasSessionId: true } action && action.SessionId.Length > 0 &&
        (sessionBoxText ?? "").Trim().Length == 0;

    /// <summary>旧 Preview 的回填文本：S(r["session_id"])。</summary>
    public string SessionFillText => CurrentAction?.SessionId ?? "";

    /// <summary>旧 Preview 条件：action_id 非 null 且 ActionIdBox 输入 trim 后为空（空串也会回填）。</summary>
    public bool ShouldFillActionId(string? actionIdBoxText) =>
        CurrentAction is { HasActionId: true } && (actionIdBoxText ?? "").Trim().Length == 0;

    /// <summary>旧 Preview 的回填文本：S(r["action_id"])。</summary>
    public string ActionIdFillText => CurrentAction?.ActionId ?? "";
}
