using System;
using Microsoft.UI.Xaml;
using NFStudio.App.Core.Domain.Ui;

namespace NFStudio.App.Pages;

// UX P0-5 第二批：槽位任务页的共享空/错误状态（文案在 Core PageStates）。
public sealed partial class SlotTasksPage
{
    private void ResetStateViews()
    {
        ErrorState.Hide();
        IssuesEmptyState.Hide();
        IssuesList.Visibility = Visibility.Visible;
    }

    private void ShowNoIssues()
    {
        IssuesList.Visibility = Visibility.Collapsed;
        IssuesEmptyState.Show(PageStates.SlotTasksNoIssues());
    }

    private void HideNoIssues()
    {
        IssuesEmptyState.Hide();
        IssuesList.Visibility = Visibility.Visible;
    }

    private void ShowSlotTasksFailure(string detail)
    {
        ErrorText.Text = detail;
        ErrorState.Show(PageStates.SlotTasksFailed(detail));
    }

    private void ShowSlotTasksServiceUnavailable()
    {
        ErrorText.Text = UxText.Format("UxCode_SlotTasks_ServiceNotReadyFormat", _svc.Error ?? UxText.Get("UxCode_PageUi_TryAgainLater"));
        ErrorState.Show(PageStates.SlotTasksServiceUnavailable(_svc.Error));
    }

    private void OnIssuesEmptyAction(object? sender, EventArgs e) => ConfirmCheckBox.Focus(FocusState.Programmatic);

    private void OnErrorAction(object? sender, EventArgs e) => OnValidate(this, new RoutedEventArgs());
}
