namespace NFStudio.App.Core;

/// <summary>A-05: a page-level cancellation scope. Begin() hands out the token + epoch for one
/// navigation; Cancel() (OnNavigatedFrom) cancels in-flight work; EnsureActive() (OnNavigatedTo)
/// rotates to a fresh token when a cached page is entered again. A late continuation can never
/// match an old lease, so it cannot write to UI that has already been left.</summary>
public sealed class PageOperationScope
{
    private readonly object _gate = new();
    private CancellationTokenSource _cts = new();
    private long _epoch;

    /// <summary>Token for work started now. After Cancel() it stays cancelled until EnsureActive().</summary>
    public CancellationToken Token
    {
        get { lock (_gate) return _cts.Token; }
    }

    /// <summary>Snapshot the current navigation so a continuation can be checked with IsCurrent.</summary>
    public PageOperationLease Begin()
    {
        lock (_gate) return new PageOperationLease(_epoch, _cts.Token);
    }

    /// <summary>OnNavigatedTo: make sure a freshly entered page has a live CTS. Idempotent while active.</summary>
    public void EnsureActive()
    {
        lock (_gate)
        {
            if (!_cts.IsCancellationRequested) return;
            _cts.Dispose();
            _cts = new CancellationTokenSource();
            _epoch++;
        }
    }

    /// <summary>OnNavigatedFrom: cancel the live CTS and invalidate every lease issued before it.</summary>
    public void Cancel()
    {
        lock (_gate)
        {
            if (_cts.IsCancellationRequested) return;
            _epoch++;
            _cts.Cancel();
        }
    }

    /// <summary>True only while the lease is from the live, uncancelled navigation.</summary>
    public bool IsCurrent(PageOperationLease lease)
    {
        lock (_gate)
            return lease.Epoch == _epoch && lease.Token == _cts.Token && !lease.Token.IsCancellationRequested;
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
