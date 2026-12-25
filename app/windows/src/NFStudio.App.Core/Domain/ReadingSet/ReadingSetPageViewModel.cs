namespace NFStudio.App.Core.Domain.ReadingSet;

/// <summary>A-02：ReadingSetPage 的 typed 状态：最近一次展示的读集 / 复核 / 列表 / 门禁 / 引用校验 / 写回执。
/// 旧页没有跨回调的 JSON 字段；这些 typed 视图按成功回调用替换节奏保存，供测试与后续扩展，
/// 不接触 JSON 或 XAML、不发服务调用、不保留原始响应。</summary>
public sealed class ReadingSetPageViewModel
{
    public ReadingSetView? LastSet { get; private set; }
    public ReadingSetVerifyView? LastVerify { get; private set; }
    public ReadingSetListView? LastList { get; private set; }
    public ReadingSetGateView? LastGate { get; private set; }
    public ReadingSetCitesView? LastCites { get; private set; }
    public ReadingSetOperationView? LastOperation { get; private set; }

    /// <summary>build / show 成功取得的读集。</summary>
    public void AcceptSet(ReadingSetView view)
    {
        ArgumentNullException.ThrowIfNull(view);
        LastSet = view;
    }

    /// <summary>verify 复核报告（ok=false 仍是报告）。</summary>
    public void AcceptVerify(ReadingSetVerifyView view)
    {
        ArgumentNullException.ThrowIfNull(view);
        LastVerify = view;
    }

    /// <summary>list 列表结果。</summary>
    public void AcceptList(ReadingSetListView view)
    {
        ArgumentNullException.ThrowIfNull(view);
        LastList = view;
    }

    /// <summary>gate 门禁（allowed=false 仍是成功报告）。</summary>
    public void AcceptGate(ReadingSetGateView view)
    {
        ArgumentNullException.ThrowIfNull(view);
        LastGate = view;
    }

    /// <summary>cites 引用校验报告（ok=false 仍是成功报告）。</summary>
    public void AcceptCites(ReadingSetCitesView view)
    {
        ArgumentNullException.ThrowIfNull(view);
        LastCites = view;
    }

    /// <summary>save / attach 回执。</summary>
    public void AcceptOperation(ReadingSetOperationView view)
    {
        ArgumentNullException.ThrowIfNull(view);
        LastOperation = view;
    }

    public void Clear()
    {
        LastSet = null;
        LastVerify = null;
        LastList = null;
        LastGate = null;
        LastCites = null;
        LastOperation = null;
    }
}
