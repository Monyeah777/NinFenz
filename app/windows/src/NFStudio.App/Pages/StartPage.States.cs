using System;
using Microsoft.UI.Xaml;
using NFStudio.App.Core.Domain.Ui;

namespace NFStudio.App.Pages;

// UX P0-5 第二批：按形态起步页的共享空/错误状态（文案在 Core PageStates）。
public sealed partial class StartPage
{
    private void ShowTemplateEmpty()
    {
        TemplateList.Visibility = Visibility.Collapsed;
        TemplateEmptyState.Show(PageStates.StartNoTemplates());
    }

    private void HideTemplateEmpty()
    {
        TemplateEmptyState.Hide();
        TemplateList.Visibility = Visibility.Visible;
    }

    private void ShowSampleEmpty()
    {
        SampleList.Visibility = Visibility.Collapsed;
        SampleEmptyState.Show(PageStates.StartNoSamples());
    }

    private void HideSampleEmpty()
    {
        SampleEmptyState.Hide();
        SampleList.Visibility = Visibility.Visible;
    }

    private void OnTemplateEmptyAction(object? sender, EventArgs e) => BlankTitleBox.Focus(FocusState.Programmatic);

    private void OnSampleEmptyAction(object? sender, EventArgs e) => BlankTitleBox.Focus(FocusState.Programmatic);

    private void OnErrorAction(object? sender, EventArgs e) => RefreshOptions();
}
