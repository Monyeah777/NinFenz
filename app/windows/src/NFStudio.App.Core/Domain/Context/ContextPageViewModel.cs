namespace NFStudio.App.Core.Domain.Context;

/// <summary>A-02：ContextPage 的 typed 状态：上次成功展示的 manifest / list / verify 及当前 issues。
/// 旧页这些值是 Render 局部变量，ClearOutputs 后即清；这里按同样节奏替换，
/// 不接触 JSON 或 XAML、不发服务调用、不保留原始响应。</summary>
public sealed class ContextPageViewModel
{
    public ContextManifestView? Manifest { get; private set; }
    public ContextListView? Listing { get; private set; }
    public ContextVerifyView? Verification { get; private set; }
    public IReadOnlyList<ContextIssueView> Issues { get; private set; } = Array.Empty<ContextIssueView>();

    /// <summary>旧 RenderManifest：显示该清单不再有 verify issues（随后 ShowIssues(null) 显示「（无 issue）」）。</summary>
    public void AcceptManifest(ContextManifestView view)
    {
        ArgumentNullException.ThrowIfNull(view);
        Manifest = view;
        Issues = Array.Empty<ContextIssueView>();
    }

    /// <summary>旧 OnList：清单列表替换摘要，invalid 行替代 issues（后续 ShowIssues 不再适用）。</summary>
    public void AcceptList(ContextListView view)
    {
        ArgumentNullException.ThrowIfNull(view);
        Listing = view;
        Issues = Array.Empty<ContextIssueView>();
    }

    /// <summary>旧 RenderVerify：verify 响应的 issues（只含对象项）成为当前 issue 行，ShowIssues 逐条显示。
    /// verify 不改变 Manifest。</summary>
    public void AcceptVerify(ContextVerifyView view)
    {
        ArgumentNullException.ThrowIfNull(view);
        Verification = view;
        Issues = view.Issues;
    }

    /// <summary>旧 ClearOutputs 开始前清空屏幕输出；typed 状态同样清空。</summary>
    public void Clear()
    {
        Manifest = null;
        Listing = null;
        Verification = null;
        Issues = Array.Empty<ContextIssueView>();
    }
}
