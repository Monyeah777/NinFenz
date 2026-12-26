using System;
using Microsoft.UI.Xaml;
using NFStudio.App.Core.Domain.Ui;

namespace NFStudio.App.Pages;

// UX P0-5 第二批：约束包页的共享空/错误状态（文案在 Core PageStates）。
public sealed partial class ConstraintPage
{
    private void ResetStateViews()
    {
        ErrorState.Hide();
        ViolationsEmptyState.Hide();
        ViolationList.Visibility = Visibility.Visible;
    }

    private void ShowNoViolations()
    {
        ViolationList.Visibility = Visibility.Collapsed;
        ViolationsEmptyState.Show(PageStates.ConstraintNoViolations());
    }

    private void HideNoViolations()
    {
        ViolationsEmptyState.Hide();
        ViolationList.Visibility = Visibility.Visible;
    }

    private void ShowConstraintFailure(string detail)
    {
        ErrorText.Text = detail;
        ErrorState.Show(PageStates.ConstraintEvalFailed(detail));
    }

    private void ShowConstraintServiceUnavailable()
    {
        ErrorText.Text = UxText.Format("UxCode_Constraint_ServiceNotReadyFormat", _svc.Error ?? UxText.Get("UxCode_PageUi_TryAgainLater"));
        ErrorState.Show(PageStates.ConstraintServiceUnavailable(_svc.Error));
    }

    private void OnViolationsEmptyAction(object? sender, EventArgs e) => OnClear(this, new RoutedEventArgs());

    private void OnErrorAction(object? sender, EventArgs e) => OnList(this, new RoutedEventArgs());
}
