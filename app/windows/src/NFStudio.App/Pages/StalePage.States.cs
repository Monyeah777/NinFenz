using System;
using Microsoft.UI.Xaml;
using NFStudio.App.Core.Domain.Ui;

namespace NFStudio.App.Pages;

// UX P0-5 第二批：数据陈旧页的共享空/错误状态（文案在 Core PageStates）。
public sealed partial class StalePage
{
    private void ShowStaleFailure(string detail)
    {
        SetError(detail);
        ErrorState.Show(PageStates.StaleCheckFailed(detail));
    }

    private void ShowStaleServiceUnavailable()
    {
        SetError(UxText.Format("UxCode_Stale_ServiceNotReadyFormat", _svc.Error ?? UxText.Get("UxCode_PageUi_TryAgainLater")));
        ErrorState.Show(PageStates.StaleServiceUnavailable(_svc.Error));
    }

    private void ShowReportsEmpty()
    {
        StaleList.Visibility = Visibility.Collapsed;
        ReportsEmptyState.Show(PageStates.StaleNoSavedReports());
    }

    private void HideReportsEmpty()
    {
        ReportsEmptyState.Hide();
        StaleList.Visibility = Visibility.Visible;
    }

    private void OnAllFreshAction(object? sender, EventArgs e) => OnShowReports(this, new RoutedEventArgs());

    private void OnReportsEmptyAction(object? sender, EventArgs e) => OnCheck(this, new RoutedEventArgs());

    private void OnErrorAction(object? sender, EventArgs e) => OnCheck(this, new RoutedEventArgs());
}
