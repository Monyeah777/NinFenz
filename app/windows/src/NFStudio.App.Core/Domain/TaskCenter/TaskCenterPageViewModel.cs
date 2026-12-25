namespace NFStudio.App.Core.Domain.TaskCenter;

/// <summary>A-02：TaskCenterPage 的 typed 状态：任务 id 列表、最近一次展示的任务/列表/日志/复核。
/// 旧页只有 `_taskIds` 列表需要跨回调保持；其余 typed 视图按展示节奏替换。
/// 不接触 JSON 或 XAML、不发服务调用、不保留原始响应。</summary>
public sealed class TaskCenterPageViewModel
{
    private readonly List<string> _taskIds = new();
    public IReadOnlyList<string> TaskIds => _taskIds;
    public TaskCenterTaskView? CurrentTask { get; private set; }
    public TaskCenterListView? Listing { get; private set; }
    public TaskCenterLogsView? CurrentLogs { get; private set; }
    public TaskCenterVerifyView? Verification { get; private set; }

    /// <summary>旧 RenderTask：记录最近展示的任务（null 结果不覆盖上一次成功展示）。</summary>
    public void AcceptTask(TaskCenterTaskView task)
    {
        ArgumentNullException.ThrowIfNull(task);
        CurrentTask = task;
    }

    /// <summary>旧 OnList：清空并重建 _taskIds；顺序与列表行一致。</summary>
    public void AcceptList(TaskCenterListView view)
    {
        ArgumentNullException.ThrowIfNull(view);
        Listing = view;
        _taskIds.Clear();
        foreach (var task in view.Tasks) _taskIds.Add(task.Id);
    }

    /// <summary>旧 OnTaskSelected：越界返回空串。</summary>
    public string TaskIdAt(int index) => index >= 0 && index < _taskIds.Count ? _taskIds[index] : "";

    public void AcceptLogs(TaskCenterLogsView logs)
    {
        ArgumentNullException.ThrowIfNull(logs);
        CurrentLogs = logs;
    }

    public void AcceptVerify(TaskCenterVerifyView verify)
    {
        ArgumentNullException.ThrowIfNull(verify);
        Verification = verify;
    }

    public void Clear()
    {
        _taskIds.Clear();
        CurrentTask = null;
        Listing = null;
        CurrentLogs = null;
        Verification = null;
    }
}
