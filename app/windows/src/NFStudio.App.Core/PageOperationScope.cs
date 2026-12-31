namespace NFStudio.App.Core;

/// <summary>A-05: a page-level cancellation scope. Begin() hands out the token + epoch for one
/// navigation; Cancel() (OnNavigatedFrom) cancels in-flight work; EnsureActive() (OnNavigatedTo)
/// rotates to a fresh token when a cached page is entered again. A late continuation can never
/// match an old lease, so it cannot write to UI that has already been left.</summary>
public sealed class PageOperationScope
{
    private readonly object _gate = new();
    private CancellationTokenSource? _active = new();
    private long _epoch;

    /// <summary>Token for work started now. After Cancel() it stays cancelled until EnsureActive().</summary>
    public CancellationToken Token => Begin().Token;

    /// <summary>Snapshot the current navigation so a continuation can be checked with IsCurrent.</summary>
    public PageOperationLease Begin()
    {
        lock (_gate) return new PageOperationLease(_epoch, _active?.Token ?? new(canceled: true));
    }

    /// <summary>OnNavigatedTo: make sure a freshly entered page has a live CTS. Idempotent while active.</summary>
    public void EnsureActive()
    {
        lock (_gate)
        {
            if (_active is not null) return;
            _active = new CancellationTokenSource();
            _epoch++;
        }
    }

    /// <summary>OnNavigatedFrom: cancel the live CTS and invalidate every lease issued before it.</summary>
    public void Cancel()
    {
        CancellationTokenSource retired;
        lock (_gate)
        {
            if (_active is null) return;
            retired = _active;
            _active = null;
            _epoch++;
        }
        // Callbacks can wait on work that re-enters the scope. Only the detached source is ours.
        try { retired.Cancel(); }
        catch (AggregateException ex) { StartupDiag.WriteCrash(ex, "page_cancellation"); }
        finally { retired.Dispose(); }
    }

    /// <summary>True only while the lease is from the live, uncancelled navigation.</summary>
    public bool IsCurrent(PageOperationLease lease)
    {
        lock (_gate)
            return _active is not null && lease.Epoch == _epoch && lease.Token == _active.Token;
    }

    /// <summary>Await background work and apply its result only if the page is still the current lease.
    /// Cancellation triggered by leaving the page is swallowed; other failures reach the caller.</summary>
    public async Task<bool> RunAsync<T>(PageOperationLease lease, Func<CancellationToken, Task<T>> work, Action<T> apply)
    {
        ArgumentNullException.ThrowIfNull(work);
        ArgumentNullException.ThrowIfNull(apply);
        if (!IsCurrent(lease)) return false;
        T result;
        try
        {
            result = await work(lease.Token).ConfigureAwait(true);
        }
        catch (OperationCanceledException) when (lease.Token.IsCancellationRequested)
        {
            return false;
        }
        if (!IsCurrent(lease)) return false;
        apply(result);
        return true;
    }
}

/// <summary>A-05: the token + epoch captured for one page operation.</summary>
public readonly record struct PageOperationLease(long Epoch, CancellationToken Token);
