using System;
using Microsoft.UI.Xaml;
using NFStudio.App.Core.Domain.Ui;

namespace NFStudio.App.Pages;

// UX P0-5 收口：ErrorText 同步到共享 StateView；候选 / 缺项空清单走共享 StateView。
public sealed partial class ProviderPage
{
    protected override void OnPageStateReady() => PageStateBinder.BindError(ErrorState, ErrorText);

    private void OnErrorStateAction(object? sender, EventArgs e) => OnPlan(this, new RoutedEventArgs());

    private void ResetCandidateState() { CandidateEmptyState.Hide(); CandidateList.Visibility = Visibility.Visible; }

    private void ShowCandidateEmpty(string message) { CandidateList.Visibility = Visibility.Collapsed; CandidateEmptyState.Show(PageStates.ProviderNoCandidates(message)); }

    private void OnCandidateEmptyAction(object? sender, EventArgs e) => OnPlan(this, new RoutedEventArgs());

    private void ResetMissingState() { MissingEmptyState.Hide(); MissingList.Visibility = Visibility.Visible; }

    private void ShowMissingEmpty(string message) { MissingList.Visibility = Visibility.Collapsed; MissingEmptyState.Show(PageStates.ProviderNoMissing(message)); }

    private void OnMissingEmptyAction(object? sender, EventArgs e) => OnPlan(this, new RoutedEventArgs());
}
