namespace NFStudio.App.Core.Domain.Start;

/// <summary>A-02：StartPage 的 typed 状态：形态选项、模板/样例列表、当前 state 标识与摘要。
/// 页面经 StartService 直接发起核心调用、StartViewParser 在边界转 typed；列表过滤仅丢掉 JSON null 占位。</summary>
public sealed class StartPageViewModel
{
    public List<StartFormOptionView> Options { get; private set; } = new();
    public List<StartTemplateView> Templates { get; private set; } = new();
    public List<StartSampleView> Samples { get; private set; } = new();
    public string StateId { get; private set; } = "";
    public string FormId { get; private set; } = "";
    public string Digest { get; private set; } = "";

    public void SetStateId(string? id) => StateId = id ?? "";

    public void ApplyOptions(StartOptionsView view)
    {
        ArgumentNullException.ThrowIfNull(view);
        Options = NonNull(view.Options);
    }

    public void ApplyChoices(StartChoicesView? choices)
    {
        Templates = NonNull(choices?.Templates);
        Samples = NonNull(choices?.Samples);
    }

    /// <summary>旧 ApplyState 的字段切换：只有 state 是对象才改 StateId/Digest（并仅在 chosen_form 存在时改 FormId）。</summary>
    public StartStateView? ApplyState(StartTransitionView transition)
    {
        ArgumentNullException.ThrowIfNull(transition);
        var state = transition.State;
        if (state is null) return null;
        StateId = state.Id ?? "";
        Digest = transition.StateDigest ?? "";
        if (state.ChosenForm is not null) FormId = state.ChosenForm.FormId ?? "";
        return state;
    }

    private static List<T> NonNull<T>(List<T?>? items) where T : class
    {
        var list = new List<T>();
        if (items is null) return list;
        foreach (var item in items)
            if (item is not null) list.Add(item);
        return list;
    }
}
