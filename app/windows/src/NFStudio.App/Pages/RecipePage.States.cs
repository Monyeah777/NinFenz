using System;
using Microsoft.UI.Xaml;
using NFStudio.App.Core.Domain.Ui;

namespace NFStudio.App.Pages;

// UX P0-5 收口：做法库 / 升级 diff / 迁移预览 / 迁移记录的空清单统一走共享 StateView。
public sealed partial class RecipePage
{
    private bool _previewIssuesRollback;

    private void ShowRecipeListEmpty(string message) { RecipeList.Visibility = Visibility.Collapsed; RecipeListEmptyState.Show(PageStates.RecipeLibraryEmpty(message)); }

    private void OnRecipeListEmptyAction(object? sender, EventArgs e) => OnInduce(this, new RoutedEventArgs());

    private void ResetUpgradeDiffEmpty() { UpgradeDiffEmptyState.Hide(); UpgradeDiffList.Visibility = Visibility.Visible; }

    private void ShowUpgradeDiffEmpty(string sameRaw) { UpgradeDiffList.Visibility = Visibility.Collapsed; UpgradeDiffEmptyState.Show(PageStates.RecipeNoFieldChanges(sameRaw)); }

    private void OnUpgradeDiffEmptyAction(object? sender, EventArgs e) => OnUpgradeDiff(this, new RoutedEventArgs());

    private void ResetPreviewIssuesState() { UpgradePreviewIssuesEmptyState.Hide(); UpgradePreviewIssuesList.Visibility = Visibility.Visible; }

    private void ShowPreviewIssuesEmpty(string detail) { _previewIssuesRollback = false; UpgradePreviewIssuesList.Visibility = Visibility.Collapsed; UpgradePreviewIssuesEmptyState.Show(PageStates.RecipePreviewNoIssues(detail)); }

    private void ShowRollbackPreviewEmpty() { _previewIssuesRollback = true; UpgradePreviewIssuesList.Visibility = Visibility.Collapsed; UpgradePreviewIssuesEmptyState.Show(PageStates.RecipeRollbackPreviewNoIssues()); }

    private void OnUpgradePreviewIssuesEmptyAction(object? sender, EventArgs e) { if (_previewIssuesRollback) OnUpgradeRollbackPreview(this, new RoutedEventArgs()); else OnUpgradePreview(this, new RoutedEventArgs()); }

    private void ResetUpgradeMigrationEmpty() { UpgradeMigrationEmptyState.Hide(); UpgradeMigrationList.Visibility = Visibility.Visible; }

    private void ShowUpgradeMigrationEmpty() { UpgradeMigrationList.Visibility = Visibility.Collapsed; UpgradeMigrationEmptyState.Show(PageStates.RecipeNoMigrationRecords()); }

    private void OnUpgradeMigrationEmptyAction(object? sender, EventArgs e) => OnUpgradeList(this, new RoutedEventArgs());
}
