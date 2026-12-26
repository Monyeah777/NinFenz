using System;
using Microsoft.UI.Xaml;
using NFStudio.App.Core.Domain.Ui;

namespace NFStudio.App.Pages;

// UX P0-5 收口：ErrorText 的每次变化同步到共享 StateView；无 issue 的空清单也走共享 StateView。
public sealed partial class AiActionsPage
{
    protected override void OnPageStateReady() => PageStateBinder.BindError(ErrorState, ErrorText);

    private void OnErrorStateAction(object? sender, EventArgs e) => OnPreview(this, new RoutedEventArgs());

    private void ResetIssuesState() { IssuesEmptyState.Hide(); IssuesList.Visibility = Visibility.Visible; }

    private void ShowIssuesEmpty(string message) { IssuesList.Visibility = Visibility.Collapsed; IssuesEmptyState.Show(PageStates.AiActionsNoIssues(message)); }

    private void OnIssuesEmptyAction(object? sender, EventArgs e) => OnPreview(this, new RoutedEventArgs());
}
