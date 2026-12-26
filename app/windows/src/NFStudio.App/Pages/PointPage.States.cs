using System;
using Microsoft.UI.Xaml;
using NFStudio.App.Core.Domain.Ui;

namespace NFStudio.App.Pages;

// UX P0-5 收口：ErrorText 同步到共享 StateView；要点库清空 / 引用为空走共享 StateView。
public sealed partial class PointPage
{
    protected override void OnPageStateReady() => PageStateBinder.BindError(ErrorState, ErrorText);

    private void OnErrorStateAction(object? sender, EventArgs e) => OnCreate(this, new RoutedEventArgs());

    private void ResetPointsState() { PointsEmptyState.Hide(); PointsList.Visibility = Visibility.Visible; }

    private void ShowPointsEmpty(string message) { PointsList.Visibility = Visibility.Collapsed; PointsEmptyState.Show(PageStates.PointLibraryEmpty(message)); }

    private void OnPointsEmptyAction(object? sender, EventArgs e) => NewTitleBox.Focus(FocusState.Programmatic);

    private void ResetUsageState() { UsageEmptyState.Hide(); UsageList.Visibility = Visibility.Visible; }

    private void ShowUsageEmpty(string message) { UsageList.Visibility = Visibility.Collapsed; UsageEmptyState.Show(PageStates.PointNoUsage(message)); }

    private void OnUsageEmptyAction(object? sender, EventArgs e) => LoadUsage(_point?.Id ?? "");
}
