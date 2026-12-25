namespace NFStudio.App.Core.Domain.HumanConfirm;

/// <summary>A-02：HumanConfirmPage 的 typed 状态：最近一次展示的写回执 / 确认记录 / 复核 / 列表 / 门判定 / 门放行回执。
/// 旧页没有跨回调的 JSON 字段；这些 typed 视图按成功回调用替换节奏保存，供测试与后续扩展，
/// 不接触 JSON 或 XAML、不发服务调用、不保留原始响应。</summary>
public sealed class HumanConfirmPageViewModel
{
    public HumanConfirmOperationView? LastOperation { get; private set; }
    public HumanConfirmConfirmationView? LastConfirmation { get; private set; }
    public HumanConfirmVerifyView? LastVerify { get; private set; }
    public HumanConfirmListView? LastList { get; private set; }
    public HumanConfirmGateView? LastGate { get; private set; }
    public HumanConfirmGateApplyView? LastGateApply { get; private set; }

    /// <summary>confirm / batch 成功回执。</summary>
    public void AcceptOperation(HumanConfirmOperationView view)
    {
        ArgumentNullException.ThrowIfNull(view);
        LastOperation = view;
    }

    /// <summary>show 成功取得的确认记录。</summary>
    public void AcceptConfirmation(HumanConfirmConfirmationView view)
    {
        ArgumentNullException.ThrowIfNull(view);
        LastConfirmation = view;
    }

    /// <summary>verify 复核报告（ok=false 仍是报告）。</summary>
    public void AcceptVerify(HumanConfirmVerifyView view)
    {
        ArgumentNullException.ThrowIfNull(view);
        LastVerify = view;
    }

    /// <summary>list 列表结果。</summary>
    public void AcceptList(HumanConfirmListView view)
    {
        ArgumentNullException.ThrowIfNull(view);
        LastList = view;
    }

    /// <summary>gate 只读门判定（blocked 仍是成功报告）。</summary>
    public void AcceptGate(HumanConfirmGateView view)
    {
        ArgumentNullException.ThrowIfNull(view);
        LastGate = view;
    }

    /// <summary>gate-apply 放行回执。</summary>
    public void AcceptGateApply(HumanConfirmGateApplyView view)
    {
        ArgumentNullException.ThrowIfNull(view);
        LastGateApply = view;
    }

    public void Clear()
    {
        LastOperation = null;
        LastConfirmation = null;
        LastVerify = null;
        LastList = null;
        LastGate = null;
        LastGateApply = null;
    }
}
