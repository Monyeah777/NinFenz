using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Navigation;
using NFStudio.App.Core;

namespace NFStudio.App.Pages;

/// <summary>A-05: shared lifetime for every Studio page. OnNavigatedTo arms a fresh CTS when the
/// previous navigation cancelled it; OnNavigatedFrom cancels the CTS and invalidates its lease.
/// Pages consume <see cref="PageOps"/> / <see cref="PageToken"/> for long operations.</summary>
public abstract class CancellablePage : Page
{
    private readonly PageOperationScope _pageOps = new();
    private bool _bound;

    protected PageOperationScope PageOps => _pageOps;
    protected CancellationToken PageToken => _pageOps.Token;

    /// <summary>UX P0-5 收口：导航就绪后把本页的共享 StateView 接到状态源。</summary>
    protected virtual void OnPageStateReady() { }

    protected override void OnNavigatedTo(NavigationEventArgs e)
    {
        _pageOps.EnsureActive();
        base.OnNavigatedTo(e);
        if (!_bound)
        {
            PageConsent.Attach(this);
            PageRows.Attach(this);
            _bound = true;
        }
        OnPageStateReady();
    }

    protected override void OnNavigatedFrom(NavigationEventArgs e)
    {
        _pageOps.Cancel();
        base.OnNavigatedFrom(e);
    }
}
