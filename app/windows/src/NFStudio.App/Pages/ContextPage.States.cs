using System;
using Microsoft.UI.Xaml;
using NFStudio.App.Core.Domain.Ui;

namespace NFStudio.App.Pages;

// UX P0-5 收口：ErrorText 同步到共享 StateView；问题清单 / 无效清单的空态也走共享 StateView。
public sealed partial class ContextPage
{
    protected override void OnPageStateReady() => PageStateBinder.BindError(ErrorState, ErrorText);

    private void OnErrorStateAction(object? sender, EventArgs e) => OnAssemble(this, new RoutedEventArgs());

    private void ResetIssuesStates() { IssuesEmptyState.Hide(); InvalidEmptyState.Hide(); IssuesList.Visibility = Visibility.Visible; }

    private void ShowIssuesEmpty(string message) { InvalidEmptyState.Hide(); IssuesList.Visibility = Visibility.Collapsed; IssuesEmptyState.Show(PageStates.ContextNoIssues(message)); }

    private void ShowInvalidEmpty(string message) { IssuesEmptyState.Hide(); IssuesList.Visibility = Visibility.Collapsed; InvalidEmptyState.Show(PageStates.ContextNoInvalid(message)); }

    private void OnIssuesEmptyAction(object? sender, EventArgs e) => OnAssemble(this, new RoutedEventArgs());

    private void OnInvalidEmptyAction(object? sender, EventArgs e) => OnList(this, new RoutedEventArgs());
}
