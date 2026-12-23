namespace NFStudio.App.Core;

/// <summary>SR-17：UI 事件的共享后台调度入口（与 Task.Run 等价，集中一处便于审计默认调度器/不捕获上下文）。</summary>
public static class BackgroundWork
{
    public static Task<T> Run<T>(Func<T> work)
    {
        var task = new Task<T>(work);
        task.Start(TaskScheduler.Default);
        return task;
    }
}
