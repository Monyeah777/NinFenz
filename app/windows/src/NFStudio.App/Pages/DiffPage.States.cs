using System;
using Microsoft.UI.Xaml;
using NFStudio.App.Core.Domain.Ui;

namespace NFStudio.App.Pages;

// UX P0-5 收口：ErrorText 同步到共享 StateView；两次结果一致时的空变更清单走共享 StateView。
public sealed partial class DiffPage
{
    protected override void OnPageStateReady() => PageStateBinder.BindError(ErrorState, ErrorText);

    private void OnErrorStateAction(object? sender, EventArgs e) => OnBuild(this, new RoutedEventArgs());

    private void ResetChangesState() { ChangesEmptyState.Hide(); ChangesList.Visibility = Visibility.Visible; }

    private void ShowChangesEmpty(string message) { ChangesList.Visibility = Visibility.Collapsed; ChangesEmptyState.Show(PageStates.DiffNoChanges(message)); }

    private void OnChangesEmptyAction(object? sender, EventArgs e) => OnBuild(this, new RoutedEventArgs());
}
