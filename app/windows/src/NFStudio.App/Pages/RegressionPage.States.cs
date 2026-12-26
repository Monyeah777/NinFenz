using System;
using Microsoft.UI.Xaml;
using NFStudio.App.Core.Domain.Ui;

namespace NFStudio.App.Pages;

// UX P0-5 第二批：样例回归页的共享空/错误状态（文案在 Core PageStates）。
public sealed partial class RegressionPage
{
    private void ResetStateViews()
    {
        ErrorState.Hide();
        CasesEmptyState.Hide();
        CasesList.Visibility = Visibility.Visible;
    }

    private void ShowCasesEmpty()
    {
        CasesList.Visibility = Visibility.Collapsed;
        CasesEmptyState.Show(PageStates.RegressionNoCases());
    }

    private void HideCasesEmpty()
    {
        CasesEmptyState.Hide();
        CasesList.Visibility = Visibility.Visible;
    }

    private void ShowRegressionFailure(string detail)
    {
        ErrorText.Text = detail;
        ErrorState.Show(PageStates.RegressionFailed(detail));
    }

    private void ShowRegressionServiceUnavailable()
    {
        ErrorText.Text = UxText.Format("UxCode_Regression_ServiceNotReadyFormat", _svc.Error ?? UxText.Get("UxCode_Regression_TryAgainLater"));
        ErrorState.Show(PageStates.RegressionServiceUnavailable(_svc.Error));
    }

    private void OnCasesEmptyAction(object? sender, EventArgs e)
    {
        ChangedBox.Text = "";
        OnRun(this, new RoutedEventArgs());
    }

    private void OnErrorAction(object? sender, EventArgs e) => OnRun(this, new RoutedEventArgs());
}
