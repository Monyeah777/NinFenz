using System;
using Microsoft.UI.Xaml;
using NFStudio.App.Core.Domain.Ui;

namespace NFStudio.App.Pages;

// UX P0-5 第二批：输入指纹锁页的共享空/错误状态（文案在 Core PageStates）。
public sealed partial class InputLockPage
{
    private void ResetStateViews()
    {
        ErrorState.Hide();
        DiffErrorState.Hide();
        EntriesEmptyState.Hide();
        DiffEmptyState.Hide();
        EntriesList.Visibility = Visibility.Visible;
        DiffList.Visibility = Visibility.Visible;
    }

    private void HideErrorViews()
    {
        ErrorState.Hide();
        DiffErrorState.Hide();
    }

    private void HideDiffStateViews()
    {
        DiffErrorState.Hide();
        ErrorState.Hide();
        HideDiffEmpty();
    }

    private void ShowEntriesEmpty()
    {
        EntriesList.Visibility = Visibility.Collapsed;
        EntriesEmptyState.Show(PageStates.InputLockNoInputs());
    }

    private void HideEntriesEmpty()
    {
        EntriesEmptyState.Hide();
        EntriesList.Visibility = Visibility.Visible;
    }

    private void ShowDiffEmpty()
    {
        DiffList.Visibility = Visibility.Collapsed;
        DiffEmptyState.Show(PageStates.InputLockNoDiff());
    }

    private void HideDiffEmpty()
    {
        DiffEmptyState.Hide();
        DiffList.Visibility = Visibility.Visible;
    }

    private void ShowInputLockFailure(string detail)
    {
        ErrorText.Text = detail;
        ErrorState.Show(PageStates.InputLockFailed(detail));
    }

    private void ShowInputLockDiffFailure(string detail)
    {
        ErrorText.Text = detail;
        DiffErrorState.Show(PageStates.InputLockDiffFailed(detail));
    }

    private void ShowInputLockServiceUnavailable()
    {
        ErrorText.Text = UxText.Format("UxCode_InputLock_ServiceNotReadyFormat", _svc.Error ?? UxText.Get("UxCode_InputLock_TryAgainLater"));
        ErrorState.Show(PageStates.InputLockServiceUnavailable(_svc.Error));
    }

    private void OnEntriesEmptyAction(object? sender, EventArgs e) => Frame.Navigate(typeof(OrdersPage), ServiceGraph.Current);

    private void OnDiffEmptyAction(object? sender, EventArgs e) => Frame.Navigate(typeof(OrdersPage), ServiceGraph.Current);

    private void OnErrorAction(object? sender, EventArgs e) => OnBuild(this, new RoutedEventArgs());

    private void OnDiffErrorAction(object? sender, EventArgs e) => OnDiff(this, new RoutedEventArgs());
}
