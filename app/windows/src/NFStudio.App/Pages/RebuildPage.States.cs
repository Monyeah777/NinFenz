using System;
using Microsoft.UI.Xaml;
using NFStudio.App.Core.Domain.Ui;

namespace NFStudio.App.Pages;

// UX P0-5 第二批：重建验证页的共享加载/空/错误状态（文案在 Core PageStates）。
public sealed partial class RebuildPage
{
    private void ResetStateViews()
    {
        ErrorState.Hide();
        EntriesEmptyState.Hide();
        EntriesList.Visibility = Visibility.Visible;
    }

    private void ShowEntriesEmpty()
    {
        EntriesList.Visibility = Visibility.Collapsed;
        EntriesEmptyState.Show(PageStates.RebuildNoEntries());
    }

    private void HideEntriesEmpty()
    {
        EntriesEmptyState.Hide();
        EntriesList.Visibility = Visibility.Visible;
    }

    private void ShowRebuildFailure(string detail)
    {
        ErrorText.Text = detail;
        ErrorState.Show(PageStates.RebuildFailed(detail));
    }

    private void ShowRebuildServiceUnavailable()
    {
        ErrorText.Text = UxText.Format("UxCode_Rebuild_ServiceNotReadyFormat", _svc.Error ?? UxText.Get("UxCode_PageUi_TryAgainLater"));
        ErrorState.Show(PageStates.RebuildServiceUnavailable(_svc.Error));
    }

    private void OnEntriesEmptyAction(object? sender, EventArgs e) => OnVerify(this, new RoutedEventArgs());

    private void OnErrorAction(object? sender, EventArgs e) => OnVerify(this, new RoutedEventArgs());
}
