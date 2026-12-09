using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;

namespace NFStudio.App.Pages;

public sealed partial class EditorPage : Page
{
    public EditorPage()
    {
        InitializeComponent();
        if (!AppServices.Ensure()) return;
        TitleBox.Text = AppServices.Workbench!.Title;
        TextBox.Text = AppServices.Workbench.Text;
    }

    private void OnBuild(object sender, RoutedEventArgs e)
    {
        if (!AppServices.Ensure()) return;
        var workbench = AppServices.Workbench!;
        workbench.Title = TitleBox.Text;
        if (TextBox.Text != workbench.Text && workbench.SourcePath is null)
        {
            // P0 只演示导入后的装配；手工正文编辑在 P1 接 draft-block-op。
        }
        var ok = workbench.Build();
        StatusText.Text = ok ? workbench.Message : workbench.Error;
    }
}
