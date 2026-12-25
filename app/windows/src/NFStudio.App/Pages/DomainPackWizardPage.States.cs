using System;
using Microsoft.UI.Xaml;
using NFStudio.App.Core.Domain.Ui;

namespace NFStudio.App.Pages;

// UX P0-5 第二批：域包向导的「已保存草案」异步列表接共享加载/空/失败状态（文案在 Core PageStates）。
public sealed partial class DomainPackWizardPage
{
    private void ShowDraftsLoading()
    {
        DraftsList.Visibility = Visibility.Collapsed;
        DraftsState.Show(PageStates.DomainPackDraftsLoading());
    }

    private void ShowDraftsEmpty()
    {
        DraftsList.Visibility = Visibility.Collapsed;
        DraftsState.Show(PageStates.DomainPackDraftsEmpty());
    }

    private void ShowDraftsFailed(string detail)
    {
        DraftsList.Visibility = Visibility.Collapsed;
        DraftsState.Show(PageStates.DomainPackDraftsFailed(detail));
    }

    private void ShowDraftsUnavailable()
    {
        DraftsList.Visibility = Visibility.Collapsed;
        DraftsState.Show(PageStates.DomainPackServiceUnavailable(_svc.Error));
    }

    private void ShowDraftsList()
    {
        DraftsState.Hide();
        DraftsList.Visibility = Visibility.Visible;
    }

    private void OnDraftsAction(object? sender, EventArgs e)
    {
        ClearError();
        _ = LoadDraftsAsync();
    }
}
