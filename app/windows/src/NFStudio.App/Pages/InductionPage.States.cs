using System;
using Microsoft.UI.Xaml;
using NFStudio.App.Core.Domain.Ui;

namespace NFStudio.App.Pages;

// UX P0-5 第二批：样例反推向导的共享空/错误状态（文案在 Core PageStates）。
public sealed partial class InductionPage
{
    private void ShowNoIssues()
    {
        IssuesList.Visibility = Visibility.Collapsed;
        IssuesEmptyState.Show(PageStates.InductionNoIssues());
    }

    private void HideNoIssues()
    {
        IssuesEmptyState.Hide();
        IssuesList.Visibility = Visibility.Visible;
    }

    private void OnIssuesEmptyAction(object? sender, EventArgs e) => ConfirmApplyCheck.Focus(FocusState.Programmatic);

    private void OnErrorAction(object? sender, EventArgs e) => OnCheck(this, new RoutedEventArgs());
}
