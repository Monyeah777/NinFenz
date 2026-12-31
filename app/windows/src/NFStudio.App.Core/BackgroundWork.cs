namespace NFStudio.App.Core;

/// <summary>SR-17：UI 事件的共享后台调度入口（与 Task.Run 等价，集中一处便于审计默认调度器/不捕获上下文）。</summary>
public static class BackgroundWork
{
    public static Task Run(Action work) =>
        Task.Factory.StartNew(work, default, TaskCreationOptions.DenyChildAttach, TaskScheduler.Default);

    public static Task<T> Run<T>(Func<T> work) =>
        Task.Factory.StartNew(work, default, TaskCreationOptions.DenyChildAttach, TaskScheduler.Default);

    /// <summary>A-05: background work with a cancellation boundary. A token cancelled before the
    /// work starts yields a cancelled task; a token cancelled while synchronous work is running
    /// discards that work's result (the native/blocking call itself is not aborted).</summary>
    public static Task<T> Run<T>(Func<T> work, CancellationToken cancellationToken)
    {
        ArgumentNullException.ThrowIfNull(work);
        if (cancellationToken.IsCancellationRequested) return Task.FromCanceled<T>(cancellationToken);
        return Task.Run(() =>
        {
            cancellationToken.ThrowIfCancellationRequested();
            var result = work();
            cancellationToken.ThrowIfCancellationRequested();
            return result;
        }, cancellationToken);
    }
}
