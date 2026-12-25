namespace NFStudio.App.Core.Tests;

/// <summary>A-05: page cancellation scope + stale-continuation suppression (pure logic, no UI).</summary>
public static class PageOperationScopeTests
{
    public static void Run(Action<bool, string> check)
    {
        var scope = new PageOperationScope();
        var lease = scope.Begin();
        check(scope.IsCurrent(lease), "A-05 lease starts current");
        check(!lease.Token.IsCancellationRequested, "A-05 token starts active");

        // Leaving the page cancels the token and invalidates the lease before any late result arrives.
        var gate = new TaskCompletionSource<int>(TaskCreationOptions.RunContinuationsAsynchronously);
        var applied = 0;
        var pending = scope.RunAsync(lease, _ => gate.Task, _ => applied++);
        scope.Cancel();
        check(lease.Token.IsCancellationRequested, "A-05 cancel marks page token cancelled");
        check(!scope.IsCurrent(lease), "A-05 cancelled lease is not current");
        gate.SetResult(42);
        check(!pending.GetAwaiter().GetResult(), "A-05 stale continuation reports not applied");
        check(applied == 0, "A-05 stale continuation never touches UI");

        // Re-entering a cached page must get a fresh token; the old lease stays stale.
        scope.EnsureActive();
        var second = scope.Begin();
        check(!second.Token.IsCancellationRequested, "A-05 re-entry re-arms token");
        check(second.Token != lease.Token, "A-05 re-entry rotates token");
        check(scope.IsCurrent(second) && !scope.IsCurrent(lease), "A-05 old lease stays stale after re-entry");
        var currentApplied = 0;
        var appliedNow = scope.RunAsync(second, _ => Task.FromResult(7), v => currentApplied = v).GetAwaiter().GetResult();
        check(appliedNow && currentApplied == 7, "A-05 current continuation applies once");

        // Cancellation during await is swallowed by RunAsync; the apply callback is not called.
        scope.EnsureActive();
        var third = scope.Begin();
        var cancelledApplied = 0;
        var delayed = scope.RunAsync(third, async ct => { await Task.Delay(Timeout.Infinite, ct); return 0; }, _ => cancelledApplied++);
        scope.Cancel();
        check(!delayed.GetAwaiter().GetResult(), "A-05 await cancellation is swallowed");
        check(cancelledApplied == 0, "A-05 cancelled await never applies");

        // BackgroundWork cancellation boundary: pre-cancelled work never starts; active work still returns.
        using var cts = new CancellationTokenSource();
        cts.Cancel();
        var neverRan = false;
        var skipped = BackgroundWork.Run(() => { neverRan = true; return 1; }, cts.Token);
        check(skipped.IsCanceled && !neverRan, "A-05 pre-cancelled background work does not start");
        var ran = BackgroundWork.Run(() => 9, CancellationToken.None).GetAwaiter().GetResult();
        check(ran == 9, "A-05 uncancelled background work returns its value");

        // Cancellation is idempotent and a cancelled scope refuses new work until re-armed.
        scope.Cancel();
        var refused = 0;
        var refusedApplied = scope.RunAsync(scope.Begin(), _ => Task.FromResult(1), _ => refused++).GetAwaiter().GetResult();
        check(!refusedApplied && refused == 0, "A-05 cancelled scope refuses new work");
    }
}
